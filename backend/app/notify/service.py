"""Notices to agents and customers outside the app screen they have open (Phase 4A; spec §3.13).

`queue()` writes a `notifications` row and defers a job in the caller's transaction; the job
(`deliver`) sends web push to every subscription of the recipient. Then:
- only kinds in `notify.sms_kinds` ever go by SMS (money and must-not-miss alerts; founder,
  10 Dec 2026). Offers and order progress are push and in-app only.
- customers: such a notice still unread after `notify.sms_after_seconds` goes by SMS, at most
  `notify.max_sms_per_order` per order;
- agents: approval and rejection go by SMS at once (one each).
Every SMS is logged with its cost (`pricing.sms_cost_kobo`). Jobs are idempotent: a notice
acts only while its status says it hasn't yet.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.core.config import Settings, get_settings
from app.core.logging import mask_tail
from app.customers.models import Customer
from app.customers.sms import SmsSender, get_sms
from app.jobs.defer import defer_in_tx
from app.notify import texts
from app.notify.models import Notification, PushSubscription
from app.notify.push import PushSender, PushTarget, get_push
from app.orders.models import Order, OrderAccessToken
from app.orders.tokens import new_token

log = structlog.get_logger(__name__)

Recipient = Literal["agent", "customer"]
DELIVER = "notify.deliver"
SMS_FALLBACK = "notify.sms_fallback"
STATUS_KINDS = ("approved", "rejected")


async def queue(
    session: AsyncSession,
    recipient: Recipient,
    recipient_id: uuid.UUID,
    kind: str,
    data: dict[str, Any],
    *,
    order_id: uuid.UUID | None = None,
) -> Notification:
    table = texts.CUSTOMER if recipient == "customer" else texts.AGENT
    if kind not in table:
        raise ValueError(f"unknown notice {recipient}:{kind}")
    row = Notification(
        order_id=order_id, recipient=recipient, recipient_id=recipient_id, kind=kind, channel="push", data=data
    )
    session.add(row)
    await session.flush()
    await defer_in_tx(session, DELIVER, notification_id=str(row.id))
    return row


async def subscribe(
    session: AsyncSession,
    owner_type: Literal["agent", "order"],
    owner_id: uuid.UUID,
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
) -> None:
    """Save (or move) a browser's push subscription. One endpoint belongs to one owner."""
    existing = (
        await session.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            PushSubscription(owner_type=owner_type, owner_id=owner_id, endpoint=endpoint, p256dh=p256dh, auth=auth)
        )
    else:
        existing.owner_type, existing.owner_id = owner_type, owner_id
        existing.p256dh, existing.auth, existing.failures = p256dh, auth, 0
    await session.flush()


async def unsubscribe(
    session: AsyncSession, owner_type: Literal["agent", "order"], owner_id: uuid.UUID, endpoint: str
) -> None:
    await session.execute(
        delete(PushSubscription).where(
            PushSubscription.endpoint == endpoint,
            PushSubscription.owner_type == owner_type,
            PushSubscription.owner_id == owner_id,
        )
    )


async def mark_read(session: AsyncSession, order_id: uuid.UUID, recipient: Recipient) -> None:
    """The recipient has seen the order screen: stop any SMS still waiting."""
    await session.execute(
        update(Notification)
        .where(Notification.order_id == order_id, Notification.recipient == recipient, Notification.read_at.is_(None))
        .values(read_at=func.now())
    )


async def _subscriptions(session: AsyncSession, row: Notification) -> list[PushSubscription]:
    if row.recipient == "agent":
        owner_type, owner_id = "agent", row.recipient_id
    else:
        owner_type, owner_id = "order", row.order_id
    if owner_id is None:
        return []
    return list(
        (
            await session.execute(
                select(PushSubscription).where(
                    PushSubscription.owner_type == owner_type, PushSubscription.owner_id == owner_id
                )
            )
        ).scalars()
    )


async def _push(session: AsyncSession, row: Notification, push: PushSender) -> bool:
    if not push.enabled:
        return False
    table = texts.CUSTOMER if row.recipient == "customer" else texts.AGENT
    title, body, _ = texts.render(table, row.kind, row.data)
    payload = {"title": title, "body": body, "kind": row.kind, "url": row.data.get("url"), "tag": row.data.get("tag")}
    delivered = False
    for sub in await _subscriptions(session, row):
        result = await push.send(PushTarget(sub.endpoint, sub.p256dh, sub.auth), payload)
        if result.ok:
            delivered = True
            sub.failures = 0
        elif result.gone:
            await session.delete(sub)
        else:
            sub.failures += 1
    return delivered


