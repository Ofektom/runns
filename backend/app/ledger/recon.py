"""Nightly reconciliation (spec phase-3 §3.10): Paystack's records for one Lagos day against
ours, plus internal checks. Every gap opens a `recon_issues` row and an alert; an admin
resolves it with a note. Settlements found here are journalled (Dr paystack_balance
Cr paystack_clearing) and mark their payments settled.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.ledger.models import LedgerEntry, LedgerJournal, ReconIssue, ReconRun
from app.ledger.service import Ledger, acct, cr, dr
from app.ops.alerts import raise_alert
from app.orders.models import Order, OrderStatus
from app.orders.slots import LAGOS
from app.payments.gateway import GatewayError, PaymentGateway
from app.payments.models import Payment, Refund, Transfer

log = structlog.get_logger(__name__)


class _Run:
    def __init__(self, session: AsyncSession, run: ReconRun) -> None:
        self.session, self.run = session, run
        self.checked = 0
        self.seen: set[tuple[str, str]] = set()

    async def issue(self, kind: str, ref: str, expected: int | None = None, actual: int | None = None) -> None:
        if (kind, ref) in self.seen:
            return
        self.seen.add((kind, ref))
        self.session.add(
            ReconIssue(run_id=self.run.id, kind=kind, ref=ref[:200], expected_kobo=expected, actual_kobo=actual)
        )
        await raise_alert(
            self.session,
            "recon_issue",
            f"Reconciliation {self.run.day.isoformat()}: {kind} for {ref}",
            ref=f"{kind}:{ref}"[:200],
        )


def day_window(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0, 0), tzinfo=LAGOS).astimezone(UTC)
    return start, start + timedelta(days=1)


async def run_recon(session: AsyncSession, gateway: PaymentGateway, day: date) -> ReconRun:
    run = (await session.execute(select(ReconRun).where(ReconRun.day == day))).scalar_one_or_none()
    if run is not None and run.status != "failed":
        return run
    if run is None:
        run = ReconRun(day=day, status="running")
        session.add(run)
        await session.flush()
    r = _Run(session, run)
    start, end = day_window(day)
    try:
        await _transactions(r, gateway, start, end)
        await _settlements(r, gateway, start, end)
        await _transfers(r, gateway, start, end)
        await _refunds(r, gateway, start, end)
        await _balance(r, gateway)
    except GatewayError as exc:
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        await raise_alert(session, "recon_failed", f"Reconciliation {day} couldn't reach Paystack: {exc}", ref=str(day))
        return run
    await _internal(r)
    run.checked = r.checked
    run.issues = len(r.seen)
    run.status = "issues" if r.seen else "clean"
    run.finished_at = datetime.now(UTC)
    log.info("recon_done", day=day.isoformat(), checked=r.checked, issues=len(r.seen))
    return run


async def _transactions(r: _Run, gateway: PaymentGateway, start: datetime, end: datetime) -> None:
    ledger = Ledger(r.session)
    for charge in await gateway.transactions(start, end):
        if charge.status != "success":
            continue
        r.checked += 1
        payment = (
            await r.session.execute(select(Payment).where(Payment.reference == charge.reference))
        ).scalar_one_or_none()
        if payment is None:
            if not await ledger.posted(f"collect:{charge.reference}"):
                await r.issue("payment_missing", charge.reference, charge.amount_kobo, None)
            continue
        if payment.paid_kobo != charge.amount_kobo:
            await r.issue("payment_amount", charge.reference, charge.amount_kobo, payment.paid_kobo)
        if payment.fee_kobo != charge.fee_kobo:
            await r.issue("payment_fee", charge.reference, charge.fee_kobo, payment.fee_kobo)
        if not await ledger.posted(f"collect:{charge.reference}"):
            await r.issue("collect_journal_missing", charge.reference, charge.amount_kobo, None)


async def _settlements(r: _Run, gateway: PaymentGateway, start: datetime, end: datetime) -> None:
    ledger = Ledger(r.session)
    for settlement in await gateway.settlements(start, end):
        r.checked += 1
        await ledger.post(
            f"settle:{settlement.id}",
            "settle",
            [
                dr(acct("paystack_balance"), settlement.amount_kobo),
                cr(acct("paystack_clearing"), settlement.amount_kobo),
            ],
            memo=f"{len(settlement.references)} transactions",
            by="recon",
        )
        expected = 0
        for ref in settlement.references:
            payment = (await r.session.execute(select(Payment).where(Payment.reference == ref))).scalar_one_or_none()
            if payment is None:
                continue
            payment.settled_at = payment.settled_at or settlement.settled_at or datetime.now(UTC)
            expected += payment.paid_kobo - payment.fee_kobo
        if settlement.references and expected != settlement.amount_kobo:
            await r.issue("settlement_amount", settlement.id, expected, settlement.amount_kobo)


async def _transfers(r: _Run, gateway: PaymentGateway, start: datetime, end: datetime) -> None:
    for result in await gateway.transfers(start, end):
        r.checked += 1
        ours = (
            await r.session.execute(select(Transfer).where(Transfer.reference == result.reference))
        ).scalar_one_or_none()
        if ours is None:
            await r.issue("transfer_unknown", result.reference)
        elif result.status in ("success", "failed", "reversed") and ours.status != result.status:
            await r.issue("transfer_status", result.reference)
        elif ours.status == "success" and result.fee_kobo is not None:
            ours_fee = (ours.fee_kobo or 0) + (ours.stamp_duty_kobo or 0)
            if ours_fee != result.fee_kobo:
                await r.issue("transfer_fee", result.reference, result.fee_kobo, ours_fee)


async def _refunds(r: _Run, gateway: PaymentGateway, start: datetime, end: datetime) -> None:
    for refund_id, _status, amount in await gateway.refunds(start, end):
        r.checked += 1
        ours = (
            await r.session.execute(select(Refund).where(Refund.paystack_refund_id == refund_id))
        ).scalar_one_or_none()
        if ours is None:
            await r.issue("refund_unknown", refund_id, amount, None)
        elif ours.amount_kobo != amount:
            await r.issue("refund_amount", refund_id, amount, ours.amount_kobo)


async def _balance(r: _Run, gateway: PaymentGateway) -> None:
    actual = await gateway.balance()
    booked = await Ledger(r.session).balance(acct("paystack_balance"))
    r.checked += 1
    if actual != booked:
        await r.issue("balance_drift", "paystack_balance", booked, actual)


async def _internal(r: _Run) -> None:
    unbalanced = (
        await r.session.execute(
            select(LedgerJournal.idempotency_key)
            .join(LedgerEntry, LedgerEntry.journal_id == LedgerJournal.id)
            .group_by(LedgerJournal.id)
            .having(func.sum(LedgerEntry.debit_kobo) != func.sum(LedgerEntry.credit_kobo))
        )
    ).scalars()
    for key in unbalanced:
        await r.issue("journal_unbalanced", key)
    ledger = Ledger(r.session)
    for order in (await r.session.execute(select(Order).where(Order.status == OrderStatus.settled))).scalars():
        held = await ledger.balance(acct("customer_funds", order.id))
        if held != 0:
            await r.issue("settled_with_funds", order.code, 0, held)
    sla = timedelta(hours=(await load_settings(r.session)).get_int("recon.settle_sla_hours"))
    overdue = (
        await r.session.execute(
            select(Order.code).where(
                Order.status == OrderStatus.completed, Order.completed_at < datetime.now(UTC) - sla
            )
        )
    ).scalars()
    for code in overdue:
        await r.issue("settle_overdue", code)
