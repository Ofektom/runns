"""The agent's order screens under /v1/agent/orders (Phase 4A; spec §3.9-3.11, §3.16).

Photos (the M1 selfie, item photos, substitute photos, chat photos and voice) are uploaded
first as the raw body (`/media/{what}`), then referred to by id, as in joining. The customer's
phone is never returned: Call is a 302 to `tel:`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

import jwt
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agents import auth, work
from app.agents.models import Agent
from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, StraightLineMaps, great_circle_m
from app.chat import service as chat
from app.core.errors import ProblemError
from app.core.security import decode_token, encode_token
from app.customers.models import Customer
from app.dispatch.models import RiderPresence
from app.dispatch.presence import current_order
from app.escrow import service as escrow
from app.escrow.models import Tranche
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.media.store import MediaKind
from app.media.upload import upload_body
from app.orders.live_router import MessageIn, MessageOut, ThreadOut, _message_out
from app.orders.models import Order, OrderApproval, OrderItem, OrderPurchase, OrderStatus
from app.orders.purchases import auto_tolerance_kobo, item_quoted_kobo, item_states
from app.orders.state_machine import Actor, record_event
from app.orders.tracking import ACTIVE

router = APIRouter(prefix="/v1/agent/orders", tags=["agent-orders"])

MEDIA = {
    "selfie": MediaKind.selfie_live,
    "item": MediaKind.receipt,
    "photo": MediaKind.chat_photo,
    "voice": MediaKind.chat_voice,
}
HISTORY = (OrderStatus.completed, OrderStatus.settled, OrderStatus.refunded, OrderStatus.disputed)


def _problem(exc: work.WorkError) -> ProblemError:
    return ProblemError(exc.status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code, **exc.extra)


class FixIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(ge=0, le=100_000)

    @property
    def point(self) -> GeoPoint:
        return GeoPoint(self.lat, self.lng)


# ---- the order view ----


class AgentItemOut(BaseModel):
    id: uuid.UUID
    name: str
    quantity_milli: int | None
    unit: str | None
    unit_price_kobo: int | None  # the index price per unit (prefills the quantity, 4B 0.20)
    limit_kobo: int
    auto_ok_kobo: int  # "Small differences up to ₦X are approved for you"
    state: str  # waiting | bought | needs_ok | auto_approved | skipped
    paid_kobo: int | None
    paid_quantity_milli: int | None  # what the agent recorded (4B 0.20: shown beside the limit)


class ApprovalOut(BaseModel):
    id: uuid.UUID
    kind: str
    item_id: uuid.UUID | None
    delta_kobo: int
    status: str
    expires_at: datetime | None


class MoneyOut(BaseModel):
    released_kobo: int
    proven_kobo: int
    next_tranche_kobo: int | None
    prove_more_kobo: int  # prove this much more to unlock the next tranche
    bank_last4: str | None


class DeliveryOut(BaseModel):
    landmark: str | None
    address_text: str | None
    lat: float
    lng: float
    distance_m: int | None
    eta_minutes: int | None


class RiderOut(BaseModel):
    first_name: str
    vehicle: str
    rating_tenths: int
    distance_m: int | None
    eta_minutes: int | None
    lat: float | None  # shown to the foot agent only until the hand-off (rule 20)
    lng: float | None


class HandoffOut(BaseModel):
    role: Literal["shopper", "rider"]
    stage: Literal["shopping", "finding_rider", "rider_coming", "handed_off", "no_rider"]
    meeting_label: str | None
    meeting_lat: float | None
    meeting_lng: float | None
    code: str | None  # the foot agent sees it while waiting; never the rider
    code_attempts_left: int | None
    code_locked: bool
    rider: RiderOut | None
    shopper_first_name: str | None
    pickup_issue: str | None


class BuyFromOut(BaseModel):
    label: str
    lat: float
    lng: float


class AgentOrderOut(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    vehicle: str | None
    customer_first_name: str | None
    note: str | None
    note_voice_url: str | None
    items: list[AgentItemOut]
    items_left: int
    approvals: list[ApprovalOut]
    money: MoneyOut
    delivery: DeliveryOut | None
    arrived_at: datetime | None
    can_call: bool
    chat_open: bool
    unread: int
    pin_locked: bool
    pin_attempts_left: int | None
    handoff: HandoffOut | None = None  # split orders only (4B)
    can_hand_off: bool = False  # "Hand off to a rider" after Done shopping's checks pass (4B §3.3)
    start_by: datetime | None = None  # bought, waiting for Start delivery by then (decision 10)
    buy_from: BuyFromOut | None = None  # the customer wants it from this place (4B §3.17)
    dispute_id: uuid.UUID | None = None  # an open problem report on this order (4B §3.9)


async def _handoff(session: SessionDep, order: Order, viewer: Agent, views: Any) -> HandoffOut | None:
    from app.dispatch import riders
    from app.orders import legs as order_legs

    found = await order_legs.for_order(session, order.id)
    if not order_legs.is_split(found):
        return None
    shop, deliver = await riders.legs_of(session, order)
    role: Literal["shopper", "rider"] = (
        "rider" if deliver.agent_id == viewer.id and shop.agent_id != viewer.id else "shopper"
    )
    if shop.status == "done":
        stage = "handed_off"
    elif shop.status != "awaiting_handoff":
        stage = "shopping"
    elif deliver.status == "accepted":
        stage = "rider_coming"
    elif deliver.status == "offered":
        stage = "finding_rider"
    else:  # planned: not offered yet, or nobody accepted (ops are on it)
        from app.ops.models import Alert

        stuck = await session.scalar(
            select(func.count()).where(Alert.kind == "rider_not_found", Alert.ref == str(deliver.id),
                                       Alert.status == "open")
        )  # fmt: skip
        stage = "no_rider" if stuck else "finding_rider"
    meet = await riders._xy(session, deliver.meeting_point)
    rider = None
    if deliver.agent_id is not None:
        person = await session.get_one(Agent, deliver.agent_id)
        at = await riders.position(session, deliver.agent_id) if stage == "rider_coming" else None
        distance = eta = None
        if at is not None and meet is not None:
            distance = round(great_circle_m(at[0], meet))
            kmh = float(views.get("eta.speed_kmh").get(deliver.vehicle_class) or 15)
            eta = max(1, round(distance / 1000 / kmh * 60))
        rider = RiderOut(
            first_name=person.first_name or person.display_name.split(" ")[0], vehicle=deliver.vehicle_class,
            rating_tenths=person.rating_tenths or 0, distance_m=distance, eta_minutes=eta,
            lat=at[0].lat if at and role == "shopper" else None, lng=at[0].lng if at and role == "shopper" else None,
        )  # fmt: skip
    shopper = await session.get(Agent, shop.agent_id) if shop.agent_id else None
    tries = views.get_int("handoff.code_max_tries")
    return HandoffOut(
        role=role, stage=stage, meeting_label=deliver.meeting_label,
        meeting_lat=meet.lat if meet else None, meeting_lng=meet.lng if meet else None,
        code=order_legs.handoff_code(deliver) if role == "shopper" and shop.status == "awaiting_handoff" else None,
        code_attempts_left=max(0, tries - deliver.handoff_attempts) if role == "rider" else None,
        code_locked=deliver.handoff_locked_at is not None,
        rider=rider, shopper_first_name=shopper.first_name if shopper else None,
        pickup_issue=(deliver.pickup_issue or {}).get("kind"),
    )  # fmt: skip


async def _view(session: SessionDep, order: Order, viewer: Agent | None = None) -> AgentOrderOut:
    views = await load_settings(session)
    items = list(
        (
            await session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position))
        ).scalars()
    )
    states = await item_states(session, order.id)
    bought = {
        item_id: (price, qty)
        for item_id, price, qty in (
            await session.execute(
                select(OrderPurchase.order_item_id, OrderPurchase.price_kobo, OrderPurchase.quantity_milli).where(
                    OrderPurchase.order_id == order.id
                )
            )
        ).all()
    }
    paid = {item_id: price for item_id, (price, _) in bought.items()}
    approvals = list(
        (
            await session.execute(
                select(OrderApproval)
                .where(OrderApproval.order_id == order.id, OrderApproval.kind != "skip")
                .order_by(OrderApproval.created_at)
            )
        ).scalars()
    )
    released = await escrow.released_kobo(session, order.id)
    proven = await escrow.proven_kobo(session, order.id)
    planned = (
        await session.execute(
            select(Tranche.amount_kobo)
            .where(Tranche.order_id == order.id, Tranche.status == "planned")
            .order_by(Tranche.seq)
            .limit(1)
        )
    ).scalar_one_or_none()
    need = escrow.proof_needed_kobo(released, views)
    agent = await session.get_one(Agent, order.agent_id)
    recipient = await escrow.recipient_for(session, agent)
    customer = await session.get(Customer, order.customer_id) if order.customer_id else None
    spot = work.pin_point(order)
    delivery = None
    if spot is not None:
        fields = order.details.get("delivery") or {}
        here = (
            await session.execute(
                select(func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point)).where(
                    RiderPresence.agent_id == (viewer.id if viewer else order.agent_id)
                )
            )
        ).first()
        distance = eta = None
        if here is not None:
            maps = StraightLineMaps(views.get_int("geo.road_factor_bp"))
            distance = maps.distance_m(GeoPoint(float(here[0]), float(here[1])), spot)
            speeds = views.get("eta.speed_kmh")
            kmh = float(speeds.get(order.vehicle_class or "walker") or 12)
            eta = max(1, round(distance / 1000 / kmh * 60))
        delivery = DeliveryOut(
            landmark=fields.get("landmark"), address_text=fields.get("address_text"), lat=spot.lat, lng=spot.lng,
            distance_m=distance, eta_minutes=eta,
        )  # fmt: skip
    voice = None
    if order.agent_note_media_id is not None:
        record = await session.get(MediaRecord, order.agent_note_media_id)
        voice = signed_url(record) if record else None
    name = (customer.name or "").split(" ")[0] if customer and customer.name else None
    max_tries = views.get_int("delivery.pin_max_attempts")
    handoff = await _handoff(session, order, viewer, views) if viewer is not None else None
    if handoff is not None and handoff.role == "rider":
        # A rider sees the drop only after the pick-up, and never the shopper's money (4B §3.4).
        if handoff.stage != "handed_off":
            delivery = None
        released = proven = planned = need = 0
        recipient = None
    can_hand_off = (
        handoff is None
        and viewer is not None
        and viewer.id == order.agent_id
        and order.status == OrderStatus.shopping
        and views.get_bool("features.order_split_legs")
    )
    start_by = None
    if handoff is None and order.status == OrderStatus.shopping:
        from app.orders import legs as order_legs

        legs = await order_legs.for_order(session, order.id)
        start_by = legs[0].start_by if len(legs) == 1 and legs[0].status == "ready" else None
    from app.orders.checkin import named_place

    named = named_place(order)
    from app.disputes.service import open_for

    reported = await open_for(session, order.id)
    return AgentOrderOut(
        dispute_id=reported.id if reported else None,
        buy_from=BuyFromOut(label=named[1], lat=named[0].lat, lng=named[0].lng) if named else None,
        handoff=handoff,
        can_hand_off=can_hand_off,
        start_by=start_by,
        id=order.id,
        code=order.code,
        status=order.status.value,
        vehicle=order.vehicle_class,
        customer_first_name=name or None,
        note=order.agent_note,
        note_voice_url=voice,
        items=[
            AgentItemOut(
                id=i.id,
                name=i.name,
                quantity_milli=i.quantity_milli,
                unit=i.unit,
                unit_price_kobo=i.unit_price_kobo,
                limit_kobo=item_quoted_kobo(i),
                auto_ok_kobo=auto_tolerance_kobo(item_quoted_kobo(i), views),
                state=states.get(i.id, "waiting"),
                paid_kobo=paid.get(i.id),
                paid_quantity_milli=bought[i.id][1] if i.id in bought else None,
            )
            for i in items
        ],
        items_left=sum(1 for s in states.values() if s not in ("bought", "skipped")),
        approvals=[
            ApprovalOut(
                id=a.id,
                kind=a.kind,
                item_id=a.order_item_id,
                delta_kobo=a.delta_kobo,
                status=a.status,
                expires_at=a.expires_at,
            )
            for a in approvals
        ],
        money=MoneyOut(
            released_kobo=released,
            proven_kobo=proven,
            next_tranche_kobo=planned,
            prove_more_kobo=max(0, need - proven) if planned else 0,
            bank_last4=recipient.account_last4 if recipient else None,
        ),
        delivery=delivery,
        arrived_at=order.arrived_at,
        can_call=order.status in ACTIVE and customer is not None,
        chat_open=chat.is_open(order),
        unread=await chat.unread(session, order.id, "agent"),
        pin_locked=order.pin_locked_at is not None,
        pin_attempts_left=max(0, max_tries - order.pin_attempts) if order.status == OrderStatus.arrived else None,
    )


async def _mine(session: SessionDep, agent: Agent, order_id: uuid.UUID) -> Order:
    try:
        return await work.own_order(session, agent, order_id, role="any")
    except work.WorkError as exc:
        raise _problem(exc) from None


@router.get("/current", response_model=AgentOrderOut, responses={204: {"description": "No order"}})
async def current(agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut | Response:
    order = await current_order(session, agent.id)
    if order is None:
        return Response(status_code=204)
    return await _view(session, order, agent)


class HistoryRow(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    completed_at: datetime | None
    earned_kobo: int | None


class HistoryOut(BaseModel):
    items: list[HistoryRow]
    next_cursor: str | None


@router.get("", response_model=HistoryOut)
async def history(
    agent: auth.ActiveAgent,
    session: SessionDep,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> HistoryOut:
    stmt = select(Order).where(Order.agent_id == agent.id, Order.status.in_(HISTORY))
    if cursor:
        stmt = stmt.where(Order.id < uuid.UUID(cursor))
    rows = list((await session.execute(stmt.order_by(Order.id.desc()).limit(limit + 1))).scalars())
    out = []
    for o in rows[:limit]:
        earned = None
        if o.status in (OrderStatus.completed, OrderStatus.settled):
            shopping, delivery, _, commission = await escrow.quoted_fees(session, o)
            earned = shopping + delivery - commission
        out.append(HistoryRow(id=o.id, code=o.code, status=o.status.value, completed_at=o.completed_at,
                              earned_kobo=earned))  # fmt: skip
    return HistoryOut(items=out, next_cursor=str(rows[limit - 1].id) if len(rows) > limit else None)


@router.get("/{order_id}", response_model=AgentOrderOut)
async def detail(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    return await _view(session, await _mine(session, agent, order_id), agent)


class MediaOut(BaseModel):
    media_id: uuid.UUID


@router.post("/{order_id}/media/{what}", response_model=MediaOut, status_code=201)
async def upload(
    order_id: uuid.UUID,
    what: Literal["selfie", "item"],
    request: Request,
    agent: auth.ActiveAgent,
    session: SessionDep,
) -> MediaOut:
    """A camera capture for this order (the start selfie, or an item and its price), as the raw body."""
    await _mine(session, agent, order_id)
    record = await upload_body(request, session, MEDIA[what])
    await session.commit()
    return MediaOut(media_id=record.id)


# ---- shopping ----


class CheckInIn(BaseModel):
    selfie_media_id: uuid.UUID
    fix: FixIn


class CheckInOut(BaseModel):
    first_tranche_kobo: int
    bank_last4: str | None
    order: AgentOrderOut


@router.post("/{order_id}/check-in", response_model=CheckInOut)
async def check_in(order_id: uuid.UUID, body: CheckInIn, agent: auth.ActiveAgent, session: SessionDep) -> CheckInOut:
    try:
        started = await work.start_shopping(
            session, agent, order_id, selfie_id=body.selfie_media_id, fix=body.fix.point,
            accuracy_m=round(body.fix.accuracy_m),
        )  # fmt: skip
    except work.WorkError as exc:
        await session.rollback()
        raise _problem(exc) from None
    out = CheckInOut(
        first_tranche_kobo=started.first_tranche_kobo,
        bank_last4=started.bank_last4,
        order=await _view(session, await _mine(session, agent, order_id), agent),
    )
    await session.commit()
    return out


class PurchaseIn(BaseModel):
    item_id: uuid.UUID
    price_kobo: int = Field(gt=0)
    quantity_milli: int | None = Field(default=None, gt=0)
    photo_media_id: uuid.UUID | None = None
    approval_id: uuid.UUID | None = None
    fix: FixIn
    confirmed: bool = False  # the agent checked a price or quantity the app questioned


class PurchaseOut(BaseModel):
    released_next: bool
    order: AgentOrderOut


@router.post("/{order_id}/purchases", response_model=PurchaseOut, status_code=201)
async def record_purchase(
    order_id: uuid.UUID, body: PurchaseIn, agent: auth.ActiveAgent, session: SessionDep
) -> PurchaseOut:
    try:
        released = await work.record_purchase(
            session, agent, order_id, item_id=body.item_id, price_kobo=body.price_kobo,
            quantity_milli=body.quantity_milli, photo_id=body.photo_media_id, fix=body.fix.point,
            accuracy_m=round(body.fix.accuracy_m), approval_id=body.approval_id, confirmed=body.confirmed,
        )  # fmt: skip
    except work.WorkError as exc:
        await session.commit()  # keeps any fraud flag raised while checking
        raise _problem(exc) from None
    out = PurchaseOut(released_next=released, order=await _view(session, await _mine(session, agent, order_id), agent))
    await session.commit()
    return out


class AskIn(BaseModel):
    kind: Literal["price_over", "quantity_change", "substitute"]
    item_id: uuid.UUID | None = None
    delta_kobo: int = 0
    note: str | None = Field(default=None, max_length=300)
    photo_media_id: uuid.UUID | None = None
    fix: FixIn | None = None


@router.post("/{order_id}/approvals", response_model=ApprovalOut, status_code=201)
async def ask(order_id: uuid.UUID, body: AskIn, agent: auth.ActiveAgent, session: SessionDep) -> ApprovalOut:
    try:
        approval = await work.ask(
            session, agent, order_id, body.kind, item_id=body.item_id, delta_kobo=body.delta_kobo, note=body.note,
            photo_id=body.photo_media_id, fix=body.fix.point if body.fix else None,
        )  # fmt: skip
    except work.WorkError as exc:
        raise _problem(exc) from None
    out = ApprovalOut(
        id=approval.id, kind=approval.kind, item_id=approval.order_item_id, delta_kobo=approval.delta_kobo,
        status=approval.status, expires_at=approval.expires_at,
    )  # fmt: skip
    await session.commit()
    return out


class SkipIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


@router.post("/{order_id}/items/{item_id}/skip", response_model=AgentOrderOut)
async def skip_item(
    order_id: uuid.UUID, item_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep, body: SkipIn | None = None
) -> AgentOrderOut:
    try:
        await work.skip(session, agent, order_id, item_id, body.reason if body else None)
    except work.WorkError as exc:
        raise _problem(exc) from None
    out = await _view(session, await _mine(session, agent, order_id), agent)
    await session.commit()
    return out


# ---- riders and hand-offs (4B §3.3–§3.7) ----


def _rider_problem(exc: Exception) -> ProblemError:
    from app.dispatch.riders import RiderError

    assert isinstance(exc, RiderError)
    return ProblemError(exc.status, "Can't do that", str(exc), code=exc.code, **exc.extra)


class MeetingIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    label: str | None = Field(default=None, max_length=160)


class PickupIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)
    fix: FixIn | None = None


class PickupIssueIn(BaseModel):
    kind: Literal["damaged", "missing"]
    note: str | None = Field(default=None, max_length=300)
    photo_media_id: uuid.UUID | None = None


@router.post("/{order_id}/hand-off", response_model=AgentOrderOut)
async def hand_off(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    """Hand delivery to a rider after Done shopping (load too heavy)."""
    from app.dispatch import riders

    try:
        order = await riders.hand_off_by_choice(session, agent, order_id)
    except riders.RiderError as exc:
        raise _rider_problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


@router.put("/{order_id}/meeting-point", response_model=AgentOrderOut)
async def meeting_point(
    order_id: uuid.UUID, body: MeetingIn, agent: auth.ActiveAgent, session: SessionDep
) -> AgentOrderOut:
    from app.dispatch import riders

    try:
        await riders.set_meeting_point(session, agent, order_id, lat=body.lat, lng=body.lng, label=body.label)
    except riders.RiderError as exc:
        raise _rider_problem(exc) from None
    out = await _view(session, await _mine(session, agent, order_id), agent)
    await session.commit()
    return out


@router.post("/{order_id}/choose-another-rider", response_model=AgentOrderOut)
async def choose_another_rider(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    from app.dispatch import riders

    try:
        await riders.choose_another(session, agent, order_id)
    except riders.RiderError as exc:
        raise _rider_problem(exc) from None
    out = await _view(session, await _mine(session, agent, order_id), agent)
    await session.commit()
    return out


@router.post("/{order_id}/pickup", response_model=AgentOrderOut)
async def pickup(order_id: uuid.UUID, body: PickupIn, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    """The rider types the foot agent's hand-off code. Rate limited per rider."""
    from app.customers import rate_limit
    from app.dispatch import riders

    if not (await rate_limit.hit(session, f"handoff:{agent.id}", limit=10, window_seconds=600)).allowed:
        raise ProblemError(429, "Too many tries", "Wait a few minutes and try again.", code="rate_limited")
    fix = GeoPoint(body.fix.lat, body.fix.lng) if body.fix else None
    try:
        order = await riders.pickup(session, agent, order_id, body.code, fix=fix)
    except riders.RiderError as exc:
        await session.commit()  # keep the wrong-try count
        raise _rider_problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


