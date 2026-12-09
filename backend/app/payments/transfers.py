"""Money out through the gateway: tranches to agents, payouts, and refunds sent by transfer.

One logical transfer has an idempotency key (e.g. `tranche:{id}:r1`); each attempt is a
`transfers` row with its own reference made from it by `reference_for(key, n)`, which Paystack
dedupes. Paystack accepts only lowercase letters, digits, `-` and `_`, 16 to 50 characters,
so the key's `:` become `_` (`tranche_{id}_r1-a1`), and a key that would run past 50 is
shortened to its kind plus a hash. The flow:

    queue()  -> row `queued` + job `payments.send_transfer`
    send()   -> gateway.transfer -> `pending` (or `success`)
    webhook  -> transfer.success | transfer.failed | transfer.reversed -> on_event()

A failed attempt is retried after `transfers.retry_backoff_s` up to `transfers.max_attempts`,
then an alert is raised and the purpose handler is told (the tranche, payout line or refund
decides what that means for its money). The transfer fee and stamp duty are posted to
`provider_fees` at their actual amounts when Paystack reports success.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_fee_rules, load_settings
from app.jobs.defer import defer_in_tx
from app.ledger.service import Ledger, acct, cr, dr
from app.ops.alerts import raise_alert
from app.payments.gateway import GatewayError, PaymentGateway, TransferResult
from app.payments.models import Transfer, TransferRecipient

log = structlog.get_logger(__name__)

SEND_TRANSFER = "payments.send_transfer"

# Paystack transfer references: lowercase letters, digits, dash and underscore; 16-50 characters.
REFERENCE_RE = re.compile(r"^[a-z0-9_-]{16,50}$")
_NOT_ALLOWED = re.compile(r"[^a-z0-9_-]")


def reference_for(key: str, attempt: int) -> str:
    """The Paystack reference for one attempt of the transfer `key`: the same every time for
    the same attempt (Paystack dedupes it), and always within Paystack's rule."""
    suffix = f"-a{attempt}"
    ref = _NOT_ALLOWED.sub("_", key.lower()) + suffix
    if len(ref) > 50:
        kind = _NOT_ALLOWED.sub("_", key.lower().split(":", 1)[0])[:12]
        ref = f"{kind}_{hashlib.sha256(key.encode()).hexdigest()[: 50 - len(kind) - 1 - len(suffix)]}{suffix}"
    return ref.ljust(16, "0") if len(ref) < 16 else ref


async def queue(
    session: AsyncSession,
    *,
    purpose: str,
    ref_id: uuid.UUID,
    recipient: TransferRecipient,
    amount_kobo: int,
    key: str,
    order_id: uuid.UUID | None = None,
    attempt: int = 1,
    delay_s: int = 0,
) -> Transfer:
    transfer = Transfer(
        purpose=purpose,
        ref_id=ref_id,
        order_id=order_id,
        recipient_id=recipient.id,
        amount_kobo=amount_kobo,
        idempotency_key=key,
        reference=reference_for(key, attempt),
        attempt=attempt,
        status="queued",
    )
    session.add(transfer)
    await session.flush()
    when = datetime.now(UTC) + timedelta(seconds=delay_s) if delay_s else None
    await defer_in_tx(
        session, SEND_TRANSFER, transfer_id=str(transfer.id), scheduled_at=when, queueing_lock=f"transfer:{transfer.id}"
    )
    return transfer


async def send(session: AsyncSession, transfer_id: uuid.UUID, gateway: PaymentGateway) -> str:
    """Job body. Sends only while the row is `queued`; a repeat is a no-op."""
    transfer = (
        await session.execute(select(Transfer).where(Transfer.id == transfer_id).with_for_update())
    ).scalar_one_or_none()
    if transfer is None or transfer.status != "queued":
        return "skipped"
    recipient = await session.get_one(TransferRecipient, transfer.recipient_id)
    try:
        result = await gateway.transfer(
            amount_kobo=transfer.amount_kobo,
            recipient_code=recipient.recipient_code,
            reference=transfer.reference,
            reason=f"Runns {transfer.purpose}",
        )
    except GatewayError as exc:
        if exc.retryable:
            raise  # the job retries; Paystack dedupes the same reference
        transfer.status = "failed"
        transfer.failure_reason = str(exc)[:500]
        await _failed(session, transfer)
        return "failed"
    transfer.transfer_code = result.transfer_code
    if result.status == "otp":
        transfer.status = "pending"
        await raise_alert(
            session,
            "transfer_needs_otp",
            "Paystack asked for an OTP: disable OTP for API transfers in the Paystack dashboard.",
            ref=transfer.reference,
            severity="critical",
        )
    elif result.status == "success":
        await _succeeded(session, transfer, result)
    else:
        transfer.status = "pending"
    return transfer.status


