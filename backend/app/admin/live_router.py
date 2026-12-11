"""Admin · Live orders (Phase 4A; wireframe `live-orders`) and the delivery PIN unlock.

The map shows only active agents' last fixes; positions are never kept beyond the order's
retention (CLAUDE.md rule 20). Unlocking a PIN is audited.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.agents.models import Agent
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.core.errors import ProblemError
from app.dispatch.directory import BUSY
from app.dispatch.models import RiderPresence
from app.orders.models import Order, OrderQuote, OrderStatus
from app.orders.state_machine import Actor, record_event
from app.orders.tracking import status_label

router = APIRouter(prefix="/v1/admin", tags=["admin-live"])

ViewDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]
ActDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops))]
LIVE = (OrderStatus.funded, *BUSY)


class LiveLeg(BaseModel):
    id: uuid.UUID
    kind: str  # shop_deliver | shop | deliver
    status: str
    agent_name: str | None
    last_fix_age_s: int | None  # red after 2 minutes
    holds_bags: bool
    code_locked: bool
    pickup_issue: str | None


class LiveOrder(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    label: str
    agent_id: uuid.UUID | None
    agent_name: str | None
    vehicle: str | None
    last_fix_age_s: int | None
    eta_minutes: int | None
    pin_locked: bool
    created_at: datetime
    legs: list[LiveLeg] = []  # split orders (4B): both legs, for Re-offer and Unlock hand-off code


class LiveAgent(BaseModel):
    id: uuid.UUID
    name: str
    lat: float
    lng: float
    age_s: int
    on_order: str | None


class LiveOut(BaseModel):
    orders: list[LiveOrder]
    agents: list[LiveAgent]


@router.get("/live", response_model=LiveOut)
async def live(admin: ViewDep, session: SessionDep) -> LiveOut:
    now = datetime.now(UTC)
    rows = (
        await session.execute(
            select(Order, Agent, RiderPresence.at, OrderQuote.summary)
            .outerjoin(Agent, Agent.id == Order.agent_id)
            .outerjoin(RiderPresence, RiderPresence.agent_id == Order.agent_id)
            .outerjoin(OrderQuote, OrderQuote.id == Order.current_quote_id)
            .where(Order.status.in_(LIVE), Order.is_sample.is_(False))
            .order_by(Order.created_at)
        )
    ).all()
    orders = [
        LiveOrder(
            id=o.id, code=o.code, status=o.status.value, label=status_label(o.status), agent_id=o.agent_id,
            agent_name=a.display_name if a else None, vehicle=o.vehicle_class,
            last_fix_age_s=int((now - at).total_seconds()) if at else None,
            eta_minutes=(summary or {}).get("eta_minutes"), pin_locked=o.pin_locked_at is not None,
            created_at=o.created_at,
        )
        for o, a, at, summary in rows
    ]  # fmt: skip
    on_order = {o.agent_id: o.code for o, *_ in rows if o.agent_id}
    await _add_legs(session, orders, on_order, now)
    points = (
        await session.execute(
            select(Agent, func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point), RiderPresence.at)
            .join(RiderPresence, RiderPresence.agent_id == Agent.id)
            .where(Agent.status == "active", Agent.is_sample.is_(False))
            .where((Agent.online.is_(True)) | Agent.id.in_(list(on_order)))
        )
    ).all()
    agents = [
        LiveAgent(id=a.id, name=a.display_name, lat=float(lat), lng=float(lng),
                  age_s=int((now - at).total_seconds()), on_order=on_order.get(a.id))
        for a, lat, lng, at in points
    ]  # fmt: skip
    return LiveOut(orders=orders, agents=agents)


async def _add_legs(
    session: SessionDep, orders: list[LiveOrder], on_order: dict[uuid.UUID, str], now: datetime
) -> None:
    from app.orders import legs as order_legs
    from app.orders.models import OrderLeg

    rows = (
        await session.execute(
            select(OrderLeg, Agent, RiderPresence.at)
            .outerjoin(Agent, Agent.id == OrderLeg.agent_id)
            .outerjoin(RiderPresence, RiderPresence.agent_id == OrderLeg.agent_id)
            .where(OrderLeg.order_id.in_([o.id for o in orders]))
            .order_by(OrderLeg.seq)
        )
    ).all()
    by_order: dict[uuid.UUID, list[tuple[Any, Any, Any]]] = {}
    for leg, agent, at in rows:
        by_order.setdefault(leg.order_id, []).append((leg, agent, at))
    for o in orders:
        found = by_order.get(o.id, [])
        if not order_legs.is_split([leg for leg, _, _ in found]):
            ready = next((leg for leg, _, _ in found if leg.status == "ready" and leg.start_by), None)
            if ready is not None:  # bought, waiting for Start delivery (decision 10)
                from app.orders.slots import LAGOS

                o.label = f"Bought · starts by {ready.start_by.astimezone(LAGOS):%H:%M}"
            continue
        handed = any(leg.kind == "shop" and leg.status == "done" for leg, _, _ in found)
        for leg, agent, at in found:
            o.legs.append(LiveLeg(
                id=leg.id, kind=leg.kind, status=leg.status, agent_name=agent.display_name if agent else None,
                last_fix_age_s=int((now - at).total_seconds()) if at else None,
                holds_bags=(leg.kind == "deliver") == handed, code_locked=leg.handoff_locked_at is not None,
                pickup_issue=(leg.pickup_issue or {}).get("kind"),
            ))  # fmt: skip
            if leg.agent_id is not None and leg.status in ("accepted", "in_progress"):
                on_order.setdefault(leg.agent_id, o.code)


class UnlockOut(BaseModel):
    code: str
    pin_locked: bool


@router.post("/orders/{order_id}/unlock-pin", response_model=UnlockOut)
async def unlock_pin(order_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep) -> UnlockOut:
    order = await session.get(Order, order_id, with_for_update=True)
    if order is None:
        raise ProblemError(404, "Not found", "No such order.")
    if order.pin_locked_at is None:
        raise ProblemError(409, "Not locked", "This order's PIN isn't locked.", code="not_locked")
    before = {"pin_attempts": order.pin_attempts}
    order.pin_locked_at = None
    order.pin_attempts = 0
    await record_event(session, order, "pin_unlocked", Actor("admin", str(admin.id)))
    audit.record(
        session, "order.pin_unlocked", actor_admin_id=admin.id, entity_type="order", entity_id=order.id,
        before=before, after={"pin_attempts": 0}, ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return UnlockOut(code=order.code, pin_locked=False)


class PurchaseFixIn(BaseModel):
    price_kobo: int = Field(gt=0)
    quantity_milli: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=3, max_length=300)


class PurchaseFixOut(BaseModel):
    purchase_id: uuid.UUID
    from_kobo: int
    to_kobo: int


@router.post("/orders/{order_id}/purchases/{purchase_id}/correct", response_model=PurchaseFixOut)
async def correct_purchase(
    order_id: uuid.UUID, purchase_id: uuid.UUID, body: PurchaseFixIn, admin: ActDep, session: SessionDep, meta: MetaDep
) -> PurchaseFixOut:
    """Correct a mistyped purchase (Phase 4B, 0.20), audited; the money follows the new price."""
    from app.escrow import service as escrow

    try:
        old, new = await escrow.correct_purchase(
            session, order_id, purchase_id, price_kobo=body.price_kobo, quantity_milli=body.quantity_milli,
            by=str(admin.id),
        )  # fmt: skip
    except escrow.EscrowError as exc:
        await session.rollback()
        status = 404 if exc.code == "unknown_purchase" else 409
        raise ProblemError(status, "Can't correct", str(exc), code=exc.code) from None
    audit.record(
        session, "purchase.corrected", actor_admin_id=admin.id, entity_type="order_purchase", entity_id=purchase_id,
        before={"price_kobo": old}, after={"price_kobo": new, "quantity_milli": body.quantity_milli,
                                            "reason": body.reason},
        ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return PurchaseFixOut(purchase_id=purchase_id, from_kobo=old, to_kobo=new)


# ---- riders and hand-offs (4B §3.4, §3.5) ----


class LegActionOut(BaseModel):
    code: str
    action: str


async def _leg_action(
    action: str, order_id: uuid.UUID, leg_id: uuid.UUID, admin: AdminUser, session: SessionDep, meta: MetaDep
) -> LegActionOut:
    from app.dispatch import riders

    fn = {"reoffer": riders.reoffer, "unlock-handoff": riders.unlock_handoff,
          "assign-to-shopper": riders.assign_to_shopper}[action]  # fmt: skip
    try:
        await fn(session, order_id, leg_id, str(admin.id))
    except riders.RiderError as exc:
        await session.rollback()
        raise ProblemError(exc.status, "Can't do that", str(exc), code=exc.code) from None
    order = await session.get_one(Order, order_id)
    audit.record(
        session, f"order.leg_{action.replace('-', '_')}", actor_admin_id=admin.id, entity_type="order_leg",
        entity_id=leg_id, before=None, after={"order": order.code}, ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return LegActionOut(code=order.code, action=action)


@router.post("/orders/{order_id}/legs/{leg_id}/reoffer", response_model=LegActionOut)
async def reoffer_leg(
    order_id: uuid.UUID, leg_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep
) -> LegActionOut:
    """Retry the rider search for a delivery nobody accepted."""
    return await _leg_action("reoffer", order_id, leg_id, admin, session, meta)


@router.post("/orders/{order_id}/legs/{leg_id}/unlock-handoff", response_model=LegActionOut)
async def unlock_handoff(
    order_id: uuid.UUID, leg_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep
) -> LegActionOut:
    """Unlock a hand-off code after a call with both agents."""
    return await _leg_action("unlock-handoff", order_id, leg_id, admin, session, meta)


@router.post("/orders/{order_id}/legs/{leg_id}/assign-to-shopper", response_model=LegActionOut)
async def assign_to_shopper(
    order_id: uuid.UUID, leg_id: uuid.UUID, admin: ActDep, session: SessionDep, meta: MetaDep
) -> LegActionOut:
    """Let the foot agent deliver: they get the delivery and its fee."""
    return await _leg_action("assign-to-shopper", order_id, leg_id, admin, session, meta)


# ---- 4B Part D: WhatsApp photos whose proof code wasn't clear ----


class PhotoToCheck(BaseModel):
    kind: str  # check_in | purchase
    id: uuid.UUID  # the agent (check_in) or the purchase
    photo_url: str | None
    agent: str | None
    order_code: str | None
    proof_code: str | None
    item: str | None = None
    price_kobo: int | None = None
    at: datetime | None


class PhotosOut(BaseModel):
    items: list[PhotoToCheck]


@router.get("/live/photos", response_model=PhotosOut)
async def photos_to_check(admin: ViewDep, session: SessionDep) -> PhotosOut:
    from app.agents import wa_mode
    from app.media.models import MediaRecord
    from app.media.service import signed_url

    items: list[PhotoToCheck] = []
    for row in await wa_mode.photos_to_check(session):
        media = await session.get(MediaRecord, uuid.UUID(row["media_id"])) if row.get("media_id") else None
        items.append(
            PhotoToCheck(
                kind=row["kind"], id=uuid.UUID(row["id"]), photo_url=signed_url(media) if media else None,
                agent=row.get("agent"), order_code=row.get("order_code"), proof_code=row.get("proof_code"),
                item=row.get("item"), price_kobo=row.get("price_kobo"), at=row.get("at"),
            )
        )  # fmt: skip
    return PhotosOut(items=items)


class PhotoDecision(BaseModel):
    accepted: bool


class PhotoDecisionOut(BaseModel):
    accepted: bool
    released: bool = False  # an accepted item photo released the next money


@router.post("/live/photos/{kind}/{photo_id}", response_model=PhotoDecisionOut)
async def decide_photo(
    kind: str, photo_id: uuid.UUID, body: PhotoDecision, admin: ActDep, session: SessionDep, meta: MetaDep
) -> PhotoDecisionOut:
    """Accept or reject a WhatsApp photo held because its proof code couldn't be read."""
    from app.agents import wa_mode, work

    released = False
    try:
        if kind == "check_in":
            await wa_mode.review_check_in(session, photo_id, accepted=body.accepted)
        elif kind == "purchase":
            released = await work.accept_review(session, photo_id, accepted=body.accepted)
        else:
            raise ProblemError(404, "Not found", "No such photo.")
    except work.WorkError as exc:
        raise ProblemError(exc.status, "Can't do that", str(exc), code=exc.code) from None
    audit.record(
        session, f"photo.{'accepted' if body.accepted else 'rejected'}", actor_admin_id=admin.id,
        entity_type="agent" if kind == "check_in" else "order_purchase", entity_id=photo_id,
        before={"status": "review"}, after={"accepted": body.accepted}, ip=meta.ip, user_agent=meta.user_agent,
    )  # fmt: skip
    await session.commit()
    return PhotoDecisionOut(accepted=body.accepted, released=released)
