"""Admin · Agents & KYC (Phase 4A; wireframe `agents`).

Owner and ops act and see documents (selfie, NIN document, NIN reveal). Finance, support and
marketing see the list and details without documents or the NIN. Every action is audited.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.agents import review
from app.agents.models import Agent, AgentEvent, AgentKyc
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.catalog.config_store import load_settings
from app.core.config import get_settings
from app.core.errors import ProblemError
from app.core.security import decrypt_field
from app.dispatch.models import RiderPresence
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.notify import service as notices
from app.orders.models import Order, OrderStatus
from app.payments.provider import get_gateway

router = APIRouter(prefix="/v1/admin/agents", tags=["admin-agents"])

ViewDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]
ActDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops))]
DOCUMENT_ROLES = (AdminRole.owner, AdminRole.ops)
ACTIVE_ORDER = (
    OrderStatus.agent_assigned,
    OrderStatus.shopping,
    OrderStatus.extra_approval,
    OrderStatus.out_for_delivery,
    OrderStatus.arrived,
)


class AgentRow(BaseModel):
    id: uuid.UUID
    name: str
    phone_last4: str | None
    status: str
    tier: str
    transport_mode: str
    channel: str
    online: bool
    last_seen_at: datetime | None
    orders_30d: int
    tranche_cap_kobo: int | None
    submitted_at: datetime | None
    bank_name_matches: bool | None
    guarantor_confirmed: bool
    on_order: str | None  # order code


class AgentList(BaseModel):
    items: list[AgentRow]
    counts: dict[str, int]
    next_cursor: str | None


class Check(BaseModel):
    label: str
    state: Literal["pass", "mismatch", "pending", "missing"]
    detail: str | None = None


class AgentDetail(AgentRow):
    first_name: str | None
    last_name: str | None
    nin_last4: str | None
    nin_name: str | None
    bank_name: str | None
    account_last4: str | None
    account_name: str | None
    name_match_bp: int | None
    bank_fix_reason: str | None
    guarantor_name: str | None
    guarantor_phone_last4: str | None
    guarantor_relationship: str | None
    consent_version: str | None
    consent_at: datetime | None
    reject_reason: str | None
    suspend_reason: str | None
    admin_note: str | None
    checks: list[Check]
    blockers: list[str]
    blocker_messages: list[str]
    face_confirmed: bool
    has_selfie: bool
    has_document: bool
    can_see_documents: bool
    events: list[dict[str, Any]]


async def _rows(session: SessionDep, agents: list[Agent]) -> list[AgentRow]:
    views = await load_settings(session)
    caps = views.get("escrow.tranche_cap_kobo")
    minimum = views.get_int("kyc.name_match_min_bp")
    ids = [a.id for a in agents]
    since = func.now() - func.make_interval(0, 0, 0, 30)
    done = dict(
        (
            await session.execute(
                select(Order.agent_id, func.count())
                .where(Order.agent_id.in_(ids), Order.completed_at.is_not(None), Order.completed_at >= since)
                .group_by(Order.agent_id)
            )
        ).all()
    )
    seen = dict(
        (
            await session.execute(
                select(RiderPresence.agent_id, RiderPresence.at).where(RiderPresence.agent_id.in_(ids))
            )
        ).all()
    )
    current = dict(
        (
            await session.execute(
                select(Order.agent_id, Order.code).where(Order.agent_id.in_(ids), Order.status.in_(ACTIVE_ORDER))
            )
        ).all()
    )
    kycs = {
        k.agent_id: k for k in (await session.execute(select(AgentKyc).where(AgentKyc.agent_id.in_(ids)))).scalars()
    }
    out = []
    for a in agents:
        k = kycs.get(a.id)
        out.append(
            AgentRow(
                id=a.id,
                name=f"{a.first_name} {a.last_name}" if a.first_name and a.last_name else a.display_name,
                phone_last4=a.phone_e164[-4:] if a.phone_e164 else None,
                status=a.status,
                tier=a.tier,
                transport_mode=a.transport_mode,
                channel=a.channel,
                online=a.online,
                last_seen_at=seen.get(a.id),
                orders_30d=int(done.get(a.id, 0)),
                tranche_cap_kobo=int(caps[a.tier]) if a.status == "active" and a.tier in caps else None,
                submitted_at=k.submitted_at if k else None,
                bank_name_matches=None if not k or k.name_match_bp is None else k.name_match_bp >= minimum,
                guarantor_confirmed=bool(k and k.guarantor_confirmed_at),
                on_order=current.get(a.id),
            )
        )
    return out


@router.get("", response_model=AgentList)
async def list_agents(
    admin: ViewDep,
    session: SessionDep,
    view: Literal["all", "kyc", "suspended", "online"] = Query(default="all", alias="status"),
    q: str | None = Query(default=None, max_length=60),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> AgentList:
    stmt = select(Agent).where(Agent.is_sample.is_(False))
    if view == "kyc":
        stmt = stmt.where(Agent.status == "in_review")
    elif view == "suspended":
        stmt = stmt.where(Agent.status == "suspended")
    elif view == "online":
        stmt = stmt.where(Agent.status == "active", Agent.online.is_(True))
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Agent.display_name).like(like),
                func.lower(func.coalesce(Agent.first_name, "") + " " + func.coalesce(Agent.last_name, "")).like(like),
                Agent.phone_e164.like(f"%{q.strip()}"),
            )
        )
    if cursor:
        stmt = stmt.where(Agent.id < uuid.UUID(cursor))
    agents = list((await session.execute(stmt.order_by(Agent.id.desc()).limit(limit + 1))).scalars())
    more = len(agents) > limit
    agents = agents[:limit]
    counts_rows = (
        await session.execute(
            select(Agent.status, func.count()).where(Agent.is_sample.is_(False)).group_by(Agent.status)
        )
    ).all()
    counts = {str(s): int(n) for s, n in counts_rows}
    counts["all"] = sum(counts.values())
    counts["kyc"] = counts.get("in_review", 0)
    online = (
        await session.execute(
            select(func.count()).where(
                and_(Agent.status == "active", Agent.online.is_(True), Agent.is_sample.is_(False))
            )
        )
    ).scalar_one()
    counts["online"] = int(online)
    return AgentList(
        items=await _rows(session, agents), counts=counts, next_cursor=str(agents[-1].id) if more else None
    )


async def _agent(session: SessionDep, agent_id: uuid.UUID, *, lock: bool = False) -> Agent:
    agent = await session.get(Agent, agent_id, with_for_update=lock)
    if agent is None or agent.is_sample:
        raise ProblemError(404, "Not found", "No such agent.")
    return agent


async def _detail(session: SessionDep, agent: Agent, admin: AdminUser) -> AgentDetail:
    row = (await _rows(session, [agent]))[0]
    k = await session.get(AgentKyc, agent.id)
    views = await load_settings(session)
    minimum = views.get_int("kyc.name_match_min_bp")
    checks: list[Check] = []
    blockers: list[str] = []
    if k is not None:
        checks.append(
            Check(
                label="NIN and selfie (compare with the NIN document)",
                state="pass" if k.face_confirmed_at else ("pending" if k.nin_hmac and k.selfie_media_id else "missing"),
                detail="Manual check: the face on the selfie matches the NIN document photo",
            )
        )
        if k.name_match_bp is None:
            checks.append(Check(label="Bank account in the NIN name", state="missing"))
        else:
            checks.append(
                Check(
                    label="Bank account in the NIN name",
                    state="pass" if k.name_match_bp >= minimum else "mismatch",
                    detail=f'Bank: "{k.resolved_name}" vs NIN: "{k.nin_name}"',
                )
            )
        checks.append(
            Check(
                label="Guarantor confirmed by phone",
                state="pass" if k.guarantor_confirmed_at else ("pending" if k.guarantor_phone_enc else "missing"),
            )
        )
        checks.append(Check(label="Consent to data processing (NDPA)", state="pass" if k.consent_at else "missing"))
        blockers = await review.approval_blockers(session, agent, k)
    events = [
        {"kind": e.kind, "actor_type": e.actor_type, "data": e.data, "at": e.created_at.isoformat()}
        for e in (
            await session.execute(
                select(AgentEvent)
                .where(AgentEvent.agent_id == agent.id)
                .order_by(AgentEvent.created_at.desc())
                .limit(30)
            )
        ).scalars()
    ]
    return AgentDetail(
        **row.model_dump(),
        first_name=agent.first_name,
        last_name=agent.last_name,
        nin_last4=k.nin_last4 if k else None,
        nin_name=k.nin_name if k else None,
        bank_name=k.bank_name if k else None,
        account_last4=k.account_last4 if k else None,
        account_name=k.resolved_name if k else None,
        name_match_bp=k.name_match_bp if k else None,
        bank_fix_reason=k.bank_fix_requested if k else None,
        guarantor_name=k.guarantor_name if k else None,
        guarantor_phone_last4=k.guarantor_phone_last4 if k else None,
        guarantor_relationship=k.guarantor_relationship if k else None,
        consent_version=k.consent_version if k else None,
        consent_at=k.consent_at if k else None,
        reject_reason=agent.reject_reason,
        suspend_reason=agent.suspend_reason,
        admin_note=k.admin_note if k else None,
        checks=checks,
        blockers=blockers,
        blocker_messages=[review.blocker_text(b) for b in blockers],
        face_confirmed=bool(k and k.face_confirmed_at),
        has_selfie=bool(k and k.selfie_media_id),
        has_document=bool(k and k.id_doc_media_id),
        can_see_documents=admin.role in DOCUMENT_ROLES,
        events=events,
    )


@router.get("/{agent_id}", response_model=AgentDetail)
async def agent_detail(agent_id: uuid.UUID, admin: ViewDep, session: SessionDep) -> AgentDetail:
    return await _detail(session, await _agent(session, agent_id), admin)


class MediaUrl(BaseModel):
    url: str
    expires_in: int


@router.get("/{agent_id}/media/{what}", response_model=MediaUrl)
async def agent_media(
    agent_id: uuid.UUID, what: Literal["selfie", "document"], admin: ActDep, session: SessionDep, meta: MetaDep
) -> MediaUrl:
    agent = await _agent(session, agent_id)
    k = await session.get(AgentKyc, agent.id)
    media_id = (k.selfie_media_id if what == "selfie" else k.id_doc_media_id) if k else None
    record = await session.get(MediaRecord, media_id) if media_id else None
    if record is None:
        raise ProblemError(404, "Not found", "No such photo.")
    audit.record(
        session, f"agent.viewed_{what}", actor_admin_id=admin.id, entity_type="agent", entity_id=agent.id,
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return MediaUrl(url=signed_url(record), expires_in=get_settings().media_signed_url_ttl_seconds)


class NinOut(BaseModel):
    nin: str


@router.post("/{agent_id}/reveal-nin", response_model=NinOut)
async def reveal_nin(agent_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> NinOut:
    agent = await _agent(session, agent_id)
    k = await session.get(AgentKyc, agent.id)
    if k is None or k.nin_enc is None:
        raise ProblemError(404, "Not found", "No NIN on file.")
    audit.record(
        session, "agent.nin_revealed", actor_admin_id=admin.id, entity_type="agent", entity_id=agent.id,
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return NinOut(nin=decrypt_field(k.nin_enc))


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class TierIn(BaseModel):
    tier: Literal["T0", "T1", "T2"]
    note: str = Field(default="", max_length=200)


class NoteIn(BaseModel):
    note: str = Field(max_length=2000)


def _snapshot(agent: Agent) -> dict[str, Any]:
    return {"status": agent.status, "tier": agent.tier}


def _review_problem(exc: review.ReviewError) -> ProblemError:
    return ProblemError(exc.status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


@router.post("/{agent_id}/{action}", response_model=AgentDetail)
async def agent_action(
    agent_id: uuid.UUID,
    action: Literal[
        "approve",
        "reject",
        "request-bank-fix",
        "guarantor-confirmed",
        "face-confirmed",
        "unblock-sign-in",
        "suspend",
        "unsuspend",
        "tier",
        "note",
        "transport",
    ],
    admin: ActDep,
    session: SessionDep,
    meta: MetaDep,
    body: dict[str, Any] | None = None,
) -> AgentDetail:
    agent = await _agent(session, agent_id, lock=True)
    before = _snapshot(agent)
    by = str(admin.id)
    data = body or {}
    try:
        if action == "approve":
            await review.approve(session, agent, get_gateway(), by)
        elif action == "reject":
            await review.reject(session, agent, ReasonIn(**data).reason, by)
        elif action == "request-bank-fix":
            await review.request_bank_fix(session, agent, ReasonIn(**data).reason, by)
        elif action == "guarantor-confirmed":
            await review.confirm_guarantor(session, agent, by)
        elif action == "face-confirmed":
            await review.confirm_face(session, agent, by)
        elif action == "unblock-sign-in":
            await review.unblock_sign_in(session, agent, by)
        elif action == "suspend":
            await review.suspend(session, agent, ReasonIn(**data).reason, by)
        elif action == "unsuspend":
            await review.unsuspend(session, agent, by)
        elif action == "transport":
            await review.approve_transport(session, agent, by)
        elif action == "tier":
            tier = TierIn(**data)
            await review.set_tier(session, agent, tier.tier, tier.note, by)
        else:
            k = await session.get(AgentKyc, agent.id)
            if k is None:
                raise review.ReviewError("no_application", "this agent hasn't applied")
            k.admin_note = NoteIn(**data).note
    except review.ReviewError as exc:
        await session.rollback()
        raise _review_problem(exc) from None
    audit.record(
        session,
        f"agent.{action.replace('-', '_')}",
        actor_admin_id=admin.id,
        entity_type="agent",
        entity_id=agent.id,
        before=before,
        after={**_snapshot(agent), **{k: v for k, v in data.items() if k in ("reason", "tier", "note")}},
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    if action in ("approve", "reject"):
        await notices.agent_status(session, agent, approved=action == "approve")
    out = await _detail(session, agent, admin)
    await session.commit()
    return out
