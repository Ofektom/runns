"""Job tasks and periodic schedules.

Every task MUST be idempotent: the host can restart at any time, and a job left
running is retried (app.jobs.recovery), so it may run more than once. Each task says
why running it twice is safe.

Task names are explicit and stable: /readyz and cleanup query them, and renaming one
orphans its queued jobs.
"""

from __future__ import annotations

import asyncio

import procrastinate
import structlog

from app.core.config import get_settings
from app.jobs.app import job_app

log = structlog.get_logger(__name__)

HEARTBEAT = "heartbeat"
NIGHTLY_BACKUP = "nightly_backup"
DAILY_MAINTENANCE = "daily_maintenance"
ECHO = "echo"


@job_app.periodic(cron="* * * * *", periodic_id=HEARTBEAT)
@job_app.task(name=HEARTBEAT, queue="system", pass_context=False)
async def heartbeat(timestamp: int) -> None:
    """Proves the worker executes jobs (read by /readyz), keeps Supabase active,
    retries jobs held by a stalled worker, and queues a backup missed during downtime.
    Idempotent: no state of its own, and the catch-up checks for a queued backup first."""
    from app.jobs.catchup import ensure_recent_backup
    from app.jobs.recovery import retry_stalled_jobs

    await retry_stalled_jobs()
    await ensure_recent_backup()


@job_app.periodic(cron="0 1 * * *", periodic_id=NIGHTLY_BACKUP)
@job_app.task(name=NIGHTLY_BACKUP, queue="system", retry=2)
async def nightly_backup(timestamp: int) -> None:
    """01:00 UTC: stream pg_dump -Fc | gzip to R2, then prune old backups.
    Idempotent: each run writes a new timestamped object and pruning is by age, so a
    repeat only adds one extra backup that retention later removes."""
    if not get_settings().backup_enabled:
        log.info("backup_skipped", reason="BACKUP_ENABLED is false")
        return
    from app.ops import backup  # boto3 is imported lazily, only when a backup runs

    await asyncio.to_thread(backup.run_backup)


@job_app.periodic(cron="0 4 * * *", periodic_id=DAILY_MAINTENANCE)
@job_app.task(name=DAILY_MAINTENANCE, queue="system")
async def daily_maintenance(timestamp: int) -> None:
    """04:00 UTC: log database size (warn above DB_SIZE_WARN_MB) and prune old rows.
    Idempotent: deletes by age only."""
    from app.ops import maintenance

    await maintenance.run()


@job_app.task(name=ECHO, queue="default")
async def echo(message: str) -> str:
    """Test and smoke-check task proving a job round trip. Idempotent: it only logs."""
    log.info("echo", message=message)
    return message


EXPIRE_QUOTE = "orders.expire_quote"
EXPIRE_PAYMENT = "orders.expire_payment"


@job_app.task(name=EXPIRE_QUOTE, queue="default", retry=3)
async def expire_quote(order_id: str, version: int) -> None:
    """Scheduled at a quote's expiry. Idempotent: it acts only while the order is still
    quoted on that version past its expiry, so a repeat (or a stale timer) is a no-op."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.orders.service import OrderService

    async with get_sessionmaker()() as session:
        expired = await OrderService(session).expire_quote(uuid.UUID(order_id), version)
        await session.commit()
    log.info("quote_timer", order_id=order_id, version=version, expired=expired)


@job_app.task(name=EXPIRE_PAYMENT, queue="default", retry=3)
async def expire_payment(order_id: str) -> None:
    """Scheduled at the end of the payment window. Idempotent: acts only while the order is
    still awaiting payment past its window."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.orders.service import OrderService

    async with get_sessionmaker()() as session:
        expired = await OrderService(session).expire_payment(uuid.UUID(order_id))
        await session.commit()
    log.info("payment_timer", order_id=order_id, expired=expired)


EXPIRE_APPROVALS = "orders.expire_approvals"


@job_app.periodic(cron="* * * * *", periodic_id=EXPIRE_APPROVALS)
@job_app.task(name=EXPIRE_APPROVALS, queue="default", pass_context=False)
async def expire_approvals(timestamp: int) -> None:
    """Every minute: approvals the customer didn't answer in time expire; the item is skipped
    and its money stays held for the refund. Idempotent: only `pending` approvals past their
    expiry are touched, each under the order's row lock."""
    from datetime import UTC, datetime

    from app.core.db import get_sessionmaker
    from app.orders.purchases import Purchases

    async with get_sessionmaker()() as session:
        expired = await Purchases(session, now=datetime.now(UTC)).expire_due()
        await session.commit()
    if expired:
        log.info("approvals_expired", count=expired)


