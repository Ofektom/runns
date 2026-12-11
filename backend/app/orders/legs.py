"""Order legs (Phase 4B, spec §3.2).

Every market order is planned as one `shop_deliver` leg. Until it is split (§3.3), the leg
follows the order: `follow` runs inside every state-machine transition, so the leg's agent,
status and times always match the order. A split order's legs are moved explicitly by the
hand-off code (§3.5); `follow` leaves them alone.

`orders.agent_id` stays the shopping agent (tranches, float and M3 netting read it); who holds
the bags now is `custodian`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.orders import pin
from app.orders.models import Order, OrderLeg, OrderStatus

HANDOFF = "handoff_code"

S = OrderStatus

# The single leg's status for each order status (statuses not listed leave it as it is).
_MIRROR: dict[OrderStatus, str] = {
    S.funded: "planned",
    S.agent_assigned: "accepted",
    S.shopping: "in_progress",
    S.extra_approval: "in_progress",
    S.out_for_delivery: "in_progress",
    S.arrived: "in_progress",
    S.completed: "done",
    S.disputed: "done",
    S.settled: "done",
    S.refunded: "cancelled",
}


async def for_order(session: AsyncSession, order_id: uuid.UUID) -> list[OrderLeg]:
    return list(
        (await session.execute(select(OrderLeg).where(OrderLeg.order_id == order_id).order_by(OrderLeg.seq)))
        .scalars()
        .all()
    )


def is_split(legs: list[OrderLeg]) -> bool:
    return any(leg.kind == "deliver" for leg in legs) and any(leg.kind == "shop" for leg in legs)


async def follow(session: AsyncSession, order: Order, now: datetime | None = None) -> None:
    """Keep the legs in step with the order (called by `transition`). An unsplit order's one leg
    mirrors the order. On a split order the shop leg follows until the hand-off, the deliver leg
    from completion; the hand-off itself is moved by `pickup` (§3.5)."""
    if order.run_type != "market":
        return
    found = await for_order(session, order.id)
    if not found:
        return
    now = now or datetime.now(UTC)
    status = _MIRROR.get(order.status)
    if len(found) == 1 and found[0].kind == "shop_deliver":
        if status is not None:
            _set(found[0], order, status, now)
        return
    shop, deliver = leg_of_kind(found, "shop"), leg_of_kind(found, "deliver")
    if order.status == S.refunded:
        for leg in found:
            if leg.status != "done":
                leg.status = "cancelled"
    elif order.status in (S.completed, S.disputed, S.settled) and deliver is not None:
        _set(deliver, order, "done", now, keep_agent=True)
    elif shop is not None and shop.status not in ("awaiting_handoff", "done") and status in (
        "planned", "accepted", "in_progress"
    ):  # fmt: skip
        _set(shop, order, status, now)


def _set(leg: OrderLeg, order: Order, status: str, now: datetime, *, keep_agent: bool = False) -> None:
    if status == "planned":  # back to offering (unassigned)
        leg.agent_id, leg.accepted_at = None, None
    elif not keep_agent and order.agent_id is not None and leg.agent_id != order.agent_id:
        leg.agent_id, leg.accepted_at = order.agent_id, now
    if status == "done" and leg.completed_at is None:
        leg.completed_at = order.completed_at or now
    leg.status = status


async def custodian(session: AsyncSession, order: Order) -> uuid.UUID | None:
    """The agent holding the bags: the deliver leg's agent once it is in progress, else the
    shopping agent (spec §3.2, "Who holds the bags")."""
    for leg in reversed(await for_order(session, order.id)):
        if leg.kind == "deliver" and leg.status in ("in_progress", "done") and leg.agent_id is not None:
            return leg.agent_id
    return order.agent_id


class LegError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


async def split(
    session: AsyncSession, order: Order, *, shop_vehicle: str, deliver_vehicle: str, settings: Any
) -> tuple[OrderLeg, OrderLeg]:
    """Turn the one shop_deliver leg into a shop leg and a deliver leg (4B §3.3). The shop leg
    keeps its row (and its offers): shopping fee + (100% − share) of the delivery fee; the
    deliver leg gets share × the delivery fee and its hand-off code."""
    legs = await for_order(session, order.id)
    if len(legs) != 1 or legs[0].kind != "shop_deliver":
        raise LegError("not_splittable", "this order is already split")
    shop = legs[0]
    shares = settings.get("fees.delivery_leg_share_bp")
    share = int(shares.get(deliver_vehicle, 10_000)) if isinstance(shares, dict) else 10_000
    rider_fee = shop.delivery_fee_kobo * share // 10_000
    shop.kind, shop.vehicle_class = "shop", shop_vehicle
    shop.delivery_fee_kobo -= rider_fee
    deliver = OrderLeg(
        id=uuid7(), order_id=order.id, seq=2, kind="deliver", vehicle_class=deliver_vehicle, status="planned",
        shopping_fee_kobo=0, delivery_fee_kobo=rider_fee,
    )  # fmt: skip
    deliver.handoff_salt, deliver.handoff_hash = pin.new_code(HANDOFF, deliver.id)
    session.add(deliver)
    await session.flush()
    return shop, deliver


def handoff_code(leg: OrderLeg) -> str | None:
    """The 4-digit hand-off code, shown only to the shopping agent while they wait (§3.5)."""
    return pin.code_for(HANDOFF, leg.id, leg.handoff_salt) if leg.handoff_salt else None


def leg_of_kind(legs: list[OrderLeg], kind: str) -> OrderLeg | None:
    return next((leg for leg in legs if leg.kind == kind), None)


def leg_net(leg: OrderLeg, gross_total: int, commission_total: int) -> int:
    """A leg's earnings: its gross less its share of the commission (commission comes off each
    leg's gross, 4B §3.8)."""
    gross = leg.shopping_fee_kobo + leg.delivery_fee_kobo
    return gross - (commission_total * gross // gross_total if gross_total else 0)
