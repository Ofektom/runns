"""Money back to customers (spec phase-3 §3.8).

    create()   -> journal Dr customer_funds:{order} Cr refunds_payable, status `queued` (or
                  `awaiting_approval` for a change refund above `refunds.auto_max_kobo`)
    send()     -> Paystack Refund API (partial refunds of the original payment, one in flight
                  per payment), or a transfer to the customer's account when the payment is
                  older than its refund window or the API refuses it
    on_event() -> refund.pending | processing | needs-attention | processed | failed
    processed  -> journal Dr refunds_payable Cr paystack_balance

A bank-transfer or USSD payment may have no account to refund to: Paystack (or our window
rule) puts it in `needs_attention`, and the customer gives a bank account on the order page.
The account number is kept only encrypted and only while the refund runs.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.core.security import decrypt_field, encrypt_field
from app.jobs.defer import defer_in_tx
from app.ledger.service import Ledger, acct, cr, dr
from app.ops.alerts import raise_alert
from app.payments.gateway import GatewayError, PaymentGateway
from app.payments.models import Payment, Refund, Transfer, TransferRecipient

log = structlog.get_logger(__name__)

SEND_REFUND = "payments.send_refund"
OPEN = ("pending", "processing", "needs_attention")
# Customer-facing words (the order page). Never "escrow" (CLAUDE.md rule 14).
REASON_TEXT = {
    "change": "Change from your order",
    "skipped_item": "Item not bought",
    "cancelled": "Order cancelled",
    "late_payment": "Payment after the order closed",
    "duplicate": "Paid twice",
    "overpaid": "Paid more than the total",
    "mismatch": "Payment didn't match the total",
    "no_agent": "No agent was free",
    "dispute": "A problem with an item",
}
STATUS_TEXT = {
    "awaiting_approval": "Sending",
    "queued": "Sending",
    "pending": "On its way",
    "processing": "On its way",
    "needs_attention": "We need your account",
    "processed": "Done",
    "failed": "On its way",  # ops retries; the customer isn't asked to do anything
}


class RefundError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _funds_account(refund: Refund) -> str:
    return acct("customer_funds", refund.order_id) if refund.order_id else acct("unmatched_receipts")


async def create(
    session: AsyncSession,
    payment: Payment,
    reason: str,
    amount_kobo: int,
    *,
    key: str,
    needs_approval: bool = False,
    funds_account: str | None = None,
) -> Refund | None:
    """Create a refund once per `key`. Returns None for a zero amount or a repeat. The money
    comes from the order's `customer_funds` unless `funds_account` says otherwise (a dispute
    refund comes from `dispute_losses`, 4B §3.10)."""
    if amount_kobo <= 0:
        return None
    existing = (await session.execute(select(Refund).where(Refund.idempotency_key == key))).scalar_one_or_none()
    if existing is not None:
        return None
    refund = Refund(
        order_id=payment.order_id,
        payment_id=payment.id,
        reason=reason,
        amount_kobo=amount_kobo,
        idempotency_key=key,
        status="awaiting_approval" if needs_approval else "queued",
    )
    session.add(refund)
    await session.flush()
    await Ledger(session).post(
        f"refund:{refund.id}",
        "refund",
        [dr(funds_account or _funds_account(refund), amount_kobo), cr(acct("refunds_payable"), amount_kobo)],
        order_id=refund.order_id,
        memo=reason,
    )
    if not needs_approval:
        await _kick(session, payment.id)
    log.info("refund_created", reason=reason, amount=amount_kobo, approval=needs_approval)
    return refund


async def approve(session: AsyncSession, refund: Refund, by: str) -> None:
    if refund.status != "awaiting_approval":
        raise RefundError("not_awaiting_approval", "this refund isn't waiting for approval")
    refund.status = "queued"
    refund.approved_by = by
    await _kick(session, refund.payment_id)


async def _kick(session: AsyncSession, payment_id: uuid.UUID, delay_s: int = 0) -> None:
    when = datetime.now(UTC) + timedelta(seconds=delay_s) if delay_s else None
    await defer_in_tx(session, SEND_REFUND, payment_id=str(payment_id), scheduled_at=when)


def _outside_window(payment: Payment, windows: dict[str, int], now: datetime) -> bool:
    days = windows.get(payment.channel or "card", windows.get("card", 365))
    paid = payment.paid_at or payment.created_at
    return now - paid > timedelta(days=days)


async def send_next(session: AsyncSession, payment_id: uuid.UUID, gateway: PaymentGateway) -> str:
    """Job body: send the oldest queued refund of a payment unless one is already in flight.
    Idempotent: a refund leaves `queued` before the call, under the payment's row lock."""
    payment = (
        await session.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
    ).scalar_one_or_none()
    if payment is None:
        return "skipped"
    in_flight = (
        await session.execute(select(Refund.id).where(Refund.payment_id == payment_id, Refund.status.in_(OPEN)))
    ).first()
    if in_flight is not None:
        return "busy"
    refund = (
        await session.execute(
            select(Refund)
            .where(Refund.payment_id == payment_id, Refund.status == "queued")
            .order_by(Refund.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if refund is None:
        return "idle"
    settings = await load_settings(session)
    now = datetime.now(UTC)
    if refund.method == "transfer" or _outside_window(payment, settings.get("refunds.window_days"), now):
        return await _by_transfer(session, refund)
    try:
        result = await gateway.refund(transaction_reference=payment.reference, amount_kobo=refund.amount_kobo)
    except GatewayError as exc:
        if exc.retryable:
            raise
        log.warning("refund_api_refused", reason=str(exc)[:200])
        refund.failure_reason = str(exc)[:500]
        return await _by_transfer(session, refund)
    refund.paystack_refund_id = result.refund_id
    _apply_status(refund, result.status)
    return refund.status


async def _by_transfer(session: AsyncSession, refund: Refund) -> str:
    """Outside the refund window (or refused): pay the customer's account by transfer."""
    refund.method = "transfer"
    if refund.account_number_enc is None or refund.account_bank_code is None:
        refund.status = "needs_attention"
        return refund.status
    return await _send_transfer(session, refund)


async def _send_transfer(session: AsyncSession, refund: Refund) -> str:
    from app.payments import transfers
    from app.payments.provider import require_gateway

    assert refund.account_number_enc is not None
    assert refund.account_bank_code is not None
    payment = await session.get_one(Payment, refund.payment_id)
    recipient = TransferRecipient(
        owner_type="customer",
        owner_id=payment.customer_id or refund.id,
        bank_code=refund.account_bank_code,
        account_last4=refund.account_last4 or "",
        account_number_enc=refund.account_number_enc,
        account_name=refund.account_name or "",
        recipient_code=await require_gateway().create_recipient(
            name=refund.account_name or "Runns customer",
            account_number=decrypt_field(refund.account_number_enc),
            bank_code=refund.account_bank_code,
        ),
    )
    session.add(recipient)
    await session.flush()
    await transfers.queue(
        session,
        purpose="refund_fallback",
        ref_id=refund.id,
        recipient=recipient,
        amount_kobo=refund.amount_kobo,
        key=f"refund:{refund.id}",
        order_id=refund.order_id,
    )
    refund.status = "processing"
    return refund.status


def _apply_status(refund: Refund, status: str) -> None:
    mapped = {"needs-attention": "needs_attention", "reversed": "processed"}.get(status, status)
    if mapped in ("pending", "processing", "needs_attention", "processed", "failed"):
        refund.status = mapped


async def on_event(session: AsyncSession, event: str, data: dict[str, Any]) -> bool:
    """refund.* webhooks. Matched by Paystack's refund id, else by the payment reference."""
    refund_id = str(data.get("id") or data.get("refund_id") or "")
    refund = None
    if refund_id:
        refund = (
            await session.execute(select(Refund).where(Refund.paystack_refund_id == refund_id).with_for_update())
        ).scalar_one_or_none()
    if refund is None:
        reference = data.get("transaction_reference") or (data.get("transaction") or {}).get("reference")
        if reference:
            refund = (
                await session.execute(
                    select(Refund)
                    .join(Payment, Payment.id == Refund.payment_id)
                    .where(Payment.reference == str(reference), Refund.status.in_(OPEN), Refund.method == "refund_api")
                    .order_by(Refund.created_at)
                    .limit(1)
                    .with_for_update(of=Refund)
                )
            ).scalar_one_or_none()
    if refund is None:
        return False
    if refund.status == "processed":
        return True
    status = event.removeprefix("refund.")
    _apply_status(refund, status)
    if refund.status == "processed":
        await _processed(session, refund)
    elif refund.status == "failed":
        refund.failure_reason = str(data.get("reason") or data.get("message") or "refund failed")[:500]
        await raise_alert(
            session, "refund_failed", f"Refund of ₦{refund.amount_kobo / 100:,.2f} failed.", ref=str(refund.id)
        )
        await _kick(session, refund.payment_id)
    return True


async def _processed(session: AsyncSession, refund: Refund) -> None:
    refund.status = "processed"
    refund.processed_at = datetime.now(UTC)
    refund.account_number_enc = None  # kept only while the refund runs
    await Ledger(session).post(
        f"refund_paid:{refund.id}",
        "refund_paid",
        [dr(acct("refunds_payable"), refund.amount_kobo), cr(acct("paystack_balance"), refund.amount_kobo)],
        order_id=refund.order_id,
    )
    await _kick(session, refund.payment_id)
    if refund.order_id is not None:
        from app.ledger.settle import request_settle

        await request_settle(session, refund.order_id)


async def on_fallback_transfer(session: AsyncSession, transfer: Transfer, outcome: str) -> None:
    refund = await session.get(Refund, transfer.ref_id, with_for_update=True)
    if refund is None:
        return
    if outcome == "success" and refund.status != "processed":
        await _processed(session, refund)
    elif outcome in ("failed", "reversed"):
        refund.status = "failed"
        refund.failure_reason = transfer.failure_reason or outcome
        await raise_alert(
            session, "refund_failed", f"Refund transfer of ₦{refund.amount_kobo / 100:,.2f} failed.", ref=str(refund.id)
        )


async def retry(session: AsyncSession, refund: Refund, *, by: str, to_transfer: bool = False) -> None:
    """Admin: send a failed refund again, optionally by transfer."""
    if refund.status not in ("failed", "needs_attention"):
        raise RefundError("not_retryable", "only failed or needs-attention refunds can be retried")
    if to_transfer:
        refund.method = "transfer"
    refund.status = "queued"
    refund.approved_by = by
    await _kick(session, refund.payment_id)


# ---- needs attention: the customer gives an account ----


async def submit_account(
    session: AsyncSession, refund: Refund, gateway: PaymentGateway, *, bank_code: str, account_number: str
) -> str:
    """Resolve the account name for the customer to confirm. Nothing is sent yet."""
    if refund.status != "needs_attention":
        raise RefundError("not_needed", "this refund doesn't need an account")
    if not (account_number.isdigit() and len(account_number) == 10):
        raise RefundError("invalid_account", "enter the 10-digit account number")
    try:
        name = await gateway.resolve_account(account_number=account_number, bank_code=bank_code)
    except GatewayError:
        raise RefundError("unresolved", "we couldn't find that account; check the bank and number") from None
    refund.account_bank_code = bank_code
    refund.account_number_enc = encrypt_field(account_number)
    refund.account_last4 = account_number[-4:]
    refund.account_name = name
    return name


async def confirm_account(session: AsyncSession, refund: Refund, gateway: PaymentGateway) -> str:
    if refund.status != "needs_attention" or refund.account_number_enc is None or refund.account_bank_code is None:
        raise RefundError("not_ready", "give the account first")
    if refund.method == "transfer" or refund.paystack_refund_id is None:
        return await _send_transfer(session, refund)
    bank = next((b for b in await gateway.banks() if b.code == refund.account_bank_code), None)
    if bank is None:
        raise RefundError("unknown_bank", "choose your bank from the list")
    try:
        result = await gateway.retry_refund(
            refund_id=refund.paystack_refund_id,
            account_number=decrypt_field(refund.account_number_enc),
            bank_id=bank.id,
        )
    except GatewayError as exc:
        if exc.retryable:
            raise RefundError("try_again", "Paystack is busy; try again in a minute") from None
        return await _send_transfer(session, refund)
    _apply_status(refund, result.status)
    if refund.status == "needs_attention":
        refund.status = "processing"
    return refund.status


def public(refund: Refund) -> dict[str, Any]:
    """The order page's refund card. Only the last 4 digits of an account are shown."""
    return {
        "id": str(refund.id),
        "amount_kobo": refund.amount_kobo,
        "reason": REASON_TEXT.get(refund.reason, "Money back"),
        "status": refund.status,
        "status_text": STATUS_TEXT.get(refund.status, "On its way"),
        "needs_account": refund.status == "needs_attention",
        "account_last4": refund.account_last4,
        "account_name": refund.account_name if refund.status == "needs_attention" else None,
        "created_at": refund.created_at.isoformat(),
    }