# ---- WhatsApp and the conversation engine ----
# Task names are stable strings (see the module docstring); the modules that defer them
# define the same names (app.channels.whatsapp.webhook / outbox, app.conversation.runner).

WA_PROCESS_EVENT = "wa.process_event"
WA_SEND_MESSAGE = "wa.send_message"
CONVERSATION_PARSE = "conversation.parse_and_quote"
CONVERSATION_TRANSCRIBE = "conversation.transcribe"
CONVERSATION_TIMER = "conversation.timer"


@job_app.task(name=WA_PROCESS_EVENT, queue="default", retry=3)
async def wa_process_event(event_id: str) -> None:
    """Idempotent: an event is processed once (processed_at), inbound messages are
    deduplicated by wamid, and replies go through the outbox with unique keys."""
    import uuid

    from app.channels.whatsapp.outbox import WhatsAppAdapter
    from app.channels.whatsapp.processor import process_event
    from app.core.db import get_sessionmaker

    settings = get_settings()
    async with get_sessionmaker()() as session:
        await process_event(session, uuid.UUID(event_id), settings, WhatsAppAdapter(settings))


@job_app.task(
    name=WA_SEND_MESSAGE,
    queue="default",
    retry=procrastinate.RetryStrategy(max_attempts=5, wait=10, exponential_wait=2),
    pass_context=True,
)
async def wa_send_message(context: procrastinate.JobContext, message_id: str) -> None:
    """Idempotent: sends only while the outbox row has no wamid (see app.channels.whatsapp.outbox)."""
    import uuid

    from app.channels.whatsapp.client import GraphClient
    from app.channels.whatsapp.outbox import send_message
    from app.core.db import get_sessionmaker

    attempt = (context.job.attempts or 0) + 1 if context.job else 1
    async with get_sessionmaker()() as session:
        await send_message(session, uuid.UUID(message_id), GraphClient(get_settings()), attempt)


async def _with_runner(conversation_id: str, call: str, **kwargs: object) -> None:
    import uuid

    from app.channels.whatsapp.outbox import WhatsAppAdapter
    from app.conversation.models import Conversation
    from app.conversation.runner import Runner
    from app.core.db import get_sessionmaker

    settings = get_settings()
    async with get_sessionmaker()() as session:
        conv = await session.get(Conversation, uuid.UUID(conversation_id))
        if conv is None or conv.channel != "whatsapp":
            return
        runner = Runner(session, WhatsAppAdapter(settings), settings)
        await getattr(runner, call)(uuid.UUID(conversation_id), **kwargs)
        await session.commit()


@job_app.task(name=CONVERSATION_PARSE, queue="default", retry=2)
async def conversation_parse_and_quote(conversation_id: str, run_id: str, changes: str | None = None) -> None:
    """Idempotent: does nothing unless the conversation is still parsing that run."""
    await _with_runner(conversation_id, "parse_and_quote", run_id=run_id, changes=changes)


@job_app.task(name=CONVERSATION_TRANSCRIBE, queue="default", retry=2)
async def conversation_transcribe(conversation_id: str, run_id: str, ref: str) -> None:
    """Idempotent: a result for a run that has moved on is dropped; replies use outbox keys."""
    await _with_runner(conversation_id, "transcribe", run_id=run_id, ref=ref)


@job_app.task(name=CONVERSATION_TIMER, queue="default")
async def conversation_timer(conversation_id: str, run_id: str, kind: str) -> None:
    """Idempotent: the engine ignores timers for other runs or states that have moved on."""
    await _with_runner(conversation_id, "timer", run_id=run_id, kind=kind)


PARSE_TEXT = "parse.text"


@job_app.task(name=PARSE_TEXT, queue="default", retry=2)
async def parse_text(job_id: str) -> None:
    """The LLM pass for a web list. Idempotent: a job that is no longer pending is left alone."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.parsing.router import run_text_job

    async with get_sessionmaker()() as session:
        await run_text_job(session, uuid.UUID(job_id), get_settings())


# ---- Phase 3: money ----
# Each module that defers a task defines the same name (app.payments.webhook, .collect,
# .transfers, .refunds; app.ledger.settle).

PAY_PROCESS_EVENT = "payments.process_event"
PAY_APPLY_CHARGE = "payments.apply_charge"
PAY_SEND_TRANSFER = "payments.send_transfer"
PAY_SEND_REFUND = "payments.send_refund"
LEDGER_TRY_SETTLE = "ledger.try_settle"
PAYOUTS_DAILY = "payouts.daily"
RECON_NIGHTLY = "recon.nightly"


@job_app.task(name=PAY_PROCESS_EVENT, queue="default", retry=5)
async def pay_process_event(event_id: str) -> None:
    """A stored Paystack webhook. Idempotent: processed once (`processed_at`), and every
    handler checks status under a row lock and posts journals by key."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.payments.webhook import process_event

    async with get_sessionmaker()() as session:
        await process_event(session, uuid.UUID(event_id))


