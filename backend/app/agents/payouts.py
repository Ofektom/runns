"""Daily payouts and instant withdrawals (spec phase-3 §3.7).

At `payouts.batch_time` (Lagos) a batch takes every agent and rider wallet above zero. Each
line keeps back a trust reserve (`payouts.reserve_bp` until `payouts.reserve_target_kobo`)
and, for WhatsApp-mode agents, the message costs billed to them (CLAUDE.md rule 18; zero
until Phase 4). While `payouts.require_approval` is on, owner or finance approve the batch;
approval sends one transfer per line.

Journal per line, posted when its transfer is queued (so a second batch can't pay the same
money): Dr wallet gross; Cr paystack_balance net; Cr agent_reserve reserve; Cr
platform_revenue messages (+ the transfer fee on an instant withdrawal). A transfer that
finally fails or is reversed posts the mirror journal and the money is back in the wallet.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView, load_settings
from app.ledger.service import Ledger, Line, acct, cr, dr
from app.payments import transfers
from app.payments.models import Transfer, TransferRecipient

from .models import PayoutBatch, PayoutLine

log = structlog.get_logger(__name__)

WALLETS = (("agent_wallet", "agent"), ("rider_wallet", "rider"))


class PayoutError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def reserve_for(gross_kobo: int, reserve_balance_kobo: int, settings: SettingsView) -> int:
    target = settings.get_int("payouts.reserve_target_kobo")
    if reserve_balance_kobo >= target:
        return 0
    return min(gross_kobo * settings.get_int("payouts.reserve_bp") // 10_000, target - reserve_balance_kobo)


async def _messages_kobo(session: AsyncSession, agent_id: uuid.UUID, settings: SettingsView) -> int:
    from sqlalchemy import func

    from app.channels.agents import billed_replies

    since = (
        await session.execute(select(func.max(PayoutLine.created_at)).where(PayoutLine.owner_id == agent_id))
    ).scalar_one_or_none()
    replies = await billed_replies(session, agent_id, since)
    return replies * settings.get_int("whatsapp.agent_reply_cost_kobo")


async def _line_for(
    session: AsyncSession, owner_type: str, owner_id: uuid.UUID, settings: SettingsView, *, instant: bool
) -> PayoutLine | None:
    ledger = Ledger(session)
    wallet = acct(f"{owner_type}_wallet", owner_id)
    gross = await ledger.balance(wallet)
    if gross <= 0:
        return None
    reserve = 0
    if owner_type == "agent":
        reserve = reserve_for(gross, await ledger.balance(acct("agent_reserve", owner_id)), settings)
    messages = 0
    if owner_type == "agent":  # rule 18: Runns replies to a WhatsApp-mode agent since their last payout
        messages = min(gross - reserve, await _messages_kobo(session, owner_id, settings))
    fee = 0
    if instant and settings.get_bool("payouts.instant_fee_passthrough"):
        estimate = gross - reserve - messages
        fee_amount, duty = await transfers.expected_fees(session, estimate)
        fee = fee_amount + duty
    net = gross - reserve - messages - fee
    if net <= 0:
        return None
    return PayoutLine(
        owner_type=owner_type,
        owner_id=owner_id,
        gross_kobo=gross,
        messages_kobo=messages,
        reserve_kobo=reserve,
        fee_kobo=fee,
        net_kobo=net,
        instant=instant,
        status="planned",
    )


async def build_batch(session: AsyncSession, day: date) -> PayoutBatch | None:
    """Idempotent: one batch per day."""
    existing = (await session.execute(select(PayoutBatch).where(PayoutBatch.day == day))).scalar_one_or_none()
    if existing is not None:
        return existing
    settings = await load_settings(session)
    ledger = Ledger(session)
    batch = PayoutBatch(day=day, status="pending_approval")
    session.add(batch)
    await session.flush()
    lines = 0
    for prefix, owner_type in WALLETS:
        for code in await ledger.balances(prefix):
            owner_id = uuid.UUID(code.split(":", 1)[1])
            line = await _line_for(session, owner_type, owner_id, settings, instant=False)
            if line is not None:
                line.batch_id = batch.id
                session.add(line)
                lines += 1
    await session.flush()
    if not lines:
        batch.status = "done"
    elif not settings.get_bool("payouts.require_approval"):
        await approve(session, batch, by="auto")
    log.info("payout_batch_built", day=day.isoformat(), lines=lines)
    return batch


async def _recipient(session: AsyncSession, owner_type: str, owner_id: uuid.UUID) -> TransferRecipient:
    recipient = (
        await session.execute(
            select(TransferRecipient)
            .where(
                TransferRecipient.owner_type == owner_type,
                TransferRecipient.owner_id == owner_id,
                TransferRecipient.is_active.is_(True),
            )
            .order_by(TransferRecipient.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if recipient is None:
        raise PayoutError("no_bank_account", f"{owner_type} {owner_id} has no bank account for payouts")
    return recipient


def _journal(line: PayoutLine) -> list[Line]:
    lines = [
        dr(acct(f"{line.owner_type}_wallet", line.owner_id), line.gross_kobo),
        cr(acct("paystack_balance"), line.net_kobo),
        cr(acct("platform_revenue"), line.messages_kobo + line.fee_kobo),
    ]
    if line.reserve_kobo:
        lines.append(cr(acct("agent_reserve", line.owner_id), line.reserve_kobo))
    return lines


async def _send(session: AsyncSession, line: PayoutLine) -> None:
    """Cap the line at today's wallet (it may have been netted since the batch was built)."""
    settings = await load_settings(session)
    fresh = await _line_for(session, line.owner_type, line.owner_id, settings, instant=line.instant)
    if fresh is None:
        line.status = "sent"
        line.net_kobo = 0
        return
    if fresh.gross_kobo < line.gross_kobo:
        # The messages were counted when the line was built (the fresh line counts from it).
        messages = min(line.messages_kobo, fresh.gross_kobo - fresh.reserve_kobo)
        net = fresh.gross_kobo - fresh.reserve_kobo - messages - fresh.fee_kobo
        if net <= 0:
            line.status, line.net_kobo = "sent", 0
            return
        line.gross_kobo, line.reserve_kobo, line.messages_kobo, line.fee_kobo, line.net_kobo = (
            fresh.gross_kobo,
            fresh.reserve_kobo,
            messages,
            fresh.fee_kobo,
            net,
        )
    recipient = await _recipient(session, line.owner_type, line.owner_id)
    await Ledger(session).post(f"payout:{line.id}", "payout", _journal(line), memo="instant" if line.instant else None)
    transfer = await transfers.queue(
        session,
        purpose="payout",
        ref_id=line.id,
        recipient=recipient,
        amount_kobo=line.net_kobo,
        key=f"payout:{line.id}",
    )
    line.transfer_id = transfer.id
    line.status = "sending"


