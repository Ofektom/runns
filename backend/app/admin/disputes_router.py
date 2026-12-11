"""Admin · Disputes (Phase 4B §3.9; board `disputes`). Owner and ops decide; finance and
support view. Every action is audited and writes an order event."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.agents.models import Agent
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.catalog.config_store import load_settings
from app.core.errors import ProblemError
from app.disputes import service as disputes
from app.disputes.models import Dispute
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.orders.models import Order

router = APIRouter(prefix="/v1/admin/disputes", tags=["admin-disputes"])

ViewDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]
ActDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops))]


def _problem(exc: disputes.DisputeError) -> ProblemError:
    return ProblemError(exc.status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


class DisputeRow(BaseModel):
    id: uuid.UUID
    code: str
    order_id: uuid.UUID
    order_code: str
    stage: str
    status: str
    escalated: bool
    claimed_kobo: int
    items: int
    created_at: datetime
    decide_due_at: datetime
    minutes_left: int  # against disputes.sla_minutes, counted inside dispute hours; negative: late


class DisputePage(BaseModel):
    items: list[DisputeRow]
    next_cursor: str | None
    open_count: int


def _row(d: Dispute, order_code: str, now: datetime) -> DisputeRow:
    return DisputeRow(
        id=d.id, code=d.code, order_id=d.order_id, order_code=order_code, stage=d.stage, status=d.status,
        escalated=d.escalated, claimed_kobo=sum(int(i["cost_kobo"]) for i in d.items), items=len(d.items),
        created_at=d.created_at, decide_due_at=d.decide_due_at,
        minutes_left=int((d.decide_due_at - now).total_seconds() // 60),
    )  # fmt: skip


@router.get("", response_model=DisputePage)
async def list_disputes(
    _: ViewDep,
    session: SessionDep,
    status: Literal["open", "decided", "all"] = "open",
    cursor: str | None = None,
    limit: int = 50,
) -> DisputePage:
    limit = max(1, min(limit, 100))
    stmt = select(Dispute, Order.code).join(Order, Order.id == Dispute.order_id)
    if status == "open":
        stmt = stmt.where(Dispute.status == "open").order_by(Dispute.decide_due_at, Dispute.id)
    else:
        if status == "decided":
            stmt = stmt.where(Dispute.status != "open")
        stmt = stmt.order_by(Dispute.id.desc())
    if cursor:
        stmt = stmt.where(Dispute.id < uuid.UUID(cursor)) if status != "open" else stmt.offset(int(cursor))
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    more = len(rows) > limit
    rows = rows[:limit]
    now = datetime.now(UTC)
    next_cursor = None
    if more:
        next_cursor = str(int(cursor or 0) + limit) if status == "open" else str(rows[-1][0].id)
    open_count = len((await session.execute(select(Dispute.id).where(Dispute.status == "open"))).all())
    return DisputePage(items=[_row(d, code, now) for d, code in rows], next_cursor=next_cursor, open_count=open_count)


class RuleCheck(BaseModel):
    reasons_ok: bool  # only spoiled / wrong item / short quantity
    bought_only: bool  # no skipped item
    photo_ok: bool  # a camera photo
    in_window: bool  # at the gate, or within disputes.window_hours of delivery
    max_refund_kobo: int  # the items' cost


class DisputeDetail(BaseModel):
    row: DisputeRow
    customer_note: str | None
    items: list[dict[str, Any]]
    customer_photo_urls: list[str]
    replies: list[dict[str, Any]]
    evidence: dict[str, Any]
    purchase_photo_urls: dict[str, str]  # purchase id -> signed URL
    agents: dict[str, str]  # role -> first name
    rule_check: RuleCheck
    refund_to: str
    fault: str | None
    fault_cause: str | None
    refund_kobo: int | None
    note_to_customer: str | None
    decided_by: str | None
    decided_at: datetime | None
    recoverable_kobo: int  # still in dispute_losses for an at-fault dispute (guarantor recovery)


async def _signed(session: SessionDep, media_id: str | None) -> str | None:
    if not media_id:
        return None
    record = await session.get(MediaRecord, uuid.UUID(media_id))
    return signed_url(record) if record else None


async def _detail(session: SessionDep, dispute: Dispute) -> DisputeDetail:
    order = await session.get_one(Order, dispute.order_id)
    now = datetime.now(UTC)
    photos = {}
    for item in dispute.evidence.get("items", []):
        for p in item.get("purchases", []):
            url = await _signed(session, p.get("photo_media_id"))
            if url:
                photos[p["purchase_id"]] = url
    names = {}
    for role, agent_id in (await disputes.involved(session, order)).items():
        agent = await session.get(Agent, agent_id)
        names[role] = (agent.first_name or "Agent") if agent else "Agent"
    window = (await load_settings(session)).get_int("disputes.window_hours")
    in_window = dispute.stage == "at_gate" or (
        order.completed_at is not None and (dispute.created_at - order.completed_at).total_seconds() <= window * 3600
    )
    customer = [await _signed(session, m) for m in dispute.photo_media_ids]
    return DisputeDetail(
        row=_row(dispute, order.code, now),
        customer_note=dispute.customer_note,
        items=dispute.items,
        customer_photo_urls=[u for u in customer if u],
        replies=dispute.replies,
        evidence=dispute.evidence,
        purchase_photo_urls=photos,
        agents=names,
        rule_check=RuleCheck(
            reasons_ok=all(i["reason"] in ("spoiled", "wrong_item", "short_quantity") for i in dispute.items),
            bought_only=all(i.get("purchase_ids") for i in dispute.items),
            photo_ok=bool(dispute.photo_media_ids),
            in_window=in_window,
            max_refund_kobo=sum(int(i["cost_kobo"]) for i in dispute.items),
        ),
        refund_to=dispute.refund_to,
        fault=dispute.fault,
        fault_cause=dispute.fault_cause,
        refund_kobo=dispute.refund_kobo,
        note_to_customer=dispute.note_to_customer,
        decided_by=dispute.decided_by,
        decided_at=dispute.decided_at,
        recoverable_kobo=await disputes.recoverable_kobo(session, dispute),
    )


async def _get(session: SessionDep, dispute_id: uuid.UUID) -> Dispute:
    dispute = await session.get(Dispute, dispute_id)
    if dispute is None:
        raise ProblemError(404, "Not found", "No such dispute.", code="not_found")
    return dispute


@router.get("/{dispute_id}", response_model=DisputeDetail)
async def get_dispute(dispute_id: uuid.UUID, _: ViewDep, session: SessionDep) -> DisputeDetail:
    return await _detail(session, await _get(session, dispute_id))


class DecideIn(BaseModel):
    outcome: Literal["upheld", "partial", "rejected"]
    # Board buttons: Rider handling -> rider/handling; Agent selection -> shopping_agent/selection;
    # Trader -> none/trader; No fault -> none/produce.
    fault: Literal["shopping_agent", "rider", "none"]
    fault_cause: Literal["handling", "selection", "trader", "produce"]
    refund_kobo: int | None = Field(default=None, gt=0)  # partial only
    note_to_customer: str | None = Field(default=None, max_length=1000)


@router.post("/{dispute_id}/decide", response_model=DisputeDetail)
async def decide(
    dispute_id: uuid.UUID, body: DecideIn, admin: ActDep, session: SessionDep, meta: MetaDep
) -> DisputeDetail:
    try:
        dispute = await disputes.decide(
            session, dispute_id, outcome=body.outcome, fault=body.fault, fault_cause=body.fault_cause,
            note=body.note_to_customer, by=str(admin.id), by_owner=admin.role == AdminRole.owner,
            refund_kobo=body.refund_kobo,
        )  # fmt: skip
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    audit.record(
        session, "dispute.decided", actor_admin_id=admin.id, entity_type="dispute", entity_id=dispute.id,
        after={"outcome": body.outcome, "fault": body.fault, "fault_cause": body.fault_cause,
               "refund_kobo": dispute.refund_kobo},
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    out = await _detail(session, dispute)
    await session.commit()
    return out


@router.post("/{dispute_id}/escalate", response_model=DisputeDetail)
async def escalate(dispute_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> DisputeDetail:
    try:
        dispute = await disputes.escalate(session, dispute_id, str(admin.id))
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    audit.record(
        session, "dispute.escalated", actor_admin_id=admin.id, entity_type="dispute", entity_id=dispute.id,
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    out = await _detail(session, dispute)
    await session.commit()
    return out


class RecoverIn(BaseModel):
    amount_kobo: int = Field(gt=0)
    note: str = Field(min_length=3, max_length=300)


OwnerFinanceDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.finance))]


@router.post("/{dispute_id}/guarantor-recovery", response_model=DisputeDetail)
async def guarantor_recovery(
    dispute_id: uuid.UUID, body: RecoverIn, admin: OwnerFinanceDep, session: SessionDep, meta: MetaDep
) -> DisputeDetail:
    """Money recovered from the at-fault agent's guarantor (into the Paystack balance)."""
    dispute = await _get(session, dispute_id)
    try:
        await disputes.recover_from_guarantor(session, dispute, body.amount_kobo, str(admin.id))
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    audit.record(
        session, "dispute.guarantor_recovered", actor_admin_id=admin.id, entity_type="dispute",
        entity_id=dispute.id, after={"amount_kobo": body.amount_kobo, "note": body.note},
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    out = await _detail(session, dispute)
    await session.commit()
    return out