@router.post("/{order_id}/pickup-issue", status_code=204)
async def pickup_issue(
    order_id: uuid.UUID, body: PickupIssueIn, agent: auth.ActiveAgent, session: SessionDep
) -> Response:
    from app.dispatch import riders

    try:
        await riders.pickup_issue(session, agent, order_id, body.kind, body.note, body.photo_media_id)
    except riders.RiderError as exc:
        raise _rider_problem(exc) from None
    await session.commit()
    return Response(status_code=204)


@router.post("/{order_id}/done-shopping", response_model=AgentOrderOut)
async def done_shopping(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    try:
        order = await work.done_shopping(session, agent, order_id)
    except work.WorkError as exc:
        raise _problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


@router.post("/{order_id}/start-delivery", response_model=AgentOrderOut)
async def start_delivery(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    """Set off with the bought items (decision 10): tracking starts now."""
    try:
        order = await work.start_delivery(session, agent, order_id)
    except work.WorkError as exc:
        raise _problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


# ---- delivery ----


@router.post("/{order_id}/arrive", response_model=AgentOrderOut)
async def arrive(order_id: uuid.UUID, body: FixIn, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    try:
        order = await work.arrive(session, agent, order_id, fix=body.point, accuracy_m=round(body.accuracy_m))
    except work.WorkError as exc:
        raise _problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


class PinIn(BaseModel):
    pin: str = Field(min_length=4, max_length=8)


@router.post("/{order_id}/complete", response_model=AgentOrderOut)
async def complete(order_id: uuid.UUID, body: PinIn, agent: auth.ActiveAgent, session: SessionDep) -> AgentOrderOut:
    try:
        order = await work.complete(session, agent, order_id, body.pin)
    except work.WorkError as exc:
        await session.commit()  # a wrong try counts
        raise _problem(exc) from None
    out = await _view(session, order, agent)
    await session.commit()
    return out


class CantDeliverIn(BaseModel):
    reason: Literal["not_answering", "cant_find", "unsafe", "not_at_address", "refused"]


@router.post("/{order_id}/cant-deliver", status_code=204)
async def cant_deliver(order_id: uuid.UUID, body: CantDeliverIn, agent: auth.ActiveAgent, session: SessionDep) -> None:
    try:
        await work.cant_deliver(session, agent, order_id, body.reason)
    except work.WorkError as exc:
        raise _problem(exc) from None
    await session.commit()


async def _dial(session: SessionDep, order: Order, agent: Agent) -> RedirectResponse:
    customer = await session.get(Customer, order.customer_id) if order.customer_id else None
    if order.status not in ACTIVE or customer is None:
        raise ProblemError(409, "Call closed", "You can call only during the order.", code="call_closed")
    await record_event(session, order, "call_started", Actor("agent", str(agent.id)), data={"to": "customer"})
    await session.commit()
    return RedirectResponse(f"tel:{customer.phone_e164}", status_code=302)


@router.get("/{order_id}/call", response_class=RedirectResponse, status_code=302)
async def call_customer(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> RedirectResponse:
    """302 to `tel:` while the order is active. Logged; the number is never rendered."""
    return await _dial(session, await _mine(session, agent, order_id), agent)


class CallLinkOut(BaseModel):
    url: str  # open it within a minute; it 302s to the dialer


@router.post("/{order_id}/call-link", response_model=CallLinkOut)
async def call_link(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> CallLinkOut:
    """A one-minute link for the app's Call button (a page link can't carry the bearer token)."""
    order = await _mine(session, agent, order_id)
    if order.status not in ACTIVE:
        raise ProblemError(409, "Call closed", "You can call only during the order.", code="call_closed")
    ticket = encode_token("agent_call", str(agent.id), 60, order=str(order.id))
    return CallLinkOut(url=f"/v1/agent/orders/call/{ticket}")


@router.get("/call/{ticket}", response_class=RedirectResponse, status_code=302, include_in_schema=False)
async def call_by_ticket(ticket: str, session: SessionDep) -> RedirectResponse:
    try:
        claims = decode_token(ticket, "agent_call")
        agent_id, order_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["order"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise ProblemError(410, "Link expired", "Tap Call again.", code="call_link_expired") from None
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.status != "active":
        raise ProblemError(410, "Link expired", "Tap Call again.", code="call_link_expired")
    return await _dial(session, await _mine(session, agent, order_id), agent)


# ---- chat ----


def _chat_problem(exc: chat.ChatError) -> ProblemError:
    return ProblemError(409 if exc.code == "chat_closed" else 422, "Message not sent", str(exc), code=exc.code)


@router.get("/{order_id}/messages", response_model=ThreadOut)
async def messages(
    order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep, after: uuid.UUID | None = None
) -> ThreadOut:
    order = await _mine(session, agent, order_id)
    entries = await chat.thread(session, order.id, after=after)
    return ThreadOut(
        messages=[_message_out(e) for e in entries],
        open=chat.is_open(order),
        unread=await chat.unread(session, order.id, "agent"),
    )


@router.post("/{order_id}/messages", response_model=MessageOut, status_code=201)
async def send(order_id: uuid.UUID, body: MessageIn, agent: auth.ActiveAgent, session: SessionDep) -> MessageOut:
    order = await _mine(session, agent, order_id)
    try:
        message = await chat.post(
            session, order, role="agent", sender_id=str(agent.id), body=body.body, client_id=body.client_id
        )
    except chat.ChatError as exc:
        raise _chat_problem(exc) from None
    await session.commit()
    return _message_out(chat.ChatEntry(message, None))


@router.post("/{order_id}/messages/media", response_model=MessageOut, status_code=201)
async def send_media(
    order_id: uuid.UUID,
    request: Request,
    agent: auth.ActiveAgent,
    session: SessionDep,
    kind: Annotated[Literal["photo", "voice"], Query()],
    client_id: Annotated[str, Query(min_length=8, max_length=64)],
) -> MessageOut:
    order = await _mine(session, agent, order_id)
    if not chat.is_open(order):
        raise ProblemError(409, "Message not sent", "this order's chat is closed", code="chat_closed")
    record = await upload_body(request, session, MEDIA[kind])
    if kind == "voice":
        limit = (await load_settings(session)).get_int("voice.chat_max_seconds")
        if (record.duration or 0) > limit + 1:
            raise ProblemError(422, "Voice message too long", f"Keep it under {limit} seconds.", code="too_long")
    message = await chat.post(
        session, order, role="agent", sender_id=str(agent.id), kind=kind, media_id=record.id,
        duration_ms=int((record.duration or 0) * 1000) if kind == "voice" else None, client_id=client_id,
    )  # fmt: skip
    await session.commit()
    return _message_out(chat.ChatEntry(message, record))


@router.post("/{order_id}/messages/read", status_code=204)
async def read(order_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> None:
    order = await _mine(session, agent, order_id)
    await chat.mark_read(session, order.id, "agent")
    await session.commit()