async def approve(session: AsyncSession, batch: PayoutBatch, by: str) -> None:
    if batch.status != "pending_approval":
        raise PayoutError("not_pending", f"this batch is {batch.status}")
    batch.status = "sending"
    batch.approved_by = by
    batch.approved_at = datetime.now(UTC)
    for line in (await session.execute(select(PayoutLine).where(PayoutLine.batch_id == batch.id))).scalars():
        if line.status == "planned":
            await _send(session, line)
    await _maybe_done(session, batch.id)


async def request_withdrawal(session: AsyncSession, owner_type: str, owner_id: uuid.UUID) -> PayoutLine:
    """Instant withdrawal (domain function; Phase 4 adds the wallet button)."""
    settings = await load_settings(session)
    line = await _line_for(session, owner_type, owner_id, settings, instant=True)
    if line is None:
        raise PayoutError("nothing_to_withdraw", "the wallet has nothing to withdraw")
    session.add(line)
    await session.flush()
    await _send(session, line)
    return line


async def on_payout_transfer(session: AsyncSession, transfer: Transfer, outcome: str, *, was_success: bool) -> None:
    line = await session.get(PayoutLine, transfer.ref_id, with_for_update=True)
    if line is None:
        return
    if outcome == "success":
        line.status = "sent"
    else:
        ledger = Ledger(session)
        mirror = [Line(x.account, debit_kobo=x.credit_kobo, credit_kobo=x.debit_kobo) for x in _journal(line)]
        await ledger.post(f"payout_undo:{line.id}", "payout_undo", mirror, memo=outcome)
        line.status = "failed"
    if line.batch_id is not None:
        await _maybe_done(session, line.batch_id)


async def _maybe_done(session: AsyncSession, batch_id: uuid.UUID) -> None:
    open_lines = (
        await session.execute(
            select(PayoutLine.id).where(PayoutLine.batch_id == batch_id, PayoutLine.status.in_(("planned", "sending")))
        )
    ).first()
    if open_lines is None:
        batch = await session.get_one(PayoutBatch, batch_id)
        batch.status = "done"
