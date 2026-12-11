"""Admin Finance (minimal until Phase 5's design): reconciliation, payouts, refunds, failed
tranches, an order's ledger, and alerts.

Roles: owner and finance act (approve payouts and refunds, retry, resolve issues); ops views;
support and marketing don't see Finance. Every action writes `audit_log` with before and after.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.agents.models import PayoutBatch, PayoutLine
from app.agents.payouts import PayoutError
from app.agents.payouts import approve as approve_batch
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.core.errors import ProblemError
from app.escrow import service as escrow
from app.escrow.models import Tranche
from app.ledger.models import LedgerAccount, LedgerEntry, LedgerJournal, ReconIssue, ReconRun
from app.ledger.settle import blockers
from app.ops.models import Alert
from app.orders.models import Order, OrderEvent
from app.payments import refunds as refund_service
from app.payments.models import Payment, Refund

router = APIRouter(prefix="/v1/admin", tags=["admin-finance"])

ViewDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.finance, AdminRole.ops))]
ActDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.finance))]
AnyAdminDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]


def _audit(session: SessionDep, admin: AdminUser, meta: Any, action: str, kind: str, entity: Any, **kw: Any) -> None:
    audit.record(
        session,
        action,
        actor_admin_id=admin.id,
        entity_type=kind,
        entity_id=entity,
        ip=meta.ip,
        user_agent=meta.user_agent,
        **kw,
    )


# ---- reconciliation ----


class ReconRunOut(BaseModel):
    day: date
    status: str
    checked: int
    issues: int
    finished_at: datetime | None


class ReconIssueOut(BaseModel):
    id: uuid.UUID
    day: date
    kind: str
    ref: str
    expected_kobo: int | None
    actual_kobo: int | None
    status: str
    note: str | None
    resolved_by: str | None


class ReconOut(BaseModel):
    runs: list[ReconRunOut]
    issues: list[ReconIssueOut]
    # 4B §3.10: what dispute refunds cost Runns so far (refunds less recoveries), and the part
    # still expected from at-fault agents' guarantors.
    dispute_losses_kobo: int = 0
    dispute_open_recovery_kobo: int = 0


@router.get("/finance/recon", response_model=ReconOut)
async def recon(_: ViewDep, session: SessionDep, day: Annotated[date | None, Query(alias="date")] = None) -> ReconOut:
    runs = (await session.execute(select(ReconRun).order_by(ReconRun.day.desc()).limit(14))).scalars().all()
    stmt = select(ReconIssue, ReconRun.day).join(ReconRun, ReconRun.id == ReconIssue.run_id)
    stmt = stmt.where(ReconRun.day == day) if day else stmt.where(ReconIssue.status == "open")
    issues = (await session.execute(stmt.order_by(ReconIssue.created_at.desc()).limit(200))).all()
    from app.disputes import service as disputes
    from app.disputes.models import Dispute
    from app.ledger.service import Ledger, acct

    decided = (
        await session.execute(select(Dispute).where(Dispute.status.in_(("upheld", "partial")), Dispute.fault != "none"))
    ).scalars()
    open_recovery = sum([await disputes.recoverable_kobo(session, d) for d in decided])
    return ReconOut(
        dispute_losses_kobo=await Ledger(session).balance(acct("dispute_losses")),
        dispute_open_recovery_kobo=open_recovery,
        runs=[
            ReconRunOut(day=r.day, status=r.status, checked=r.checked, issues=r.issues, finished_at=r.finished_at)
            for r in runs
        ],
        issues=[
            ReconIssueOut(
                id=i.id,
                day=d,
                kind=i.kind,
                ref=i.ref,
                expected_kobo=i.expected_kobo,
                actual_kobo=i.actual_kobo,
                status=i.status,
                note=i.note,
                resolved_by=i.resolved_by,
            )
            for i, d in issues
        ],
    )


class ResolveIn(BaseModel):
    note: str = Field(min_length=3, max_length=500)


@router.post("/finance/recon/issues/{issue_id}/resolve", response_model=ReconIssueOut)
async def resolve_issue(
    issue_id: uuid.UUID, body: ResolveIn, admin: ActDep, session: SessionDep, meta: MetaDep
) -> ReconIssueOut:
    issue = await session.get(ReconIssue, issue_id, with_for_update=True)
    if issue is None:
        raise ProblemError(404, "Issue not found")
    if issue.status != "open":
        raise ProblemError(409, "Already resolved")
    issue.status, issue.note, issue.resolved_by, issue.resolved_at = (
        "resolved",
        body.note,
        str(admin.id),
        datetime.now(UTC),
    )
    _audit(session, admin, meta, "recon.issue_resolved", "recon_issue", issue.id,
           before={"status": "open"}, after={"status": "resolved", "note": body.note})  # fmt: skip
    run = await session.get_one(ReconRun, issue.run_id)
    await session.commit()
    return ReconIssueOut(
        id=issue.id, day=run.day, kind=issue.kind, ref=issue.ref, expected_kobo=issue.expected_kobo,
        actual_kobo=issue.actual_kobo, status=issue.status, note=issue.note, resolved_by=issue.resolved_by,
    )  # fmt: skip


# ---- payouts ----


class PayoutLineOut(BaseModel):
    id: uuid.UUID
    owner_type: str
    owner_id: uuid.UUID
    gross_kobo: int
    messages_kobo: int
    reserve_kobo: int
    fee_kobo: int
    net_kobo: int
    status: str


class PayoutBatchOut(BaseModel):
    id: uuid.UUID
    day: date
    status: str
    approved_by: str | None
    total_net_kobo: int
    lines: list[PayoutLineOut]


async def _batch_out(session: SessionDep, batch: PayoutBatch) -> PayoutBatchOut:
    lines = (await session.execute(select(PayoutLine).where(PayoutLine.batch_id == batch.id))).scalars().all()
    return PayoutBatchOut(
        id=batch.id,
        day=batch.day,
        status=batch.status,
        approved_by=batch.approved_by,
        total_net_kobo=sum(x.net_kobo for x in lines),
        lines=[
            PayoutLineOut(
                id=x.id,
                owner_type=x.owner_type,
                owner_id=x.owner_id,
                gross_kobo=x.gross_kobo,
                messages_kobo=x.messages_kobo,
                reserve_kobo=x.reserve_kobo,
                fee_kobo=x.fee_kobo,
                net_kobo=x.net_kobo,
                status=x.status,
            )
            for x in lines
        ],
    )


@router.get("/finance/payouts", response_model=list[PayoutBatchOut])
async def payouts(_: ViewDep, session: SessionDep) -> list[PayoutBatchOut]:
    batches = (await session.execute(select(PayoutBatch).order_by(PayoutBatch.day.desc()).limit(14))).scalars()
    return [await _batch_out(session, b) for b in batches]


@router.post("/finance/payouts/{batch_id}/approve", response_model=PayoutBatchOut)
async def approve_payouts(batch_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> PayoutBatchOut:
    batch = await session.get(PayoutBatch, batch_id, with_for_update=True)
    if batch is None:
        raise ProblemError(404, "Batch not found")
    before = batch.status
    try:
        await approve_batch(session, batch, by=str(admin.id))
    except PayoutError as exc:
        raise ProblemError(409, "Can't approve", str(exc), code=exc.code) from None
    out = await _batch_out(session, batch)
    _audit(session, admin, meta, "payouts.approved", "payout_batch", batch.id,
           before={"status": before}, after={"status": batch.status, "total_net_kobo": out.total_net_kobo})  # fmt: skip
    await session.commit()
    return out


# ---- refunds ----


class AdminRefundOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID | None
    order_code: str | None
    reason: str
    amount_kobo: int
    method: str
    status: str
    account_last4: str | None
    failure_reason: str | None
    created_at: datetime


@router.get("/finance/refunds", response_model=list[AdminRefundOut])
async def list_refunds(
    _: ViewDep, session: SessionDep, status: Annotated[str | None, Query(max_length=20)] = None
) -> list[AdminRefundOut]:
    stmt = select(Refund, Order.code).outerjoin(Order, Order.id == Refund.order_id)
    if status:
        stmt = stmt.where(Refund.status == status)
    else:
        stmt = stmt.where(Refund.status.in_(("awaiting_approval", "needs_attention", "failed", "pending", "queued")))
    rows = (await session.execute(stmt.order_by(Refund.created_at.desc()).limit(200))).all()
    return [_refund_out(r, code) for r, code in rows]


def _refund_out(r: Refund, code: str | None) -> AdminRefundOut:
    return AdminRefundOut(
        id=r.id,
        order_id=r.order_id,
        order_code=code,
        reason=r.reason,
        amount_kobo=r.amount_kobo,
        method=r.method,
        status=r.status,
        account_last4=r.account_last4,
        failure_reason=r.failure_reason,
        created_at=r.created_at,
    )


class RetryIn(BaseModel):
    to_transfer: bool = False


async def _refund(session: SessionDep, refund_id: uuid.UUID) -> Refund:
    refund = await session.get(Refund, refund_id, with_for_update=True)
    if refund is None:
        raise ProblemError(404, "Refund not found")
    return refund


@router.post("/finance/refunds/{refund_id}/retry", response_model=AdminRefundOut)
async def retry_refund(
    refund_id: uuid.UUID, body: RetryIn, admin: ActDep, session: SessionDep, meta: MetaDep
) -> AdminRefundOut:
    refund = await _refund(session, refund_id)
    before = {"status": refund.status, "method": refund.method}
    try:
        await refund_service.retry(session, refund, by=str(admin.id), to_transfer=body.to_transfer)
    except refund_service.RefundError as exc:
        raise ProblemError(409, "Can't retry", str(exc), code=exc.code) from None
    _audit(session, admin, meta, "refund.retried", "refund", refund.id,
           before=before, after={"status": refund.status, "method": refund.method})  # fmt: skip
    code = (await session.get(Order, refund.order_id)).code if refund.order_id else None  # type: ignore[union-attr]
    await session.commit()
    return _refund_out(refund, code)


@router.post("/finance/refunds/{refund_id}/approve", response_model=AdminRefundOut)
async def approve_refund(refund_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> AdminRefundOut:
    refund = await _refund(session, refund_id)
    try:
        await refund_service.approve(session, refund, by=str(admin.id))
    except refund_service.RefundError as exc:
        raise ProblemError(409, "Can't approve", str(exc), code=exc.code) from None
    _audit(session, admin, meta, "refund.approved", "refund", refund.id,
           before={"status": "awaiting_approval"}, after={"status": refund.status})  # fmt: skip
    code = (await session.get(Order, refund.order_id)).code if refund.order_id else None  # type: ignore[union-attr]
    await session.commit()
    return _refund_out(refund, code)


@router.post("/finance/tranches/{tranche_id}/retry", status_code=204)
async def retry_tranche(tranche_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> None:
    try:
        await escrow.retry_tranche(session, tranche_id)
    except escrow.EscrowError as exc:
        raise ProblemError(409, "Can't retry", str(exc), code=exc.code) from None
    _audit(session, admin, meta, "tranche.retried", "tranche", tranche_id, before={"status": "failed"},
           after={"status": "sending"})  # fmt: skip
    await session.commit()


# ---- the float: same-day gate and owner top-ups (Phase 4B, 0.8-0.10) ----

OwnerDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner))]


class SameDayOut(BaseModel):
    open: bool
    reason: str
    available_kobo: int
    balance_source: str
    safety_margin_kobo: int
    committed: dict[str, int]
    committed_kobo: int
    headroom_kobo: int
    now_hours: dict[str, str]
    same_day_enabled: bool
    owner_funding_kobo: int


@router.get("/finance/same-day", response_model=SameDayOut)
async def same_day(_: ViewDep, session: SessionDep) -> SameDayOut:
    from app.ledger.service import Ledger, acct
    from app.payments.float_check import gate_status

    status = await gate_status(session)
    funded = await Ledger(session).balance(acct("owner_funding"))
    return SameDayOut(**status, owner_funding_kobo=funded)


class TopUpIn(BaseModel):
    amount_kobo: int = Field(gt=0, le=10_000_000_000)
    reference: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")
    note: str = Field(min_length=3, max_length=300)


class TopUpOut(BaseModel):
    key: str
    amount_kobo: int
    owner_funding_kobo: int


@router.post("/finance/float-topups", response_model=TopUpOut, status_code=201)
async def record_topup(body: TopUpIn, owner: OwnerDep, session: SessionDep, meta: MetaDep) -> TopUpOut:
    """The owner added their own money to the Paystack balance (a dashboard top-up). Records
    it so reconciliation doesn't see drift: Dr paystack_balance, Cr owner_funding."""
    from app.ledger.service import Ledger, acct, cr, dr

    key = f"float_topup:{body.reference}"
    ledger = Ledger(session)
    if await ledger.posted(key):
        raise ProblemError(409, "Already recorded", "A top-up with this reference is already recorded.")
    await ledger.post(
        key,
        "float_topup",
        [dr(acct("paystack_balance"), body.amount_kobo), cr(acct("owner_funding"), body.amount_kobo)],
        memo=body.note,
        by=str(owner.id),
    )
    _audit(session, owner, meta, "float.topup_recorded", "journal", key,
           after={"amount_kobo": body.amount_kobo, "note": body.note})  # fmt: skip
    funded = await ledger.balance(acct("owner_funding"))
    await session.commit()
    return TopUpOut(key=key, amount_kobo=body.amount_kobo, owner_funding_kobo=funded)


