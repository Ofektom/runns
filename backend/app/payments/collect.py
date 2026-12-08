"""Collecting an order's money (spec phase-3 §3.4).

Only `apply_charge` funds an order, and only from a charge the server got from Paystack
itself: the `charge.success` webhook or a server-side Verify. The browser's popup callback
never funds anything.

Journals (spec §3.5): `collect:{reference}` Dr paystack_clearing Cr customer_funds:{order}
(Cr unmatched_receipts when the money matches no order), and `collect_fee:{reference}`
Dr provider_fees Cr paystack_clearing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.core.config import Settings
from app.dispatch import offers
from app.jobs.defer import defer_in_tx
from app.ledger.service import Ledger, acct, cr, dr
from app.ops.alerts import raise_alert
from app.orders.models import Order, OrderStatus
from app.orders.state_machine import SYSTEM, OrderEventName, lock_order, record_event, transition
from app.payments import refunds
from app.payments.gateway import Charge, GatewayError, PaymentGateway
from app.payments.models import DedicatedAccount, Payment

log = structlog.get_logger(__name__)

APPLY_CHARGE = "payments.apply_charge"
DONE = ("success", "partial", "late", "duplicate", "mismatch")


class CollectError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CheckoutStart:
    reference: str
    access_code: str
    authorization_url: str
    amount_kobo: int
    public_key: str


def customer_email(settings: Settings, customer_id: uuid.UUID | None, order: Order) -> str:
    """Paystack needs an email; customers give a phone. Never a real address of theirs."""
    who = customer_id or order.id
    return f"c-{who}@{settings.paystack_customer_email_domain}"


async def start_checkout(
    session: AsyncSession, order: Order, gateway: PaymentGateway, settings: Settings, *, callback_url: str
) -> CheckoutStart:
    """Initialise (or reuse) a Paystack transaction for the order's exact total."""
    if order.status != OrderStatus.awaiting_payment or order.total_kobo is None:
        raise CollectError("not_payable", f"an order that is {order.status} can't be paid")
    now = datetime.now(UTC)
    if order.payment_expires_at is not None and order.payment_expires_at <= now:
        raise CollectError("window_passed", "the time to pay has passed")
    open_payment = (
        await session.execute(
            select(Payment)
            .where(
                Payment.order_id == order.id,
                Payment.kind == "checkout",
                Payment.quote_version == order.quote_version,
                Payment.status.in_(("initialized", "pending")),
                Payment.amount_kobo == order.total_kobo,
            )
            .order_by(Payment.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if open_payment is not None and open_payment.access_code:
        open_payment.status = "pending"
        return CheckoutStart(
            open_payment.reference,
            open_payment.access_code,
            "",
            open_payment.amount_kobo,
            gateway.public_key,
        )
    attempts = (
        await session.execute(select(func.count()).select_from(Payment).where(Payment.order_id == order.id))
    ).scalar_one()
    reference = f"RNP-{order.code}-{order.quote_version}-{attempts + 1}"
    views = await load_settings(session)
    try:
        checkout = await gateway.initialize(
            email=customer_email(settings, order.customer_id, order),
            amount_kobo=order.total_kobo,
            reference=reference,
            channels=list(views.get("payments.checkout_channels")),
            metadata={"order_id": str(order.id), "order_code": order.code, "quote_version": order.quote_version},
            callback_url=callback_url,
        )
    except GatewayError as exc:
        log.warning("checkout_init_failed", order=order.code, error=str(exc)[:200])
        raise CollectError("gateway_unavailable", "payment is unavailable right now; try again") from None
    session.add(
        Payment(
            order_id=order.id,
            customer_id=order.customer_id,
            provider="paystack",
            kind="checkout",
            reference=reference,
            quote_version=order.quote_version,
            amount_kobo=order.total_kobo,
            status="pending",
            access_code=checkout.access_code,
            expires_at=order.payment_expires_at,
        )
    )
    await session.flush()
    log.info("checkout_started", order=order.code, reference=reference, amount=order.total_kobo)
    return CheckoutStart(
        reference, checkout.access_code, checkout.authorization_url, order.total_kobo, gateway.public_key
    )


async def defer_apply(session: AsyncSession, charge: Charge) -> None:
    await defer_in_tx(
        session,
        APPLY_CHARGE,
        reference=charge.reference,
        charge=charge_json(charge),
        queueing_lock=f"charge:{charge.reference}",
    )


def charge_json(charge: Charge) -> dict[str, Any]:
    return {
        "reference": charge.reference,
        "status": charge.status,
        "amount_kobo": charge.amount_kobo,
        "fee_kobo": charge.fee_kobo,
        "channel": charge.channel,
        "paid_at": charge.paid_at.isoformat() if charge.paid_at else None,
        "payer_last4": charge.payer_last4,
        "payer_bank": charge.payer_bank,
        "customer_code": charge.customer_code,
        "metadata": charge.metadata,
    }


def charge_from_json(data: dict[str, Any]) -> Charge:
    paid = data.get("paid_at")
    return Charge(
        reference=data["reference"],
        status=data["status"],
        amount_kobo=int(data["amount_kobo"]),
        fee_kobo=int(data["fee_kobo"]),
        channel=data.get("channel"),
        paid_at=datetime.fromisoformat(paid) if paid else None,
        payer_last4=data.get("payer_last4"),
        payer_bank=data.get("payer_bank"),
        customer_code=data.get("customer_code"),
        metadata=data.get("metadata") or {},
    )


def _channel(charge: Charge) -> str | None:
    return "dva" if charge.channel == "dedicated_nuban" else charge.channel


async def _post_collection(
    session: AsyncSession, charge: Charge, funds_account: str, order_id: uuid.UUID | None
) -> None:
    ledger = Ledger(session)
    await ledger.post(
        f"collect:{charge.reference}",
        "collect",
        [dr(acct("paystack_clearing"), charge.amount_kobo), cr(funds_account, charge.amount_kobo)],
        order_id=order_id,
    )
    await ledger.post(
        f"collect_fee:{charge.reference}",
        "collect_fee",
        [dr(acct("provider_fees"), charge.fee_kobo), cr(acct("paystack_clearing"), charge.fee_kobo)],
        order_id=order_id,
    )


async def apply_charge(session: AsyncSession, charge: Charge) -> str:
    """Job body: fund the order, or record a late, duplicate or mismatched payment and refund it.
    Idempotent: a payment that already reached an outcome is left alone, and every journal
    and refund has its own key."""
    if charge.status != "success":
        return "ignored"
    payment = (
        await session.execute(select(Payment).where(Payment.reference == charge.reference).with_for_update())
    ).scalar_one_or_none()
    if payment is None and charge.channel == "dedicated_nuban":
        payment = await _dva_payment(session, charge)
    if payment is None:
        await _unmatched(session, charge)
        return "unmatched"
    if payment.status in DONE:
        return "already"
    payment.paid_kobo = charge.amount_kobo
    payment.fee_kobo = charge.fee_kobo
    payment.channel = _channel(charge)
    payment.paid_at = charge.paid_at or datetime.now(UTC)
    payment.payer_account_last4 = charge.payer_last4
    payment.payer_bank = (charge.payer_bank or "")[:80] or None
    if payment.order_id is None:
        payment.status = "late"
        await _post_collection(session, charge, acct("unmatched_receipts"), None)
        await refunds.create(session, payment, "late_payment", charge.amount_kobo, key=f"late:{payment.reference}")
        return "late"

    order = await lock_order(session, payment.order_id)
    await _post_collection(session, charge, acct("customer_funds", order.id), order.id)
    funded_by_other = (
        await session.execute(
            select(Payment.id).where(
                Payment.order_id == order.id, Payment.status == "success", Payment.id != payment.id
            )
        )
    ).first()
    if funded_by_other is not None:
        return await _refund_all(session, payment, order, "duplicate")
    if order.status != OrderStatus.awaiting_payment:
        return await _refund_all(session, payment, order, "late_payment", status="late")
    if payment.quote_version is not None and payment.quote_version != order.quote_version:
        return await _refund_all(session, payment, order, "late_payment", status="late")
    due = order.total_kobo or 0
    if payment.kind == "dva":
        return await _dva_apply(session, payment, order, due)
    if charge.amount_kobo < due:
        return await _refund_all(session, payment, order, "mismatch", status="mismatch", alert=True)

    payment.status = "success"
    order.paid_at = payment.paid_at
    await transition(
        session,
        order.id,
        OrderEventName.pay,
        SYSTEM,
        data={"reference": payment.reference, "amount": charge.amount_kobo, "channel": payment.channel},
    )
    await offers.start(session, order)
    held = await Ledger(session).balance(acct("customer_funds", order.id))
    if held > due:
        await refunds.create(session, payment, "overpaid", held - due, key=f"overpaid:{payment.reference}")
    log.info("order_funded", order=order.code, reference=payment.reference, amount=charge.amount_kobo)
    return "funded"


async def _refund_all(
    session: AsyncSession,
    payment: Payment,
    order: Order,
    reason: str,
    *,
    status: str | None = None,
    alert: bool = False,
) -> str:
    payment.status = status or reason
    await record_event(
        session, order, "payment_refunded", SYSTEM, data={"reference": payment.reference, "reason": reason}
    )
    if alert:
        await raise_alert(
            session,
            "payment_mismatch",
            f"Payment {payment.reference} didn't match {order.code}'s total; refunded.",
            ref=payment.reference,
        )
    await refunds.create(session, payment, reason, payment.paid_kobo, key=f"{reason}:{payment.reference}")
    log.warning("payment_refunded", order=order.code, reference=payment.reference, reason=reason)
    return payment.status


async def _unmatched(session: AsyncSession, charge: Charge) -> None:
    """A charge with a reference we never issued: keep the money visible, tell ops."""
    await _post_collection(session, charge, acct("unmatched_receipts"), None)
    await raise_alert(
        session,
        "payment_unmatched",
        f"Paystack reported ₦{charge.amount_kobo / 100:,.2f} for a reference Runns doesn't know.",
        ref=charge.reference,
        severity="critical",
    )


# ---- WhatsApp: the customer's dedicated account (features.whatsapp_dva) ----


async def _dva_payment(session: AsyncSession, charge: Charge) -> Payment | None:
    """A transfer into a customer's dedicated account: match it to their one open order."""
    if not charge.customer_code:
        return None
    account = (
        await session.execute(
            select(DedicatedAccount).where(DedicatedAccount.paystack_customer_code == charge.customer_code)
        )
    ).scalar_one_or_none()
    if account is None:
        return None
    order = (
        await session.execute(
            select(Order)
            .where(Order.customer_id == account.customer_id, Order.status == OrderStatus.awaiting_payment)
            .order_by(Order.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    payment = Payment(
        order_id=order.id if order else None,
        customer_id=account.customer_id,
        provider="paystack",
        kind="dva",
        reference=charge.reference,
        quote_version=order.quote_version if order else None,
        amount_kobo=(order.total_kobo or 0) if order else charge.amount_kobo,
        status="pending",
    )
    session.add(payment)
    await session.flush()
    return payment


async def _dva_apply(session: AsyncSession, payment: Payment, order: Order, due: int) -> str:
    """Transfers into the dedicated account add up: while short, hold what came in (status
    `partial`) and ask once for the rest (it replaces the next status message, so the WhatsApp
    budget stays at 6). The transfer that brings the total to the order's funds it."""
    held = await Ledger(session).balance(acct("customer_funds", order.id))
    payment.status = "partial" if held < due else "success"
    if held >= due:
        order.paid_at = payment.paid_at
        await transition(session, order.id, OrderEventName.pay, SYSTEM, data={"reference": payment.reference})
        await offers.start(session, order)
        if held > due:
            await refunds.create(session, payment, "overpaid", held - due, key=f"overpaid:{payment.reference}")
        return "funded"
    await record_event(
        session, order, "payment_short", SYSTEM, data={"received_kobo": held, "remaining_kobo": due - held}
    )
    return "underpaid"


# ---- the order page: "Confirming your payment…" and the verify fallback ----


async def status_for(
    session: AsyncSession, order: Order, gateway: PaymentGateway | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Payment status for the order page. After `payments.verify_after_seconds` with no
    webhook, ask Paystack once; a success there goes through the same apply_charge job."""
    now = now or datetime.now(UTC)
    payment = (
        await session.execute(
            select(Payment).where(Payment.order_id == order.id).order_by(Payment.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if payment is None:
        return {"status": "none", "funded": order.paid_at is not None}
    wait = (await load_settings(session)).get_int("payments.verify_after_seconds")
    if (
        gateway is not None
        and payment.status == "pending"
        and payment.verified_at is None
        and now - payment.created_at >= timedelta(seconds=wait)
    ):
        payment.verified_at = now
        try:
            charge = await gateway.verify(payment.reference)
        except GatewayError:
            charge = None
        if charge is not None and charge.status == "success":
            await defer_apply(session, charge)
        elif charge is not None and charge.status == "failed":
            payment.status = "failed"  # "abandoned" may still be paid by transfer: keep waiting
    return {
        "status": payment.status,
        "reference": payment.reference,
        "funded": order.paid_at is not None,
        "channel": payment.channel,
    }