async def _sms_count(session: AsyncSession, row: Notification) -> int:
    if row.order_id is None:
        return 0
    return int(
        (
            await session.execute(
                select(func.count()).where(
                    Notification.order_id == row.order_id,
                    Notification.recipient == row.recipient,
                    Notification.channel == "sms",
                    Notification.status == "sent",
                )
            )
        ).scalar_one()
    )


async def _phone_and_link(session: AsyncSession, row: Notification, settings: Settings) -> tuple[str | None, str]:
    if row.recipient == "agent":
        agent = await session.get(Agent, row.recipient_id) if row.recipient_id else None
        return (agent.phone_e164 if agent else None), f"{settings.web_base_url}/agent"
    order = await session.get(Order, row.order_id) if row.order_id else None
    customer = await session.get(Customer, order.customer_id) if order and order.customer_id else None
    if order is None or customer is None:
        return None, settings.web_base_url
    token, digest = new_token()
    session.add(OrderAccessToken(order_id=order.id, token_hash=digest, kind="order"))
    return customer.phone_e164, f"{settings.web_base_url}/o/{token}"


async def _sms(session: AsyncSession, row: Notification, sms: SmsSender, settings: Settings) -> bool:
    views = await load_settings(session)
    if row.kind not in views.get("notify.sms_kinds"):
        return False
    cap = views.get_int("notify.max_sms_per_order") if row.recipient == "customer" else 1
    if cap <= 0 or await _sms_count(session, row) >= cap:
        return False
    phone, link = await _phone_and_link(session, row, settings)
    if phone is None:
        return False
    table = texts.CUSTOMER if row.recipient == "customer" else texts.AGENT
    _, _, text = texts.render(table, row.kind, row.data)
    log_row = Notification(
        order_id=row.order_id,
        recipient=row.recipient,
        recipient_id=row.recipient_id,
        kind=row.kind,
        channel="sms",
        status="sent",
        data={"of": str(row.id)},
    )
    try:
        await sms.send(phone, f"{text} {link}", "transactional")
    except Exception:
        log.warning("notice_sms_failed", kind=row.kind, phone=mask_tail(phone), exc_info=True)
        log_row.status = "failed"
        session.add(log_row)
        return False
    log_row.cost_kobo = views.get_int("pricing.sms_cost_kobo")
    log_row.sent_at = datetime.now(UTC)
    session.add(log_row)
    return True


async def deliver(
    session: AsyncSession,
    notification_id: uuid.UUID,
    *,
    push: PushSender | None = None,
    sms: SmsSender | None = None,
    settings: Settings | None = None,
) -> str:
    """Send one queued notice. Returns its final status."""
    settings = settings or get_settings()
    row = await session.get(Notification, notification_id, with_for_update=True)
    if row is None or row.status != "queued":
        return row.status if row else "missing"
    if row.recipient == "agent":
        agent = await session.get(Agent, row.recipient_id)
        views = await load_settings(session)
        if agent is not None and agent.channel == "whatsapp" and views.get_bool("features.agent_whatsapp_mode"):
            from app.agents import wa_mode  # 4B Part D: WhatsApp instead of push

            row.channel = "whatsapp"
            sent_wa = await wa_mode.notice(session, agent, row)
            row.status, row.sent_at = ("sent", datetime.now(UTC)) if sent_wa else ("skipped", None)
            return row.status
    sent = await _push(session, row, push or get_push(settings))
    now = datetime.now(UTC)
    if sent:
        row.status, row.sent_at = "sent", now
    if row.recipient == "customer":
        if not sent:
            row.status = "skipped"
        views = await load_settings(session)
        after = now + timedelta(seconds=views.get_int("notify.sms_after_seconds"))
        await defer_in_tx(session, SMS_FALLBACK, scheduled_at=after, notification_id=str(row.id))
    elif not sent or row.kind in STATUS_KINDS:
        texted = await _sms(session, row, sms or get_sms(settings), settings)
        if not sent:
            row.status = "sent" if texted else "skipped"
            row.sent_at = now if texted else None
    return row.status


async def sms_fallback(
    session: AsyncSession, notification_id: uuid.UUID, *, sms: SmsSender | None = None, settings: Settings | None = None
) -> bool:
    """A customer notice still unread after the wait goes by SMS (once)."""
    settings = settings or get_settings()
    row = await session.get(Notification, notification_id, with_for_update=True)
    if row is None or row.read_at is not None or row.data.get("sms_done"):
        return False
    row.data = {**row.data, "sms_done": True}
    return await _sms(session, row, sms or get_sms(settings), settings)


async def agent_status(session: AsyncSession, agent: Agent, *, approved: bool) -> None:
    await queue(session, "agent", agent.id, "approved" if approved else "rejected", {"url": "/agent"})