async def on_event(session: AsyncSession, event: str, data: dict[str, Any]) -> bool:
    """transfer.success | transfer.failed | transfer.reversed. False when the reference isn't ours."""
    from app.payments.paystack import transfer_from

    result = transfer_from(data)
    transfer = (
        await session.execute(select(Transfer).where(Transfer.reference == result.reference).with_for_update())
    ).scalar_one_or_none()
    if transfer is None:
        return False
    if event == "transfer.success":
        if transfer.status != "success":
            await _succeeded(session, transfer, result)
    elif event == "transfer.failed":
        if transfer.status in ("queued", "pending"):
            transfer.status = "failed"
            transfer.failure_reason = str(data.get("reason") or data.get("message") or "failed")[:500]
            await _failed(session, transfer)
    elif event == "transfer.reversed" and transfer.status != "reversed":
        was_success = transfer.status == "success"
        transfer.status = "reversed"
        transfer.completed_at = datetime.now(UTC)
        await raise_alert(
            session,
            "transfer_reversed",
            f"Transfer {transfer.reference} was reversed by the bank.",
            ref=transfer.reference,
        )
        await _purpose(session, transfer, "reversed", was_success=was_success)
    return True


async def expected_fees(session: AsyncSession, amount_kobo: int) -> tuple[int, int]:
    """(transfer fee, stamp duty) from the fee rules, used when Paystack doesn't report them."""
    rules = await load_fee_rules(session)
    return rules.bands("transfer_fee").amount_for(amount_kobo), rules.threshold("stamp_duty").amount_for(amount_kobo)


async def _succeeded(session: AsyncSession, transfer: Transfer, result: TransferResult) -> None:
    fee, duty = await expected_fees(session, transfer.amount_kobo)
    if result.fee_kobo is not None:
        # Paystack's fee_charged includes stamp duty when it applies.
        fee = max(result.fee_kobo - duty, 0)
    transfer.status = "success"
    transfer.fee_kobo, transfer.stamp_duty_kobo = fee, duty
    transfer.completed_at = datetime.now(UTC)
    await Ledger(session).post(
        f"transfer_fee:{transfer.idempotency_key}",
        "transfer_fee",
        [dr(acct("provider_fees"), fee + duty), cr(acct("paystack_balance"), fee + duty)],
        order_id=transfer.order_id,
        memo=f"{transfer.purpose} {transfer.reference}",
    )
    await _purpose(session, transfer, "success")


async def _failed(session: AsyncSession, transfer: Transfer) -> None:
    settings = await load_settings(session)
    max_attempts = settings.get_int("transfers.max_attempts")
    if transfer.attempt < max_attempts:
        backoff: list[int] = settings.get("transfers.retry_backoff_s")
        delay = backoff[min(transfer.attempt - 1, len(backoff) - 1)]
        recipient = await session.get_one(TransferRecipient, transfer.recipient_id)
        await queue(
            session,
            purpose=transfer.purpose,
            ref_id=transfer.ref_id,
            recipient=recipient,
            amount_kobo=transfer.amount_kobo,
            key=transfer.idempotency_key,
            order_id=transfer.order_id,
            attempt=transfer.attempt + 1,
            delay_s=delay,
        )
        log.warning("transfer_retry_queued", reference=transfer.reference, next_attempt=transfer.attempt + 1)
        return
    await raise_alert(
        session,
        "transfer_failed",
        f"{transfer.purpose} transfer {transfer.idempotency_key} failed {transfer.attempt} times: "
        f"{transfer.failure_reason or 'no reason given'}.",
        ref=transfer.idempotency_key,
        severity="critical",
    )
    await _purpose(session, transfer, "failed")


async def _purpose(session: AsyncSession, transfer: Transfer, outcome: str, *, was_success: bool = False) -> None:
    """Tell the owner of the money what happened (late imports: they import this module)."""
    if transfer.purpose == "tranche":
        from app.escrow import service as escrow

        await escrow.on_tranche_transfer(session, transfer, outcome, was_success=was_success)
    elif transfer.purpose == "payout":
        from app.agents import payouts

        await payouts.on_payout_transfer(session, transfer, outcome, was_success=was_success)
    elif transfer.purpose == "refund_fallback":
        from app.payments import refunds

        await refunds.on_fallback_transfer(session, transfer, outcome)
