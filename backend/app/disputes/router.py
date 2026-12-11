"""Customer and agent dispute endpoints (Phase 4B §3.9, §3.13). Admin lives in
`app.admin.disputes_router`. Customer words never say "escrow" (rule 14)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents import auth
from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.core.errors import ProblemError
from app.disputes import service as disputes
from app.disputes.models import REASONS, Dispute
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.media.store import MediaKind
from app.media.upload import upload_body
from app.orders.models import Order, OrderItem, OrderPurchase
from app.orders.service import OrderService

router = APIRouter(tags=["disputes"])


def _problem(exc: disputes.DisputeError) -> ProblemError:
    return ProblemError(exc.status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


async def _order(session: SessionDep, token: str) -> Order:
    order = await OrderService(session).by_token(token, "order")
    if order is None:
        raise ProblemError(404, "Order not found", "This link isn't valid.", code="not_found")
    return order


# ---- customer ----


class ReportItemOut(BaseModel):
    item_id: uuid.UUID
    name: str
    cost_kobo: int  # "You can get back up to ₦X"


class ReportOptionsOut(BaseModel):
    stage: Literal["at_gate", "after_delivery"] | None  # None: can't report now
    until: datetime | None
    items: list[ReportItemOut]  # only items that were bought; skipped items came back as change
    credit_available: bool
    reviewed_now: bool  # False outside dispute hours: "We'll look at this from 7 am"
    review_from: str


class DisputeItemOut(BaseModel):
    item_id: uuid.UUID
    name: str
    reason: str
    cost_kobo: int


class CustomerDisputeOut(BaseModel):
    id: uuid.UUID
    code: str
    stage: str
    status: str  # open | upheld | partial | rejected
    items: list[DisputeItemOut]
    claimed_kobo: int
    refund_kobo: int | None
    refund_to: str
    note_to_customer: str | None
    created_at: datetime
    decided_at: datetime | None


def _customer_out(d: Dispute) -> CustomerDisputeOut:
    return CustomerDisputeOut(
        id=d.id, code=d.code, stage=d.stage, status=d.status,
        items=[DisputeItemOut(item_id=i["item_id"], name=i["name"], reason=i["reason"], cost_kobo=i["cost_kobo"])
               for i in d.items],
        claimed_kobo=sum(int(i["cost_kobo"]) for i in d.items), refund_kobo=d.refund_kobo, refund_to=d.refund_to,
        note_to_customer=d.note_to_customer, created_at=d.created_at, decided_at=d.decided_at,
    )  # fmt: skip


@router.get("/v1/orders/by-token/{token}/disputes/options", response_model=ReportOptionsOut)
async def report_options(token: str, session: SessionDep) -> ReportOptionsOut:
    order = await _order(session, token)
    settings = await load_settings(session)
    now = datetime.now(UTC)
    can = disputes.reportable(order, settings, now)
    costs = await disputes.item_costs(session, order.id)
    names = {
        i.id: i.name
        for i in (
            await session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position))
        ).scalars()
    }
    hours = settings.get_str("disputes.hours")
    return ReportOptionsOut(
        stage=can.stage,
        until=can.until,
        items=[ReportItemOut(item_id=i, name=names[i], cost_kobo=c) for i, (c, _) in costs.items() if i in names],
        credit_available=settings.get_bool("refunds.credit_enabled"),
        reviewed_now=disputes.inside_hours(now, hours),
        review_from=hours.split("-")[0],
    )


class PhotoOut(BaseModel):
    media_id: uuid.UUID


@router.post("/v1/orders/by-token/{token}/disputes/media", response_model=PhotoOut, status_code=201)
async def report_photo(token: str, request: Request, session: SessionDep) -> PhotoOut:
    """A camera photo of the problem (the page offers no file picker)."""
    order = await _order(session, token)
    if disputes.reportable(order, await load_settings(session), datetime.now(UTC)).stage is None:
        raise ProblemError(
            409, "Can't report now", "This order can't have a problem reported now.", code="not_reportable"
        )
    record = await upload_body(request, session, MediaKind.dispute_photo)
    await session.commit()
    return PhotoOut(media_id=record.id)


class ReportItemIn(BaseModel):
    item_id: uuid.UUID
    reason: Literal["spoiled", "wrong_item", "short_quantity"]


class ReportIn(BaseModel):
    items: list[ReportItemIn] = Field(min_length=1, max_length=50)
    photo_media_ids: list[uuid.UUID] = Field(min_length=1, max_length=5)
    note: str | None = Field(default=None, max_length=1000)


assert set(REASONS) == {"spoiled", "wrong_item", "short_quantity"}


@router.post("/v1/orders/by-token/{token}/disputes", response_model=CustomerDisputeOut, status_code=201)
async def report(token: str, body: ReportIn, session: SessionDep) -> CustomerDisputeOut:
    order = await _order(session, token)
    try:
        dispute = await disputes.report(
            session, order.id, items=[i.model_dump(mode="json") for i in body.items],
            photo_media_ids=body.photo_media_ids, note=body.note,
        )  # fmt: skip
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    out = _customer_out(dispute)
    await session.commit()
    return out


@router.get(
    "/v1/orders/by-token/{token}/disputes/current",
    response_model=CustomerDisputeOut,
    responses={204: {"description": "No problem reported"}},
)
async def current_dispute(token: str, session: SessionDep) -> CustomerDisputeOut | Response:
    order = await _order(session, token)
    dispute = await disputes.latest_for(session, order.id)
    return Response(status_code=204) if dispute is None else _customer_out(dispute)


class RefundToIn(BaseModel):
    refund_to: Literal["source", "credit"]


@router.patch("/v1/orders/by-token/{token}/disputes/{dispute_id}", response_model=CustomerDisputeOut)
async def choose_refund_to(
    token: str, dispute_id: uuid.UUID, body: RefundToIn, session: SessionDep
) -> CustomerDisputeOut:
    order = await _order(session, token)
    dispute = await session.get(Dispute, dispute_id, with_for_update=True)
    if dispute is None or dispute.order_id != order.id:
        raise ProblemError(404, "Not found", "No such problem report.", code="not_found")
    try:
        await disputes.set_refund_to(session, dispute, body.refund_to)
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    out = _customer_out(dispute)
    await session.commit()
    return out


# ---- agent ----


class AgentDisputeItemOut(BaseModel):
    name: str
    reason: str
    cost_kobo: int
    purchase_photo_urls: list[str]  # the agent's own photos from the shop


class AgentDisputeOut(BaseModel):
    id: uuid.UUID
    code: str
    order_id: uuid.UUID
    order_code: str
    stage: str
    status: str
    role: str  # shopper | rider
    items: list[AgentDisputeItemOut]
    customer_photo_urls: list[str]
    customer_note: str | None
    reply_due_at: datetime
    can_reply: bool
    my_reply: str | None
    created_at: datetime


async def _signed(session: SessionDep, media_id: uuid.UUID | str | None) -> str | None:
    if media_id is None:
        return None
    record = await session.get(MediaRecord, uuid.UUID(str(media_id)))
    return signed_url(record) if record else None


async def _agent_out(session: SessionDep, dispute: Dispute, agent_id: uuid.UUID) -> AgentDisputeOut | None:
    order = await session.get_one(Order, dispute.order_id)
    roles = {a: r for r, a in (await disputes.involved(session, order)).items()}
    if agent_id not in roles:
        return None
    photos: dict[uuid.UUID, uuid.UUID | None] = {
        p.id: p.photo_media_id
        for p in (await session.execute(select(OrderPurchase).where(OrderPurchase.order_id == order.id))).scalars()
    }
    items = []
    for i in dispute.items:
        urls = [await _signed(session, photos.get(uuid.UUID(pid))) for pid in i["purchase_ids"]]
        items.append(AgentDisputeItemOut(name=i["name"], reason=i["reason"], cost_kobo=i["cost_kobo"],
                                         purchase_photo_urls=[u for u in urls if u]))  # fmt: skip
    customer = [await _signed(session, m) for m in dispute.photo_media_ids]
    mine = next((r["text"] for r in dispute.replies if r["agent_id"] == str(agent_id)), None)
    return AgentDisputeOut(
        id=dispute.id, code=dispute.code, order_id=order.id, order_code=order.code, stage=dispute.stage,
        status=dispute.status, role=roles[agent_id], items=items, customer_photo_urls=[u for u in customer if u],
        customer_note=dispute.customer_note, reply_due_at=dispute.reply_due_at,
        can_reply=dispute.status == "open" and mine is None and datetime.now(UTC) < dispute.reply_due_at,
        my_reply=mine, created_at=dispute.created_at,
    )  # fmt: skip


@router.get("/v1/agent/disputes", response_model=list[AgentDisputeOut])
async def my_disputes(agent: auth.ActiveAgent, session: SessionDep) -> list[AgentDisputeOut]:
    """Open problem reports on this agent's orders (the home banner)."""
    found = (
        await session.execute(select(Dispute).where(Dispute.status == "open").order_by(Dispute.created_at.desc()))
    ).scalars()
    out = []
    for d in found:
        view = await _agent_out(session, d, agent.id)
        if view is not None:
            out.append(view)
    return out


@router.get("/v1/agent/disputes/{dispute_id}", response_model=AgentDisputeOut)
async def my_dispute(dispute_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentDisputeOut:
    dispute = await session.get(Dispute, dispute_id)
    view = await _agent_out(session, dispute, agent.id) if dispute else None
    if view is None:
        raise ProblemError(404, "Not found", "No such problem report.", code="not_found")
    return view


class ReplyIn(BaseModel):
    text: str = Field(min_length=3, max_length=1000)


@router.post("/v1/agent/disputes/{dispute_id}/reply", response_model=AgentDisputeOut)
async def reply(dispute_id: uuid.UUID, body: ReplyIn, agent: auth.ActiveAgent, session: SessionDep) -> AgentDisputeOut:
    try:
        dispute = await disputes.reply(session, dispute_id, agent, body.text)
    except disputes.DisputeError as exc:
        await session.rollback()
        raise _problem(exc) from None
    view = await _agent_out(session, dispute, agent.id)
    assert view is not None
    await session.commit()
    return view