@job_app.task(name=PAY_APPLY_CHARGE, queue="default", retry=5)
async def pay_apply_charge(reference: str, charge: dict[str, object]) -> None:
    """A verified charge from the verify fallback. Idempotent: apply_charge leaves a payment
    that already reached an outcome alone."""
    from app.core.db import get_sessionmaker
    from app.payments.collect import apply_charge, charge_from_json

    async with get_sessionmaker()() as session:
        await apply_charge(session, charge_from_json(charge))
        await session.commit()


@job_app.task(
    name=PAY_SEND_TRANSFER,
    queue="default",
    retry=procrastinate.RetryStrategy(max_attempts=6, wait=30, exponential_wait=2),
)
async def pay_send_transfer(transfer_id: str) -> None:
    """Idempotent: sends only a `queued` row, and Paystack dedupes its reference."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.payments.provider import require_gateway
    from app.payments.transfers import send

    async with get_sessionmaker()() as session:
        await send(session, uuid.UUID(transfer_id), require_gateway())
        await session.commit()


@job_app.task(
    name=PAY_SEND_REFUND,
    queue="default",
    retry=procrastinate.RetryStrategy(max_attempts=6, wait=30, exponential_wait=2),
)
async def pay_send_refund(payment_id: str) -> None:
    """Idempotent: sends the oldest `queued` refund only when none is in flight."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.payments.provider import require_gateway
    from app.payments.refunds import send_next

    async with get_sessionmaker()() as session:
        await send_next(session, uuid.UUID(payment_id), require_gateway())
        await session.commit()


@job_app.task(name=LEDGER_TRY_SETTLE, queue="default", retry=3)
async def ledger_try_settle(order_id: str) -> None:
    """Idempotent: only a completed order with nothing left open moves to settled."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.ledger.settle import try_settle

    async with get_sessionmaker()() as session:
        await try_settle(session, uuid.UUID(order_id))
        await session.commit()


@job_app.periodic(cron="*/15 * * * *", periodic_id=PAYOUTS_DAILY)
@job_app.task(name=PAYOUTS_DAILY, queue="system", pass_context=False)
async def payouts_daily(timestamp: int) -> None:
    """Every 15 minutes: once Lagos time passes `payouts.batch_time`, build today's batch.
    Idempotent: one batch per day."""
    from datetime import UTC, datetime

    from app.agents.payouts import build_batch
    from app.catalog.config_store import load_settings
    from app.core.db import get_sessionmaker
    from app.orders.slots import LAGOS

    if not get_settings().payments_live:
        return
    now = datetime.now(UTC).astimezone(LAGOS)
    async with get_sessionmaker()() as session:
        if now.strftime("%H:%M") < (await load_settings(session)).get_str("payouts.batch_time"):
            return
        await build_batch(session, now.date())
        await session.commit()


@job_app.periodic(cron="7 * * * *", periodic_id=RECON_NIGHTLY)
@job_app.task(name=RECON_NIGHTLY, queue="system", pass_context=False)
async def recon_nightly(timestamp: int) -> None:
    """Hourly: once Lagos time passes `recon.time`, reconcile yesterday. Idempotent: one run
    per day; issues are keyed by kind and reference."""
    from datetime import UTC, datetime, timedelta

    from app.catalog.config_store import load_settings
    from app.core.db import get_sessionmaker
    from app.ledger.recon import run_recon
    from app.orders.slots import LAGOS
    from app.payments.provider import get_gateway

    gateway = get_gateway()
    if gateway is None:
        return
    now = datetime.now(UTC).astimezone(LAGOS)
    async with get_sessionmaker()() as session:
        if now.strftime("%H:%M") < (await load_settings(session)).get_str("recon.time"):
            return
        await run_recon(session, gateway, now.date() - timedelta(days=1))
        await session.commit()


NOTIFY_DELIVER = "notify.deliver"
NOTIFY_SMS_FALLBACK = "notify.sms_fallback"


@job_app.task(name=NOTIFY_DELIVER, queue="default", retry=3)
async def notify_deliver(notification_id: str) -> None:
    """Send one notice by push (and SMS where the rules say). Idempotent: acts only while the
    notice is still queued, under a row lock."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.notify import service

    async with get_sessionmaker()() as session:
        await service.deliver(session, uuid.UUID(notification_id))
        await session.commit()