# ---- an order's money ----


class EntryOut(BaseModel):
    account: str
    debit_kobo: int
    credit_kobo: int


class JournalOut(BaseModel):
    key: str
    kind: str
    memo: str | None
    posted_at: datetime
    entries: list[EntryOut]


class OrderMoneyOut(BaseModel):
    code: str
    status: str
    total_kobo: int | None
    paid_at: datetime | None
    settled_at: datetime | None
    settle_blockers: list[str]
    events: list[dict[str, Any]]
    payments: list[dict[str, Any]]
    tranches: list[dict[str, Any]]
    purchases: list[dict[str, Any]]
    journals: list[JournalOut]
    buy_from: str | None = None  # the place the customer named, if any (4B §3.17)
    check_in: dict[str, Any] | None = None  # the latest M1: where (label), distance, rough GPS


@router.get("/orders/{order_id}/ledger", response_model=OrderMoneyOut)
async def order_ledger(order_id: uuid.UUID, _: ViewDep, session: SessionDep) -> OrderMoneyOut:
    order = await session.get(Order, order_id)
    if order is None:
        raise ProblemError(404, "Order not found")
    events = (
        await session.execute(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.created_at))
    ).scalars()
    journals = (
        (
            await session.execute(
                select(LedgerJournal).where(LedgerJournal.order_id == order.id).order_by(LedgerJournal.posted_at)
            )
        )
        .scalars()
        .all()
    )
    entries = (
        await session.execute(
            select(LedgerEntry, LedgerAccount.code)
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerEntry.journal_id.in_([j.id for j in journals]))
        )
    ).all()
    by_journal: dict[uuid.UUID, list[EntryOut]] = {}
    for e, code in entries:
        by_journal.setdefault(e.journal_id, []).append(
            EntryOut(account=code, debit_kobo=e.debit_kobo, credit_kobo=e.credit_kobo)
        )
    payments = (await session.execute(select(Payment).where(Payment.order_id == order.id))).scalars()
    tranches = (
        await session.execute(select(Tranche).where(Tranche.order_id == order.id).order_by(Tranche.seq))
    ).scalars()
    from app.orders.models import OrderItem, OrderPurchase

    purchases = (
        await session.execute(
            select(OrderPurchase, OrderItem)
            .join(OrderItem, OrderItem.id == OrderPurchase.order_item_id)
            .where(OrderPurchase.order_id == order.id)
            .order_by(OrderPurchase.recorded_at)
        )
    ).all()
    from app.escrow.models import Milestone

    m1 = (
        await session.execute(
            select(Milestone)
            .where(Milestone.order_id == order.id, Milestone.kind == "M1")
            .order_by(Milestone.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    check_in = None
    if m1 is not None:
        check_in = {
            "passed": m1.passed,
            "reason": m1.reason,
            "place": m1.evidence.get("place"),
            "distance_m": m1.evidence.get("distance_m"),
            "gps_rough": bool(m1.evidence.get("gps_rough")),
            "at": m1.created_at,
        }
    return OrderMoneyOut(
        buy_from=((order.details or {}).get("buy_from") or {}).get("label"),
        check_in=check_in,
        code=order.code,
        status=order.status.value,
        total_kobo=order.total_kobo,
        paid_at=order.paid_at,
        settled_at=order.settled_at,
        settle_blockers=await blockers(session, order),
        events=[
            {"event": ev.event, "from": ev.from_status, "to": ev.to_status, "actor": ev.actor_type, "at": ev.created_at}
            for ev in events
        ],
        payments=[
            {
                "reference": p.reference,
                "status": p.status,
                "amount_kobo": p.amount_kobo,
                "paid_kobo": p.paid_kobo,
                "fee_kobo": p.fee_kobo,
                "channel": p.channel,
            }
            for p in payments
        ],
        tranches=[
            {
                "id": str(t.id),
                "seq": t.seq,
                "kind": t.kind,
                "milestone": t.milestone,
                "amount_kobo": t.amount_kobo,
                "status": t.status,
            }
            for t in tranches
        ],
        purchases=[
            {
                "id": str(pu.id),
                "item": it.name,
                "unit": it.unit,
                "limit_kobo": it.cap_kobo or it.est_kobo,
                "price_kobo": pu.price_kobo,
                "quantity_milli": pu.quantity_milli,
                "place_kind": pu.place_kind,
                "recorded_at": pu.recorded_at,
            }
            for pu, it in purchases
        ],
        journals=[
            JournalOut(
                key=j.idempotency_key, kind=j.kind, memo=j.memo, posted_at=j.posted_at, entries=by_journal.get(j.id, [])
            )
            for j in journals
        ],
    )


# ---- alerts ----


class AlertOut(BaseModel):
    id: uuid.UUID
    kind: str
    severity: str
    ref: str | None
    message: str
    status: str
    created_at: datetime


@router.get("/alerts", response_model=list[AlertOut])
async def alerts(_: AnyAdminDep, session: SessionDep, status: str = "open") -> list[AlertOut]:
    rows = (
        await session.execute(select(Alert).where(Alert.status == status).order_by(Alert.created_at.desc()).limit(200))
    ).scalars()
    return [
        AlertOut(
            id=a.id,
            kind=a.kind,
            severity=a.severity,
            ref=a.ref,
            message=a.message,
            status=a.status,
            created_at=a.created_at,
        )
        for a in rows
    ]


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
async def ack_alert(alert_id: uuid.UUID, admin: ViewDep, session: SessionDep, meta: MetaDep) -> AlertOut:
    alert = await session.get(Alert, alert_id, with_for_update=True)
    if alert is None:
        raise ProblemError(404, "Alert not found")
    alert.status, alert.acked_by, alert.acked_at = "acked", str(admin.id), datetime.now(UTC)
    _audit(session, admin, meta, "alert.acked", "alert", alert.id, before={"status": "open"}, after={"status": "acked"})
    await session.commit()
    return AlertOut(id=alert.id, kind=alert.kind, severity=alert.severity, ref=alert.ref, message=alert.message,
                    status=alert.status, created_at=alert.created_at)  # fmt: skip
