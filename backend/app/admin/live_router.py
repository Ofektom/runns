"""Admin · Live orders (Phase 4A; wireframe `live-orders`) and the delivery PIN unlock.

The map shows only active agents' last fixes; positions are never kept beyond the order's
retention (CLAUDE.md rule 20). Unlocking a PIN is audited.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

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