@job_app.task(name=NOTIFY_SMS_FALLBACK, queue="default", retry=3)
async def notify_sms_fallback(notification_id: str) -> None:
    """SMS for a customer notice still unread. Idempotent: the notice is marked once texted,
    and the per-order cap is counted from sent SMS."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.notify import service

    async with get_sessionmaker()() as session:
        await service.sms_fallback(session, uuid.UUID(notification_id))
        await session.commit()


AGENTS_WA_ACK = "agents.wa_ack"


@job_app.task(name=AGENTS_WA_ACK, queue="default", retry=3)
async def agents_wa_ack(agent_id: str) -> None:
    """One acknowledgement for a WhatsApp-mode agent's item photos (4B Part D). Idempotent:
    the saved list is cleared when sent and the outbox key is unique."""
    import uuid

    from app.agents import wa_mode
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        await wa_mode.flush_ack(session, uuid.UUID(agent_id))
        await session.commit()


DISPATCH_OFFER_NEXT = "dispatch.offer_next"
DISPATCH_EXPIRE_OFFER = "dispatch.expire_offer"
DISPATCH_RIDER_OFFER_NEXT = "dispatch.rider_offer_next"
ORDERS_START_DELIVERY_DUE = "orders.start_delivery_due"
AGENTS_GO_OFFLINE = "agents.go_offline_stale"


@job_app.task(name=DISPATCH_OFFER_NEXT, queue="default", retry=3)
async def dispatch_offer_next(order_id: str) -> None:
    """Offer a paid order to the next agent. Idempotent: acts only while the order is funded
    and has no open offer, under the order's row lock."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.dispatch import offers

    async with get_sessionmaker()() as session:
        await offers.offer_next(session, uuid.UUID(order_id))
        await session.commit()


@job_app.task(name=ORDERS_START_DELIVERY_DUE, queue="default", retry=3)
async def orders_start_delivery_due(leg_id: str) -> None:
    """Bought items still waiting for Start delivery at their deadline: alert ops (decision 10).
    Idempotent: the alert is raised once per leg, and only while the leg is still ready."""
    import uuid

    from app.agents import work
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        await work.start_delivery_due(session, uuid.UUID(leg_id))
        await session.commit()


@job_app.task(name=DISPATCH_RIDER_OFFER_NEXT, queue="default", retry=3)
async def dispatch_rider_offer_next(leg_id: str) -> None:
    """Offer a split order's delivery leg to the next rider (4B). Idempotent: acts only while the
    leg waits with no open offer, under the order's row lock."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.dispatch import riders

    async with get_sessionmaker()() as session:
        await riders.rider_offer_next(session, uuid.UUID(leg_id))
        await session.commit()


@job_app.task(name=DISPATCH_EXPIRE_OFFER, queue="default", retry=3)
async def dispatch_expire_offer(offer_id: str) -> None:
    """Expire an unanswered offer and offer the next agent. Idempotent: acts only on an offer
    still open past its expiry."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.dispatch import offers

    async with get_sessionmaker()() as session:
        await offers.expire(session, uuid.UUID(offer_id))
        await session.commit()


@job_app.periodic(cron="* * * * *", periodic_id=AGENTS_GO_OFFLINE)
@job_app.task(name=AGENTS_GO_OFFLINE, queue="default", pass_context=False)
async def agents_go_offline_stale(timestamp: int) -> None:
    """Every minute: online agents with no location for `agents.offline_after_seconds` go
    offline. Idempotent: an offline agent is not touched again."""
    from app.core.db import get_sessionmaker
    from app.dispatch import presence

    async with get_sessionmaker()() as session:
        await presence.go_offline_stale(session)
        await session.commit()


AGENTS_UNASSIGN_SILENT = "agents.unassign_silent"


@job_app.periodic(cron="* * * * *", periodic_id=AGENTS_UNASSIGN_SILENT)
@job_app.task(name=AGENTS_UNASSIGN_SILENT, queue="default", pass_context=False)
async def agents_unassign_silent(timestamp: int) -> None:
    """Every minute: an assigned agent silent for `agents.assigned_stale_seconds` before
    shopping loses the order, which is offered again. Idempotent: acts only on orders still
    assigned with no money released, under the order's row lock."""
    from app.agents import work
    from app.core.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        await work.unassign_silent(session)
        await session.commit()
