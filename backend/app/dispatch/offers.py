"""Offering a paid order to agents, one at a time (Phase 4A; spec §3.8).

- `start` runs at `pay`: Today orders are offered at once, Book-ahead orders
  `dispatch.scheduled_lead_minutes` before their slot (`slots.offer_from`).
- `offer_next` picks the customer's chosen agent if they are still a candidate, else the best
  match not yet offered, opens a `dispatch_offers` row for `agents.pick_timeout_seconds` and
  schedules `expire`. After `dispatch.max_offers`, or with nobody left, the order is refunded
  (`no_agent`; Runns absorbs the fee).
- `accept` locks the order, checks the offer is still open and the order still funded, then
  `escrow.assign`s it and withdraws any other offer. A late or second accept is refused.

Only one offer per order is open at a time (a partial unique index). All of it is safe to
run twice: each step acts only on the state it expects.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, StraightLineMaps
from app.catalog.places import reverse
from app.dispatch.directory import BUSY, DbAgentDirectory
from app.dispatch.models import DispatchOffer, RiderPresence
from app.escrow import service as escrow
from app.jobs.defer import defer_in_tx
from app.notify import service as notices
from app.orders import pin
from app.orders.models import Order, OrderItem, OrderStatus
from app.orders.slots import offer_from
from app.orders.state_machine import SYSTEM, Actor, lock_order

log = structlog.get_logger(__name__)

OFFER_NEXT = "dispatch.offer_next"
EXPIRE = "dispatch.expire_offer"


class OfferError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _naira(kobo: int) -> str:
    return f"{kobo // 100:,}"


async def start(session: AsyncSession, order: Order, now: datetime | None = None) -> datetime | None:
    """Give a newly paid order its delivery PIN and schedule its first offer. Returns when the
    offer will run (None while real agents are off)."""
    pin.ensure(order)
    settings = await load_settings(session)
    if not settings.get_bool("features.order_real_agents"):
        return None
    now = now or datetime.now(UTC)
    at = offer_from(order.slot_key, order.slot_date, settings, settings.get_int("dispatch.scheduled_lead_minutes"))
    when = at if at is not None and at > now else now
    # No queueing lock: offer_next is a no-op unless the order is funded with no open offer.
    await defer_in_tx(session, OFFER_NEXT, scheduled_at=when, order_id=str(order.id))
    return when


async def _offered(session: AsyncSession, order_id: uuid.UUID) -> list[DispatchOffer]:
    return list(
        (
            await session.execute(
                select(DispatchOffer).where(DispatchOffer.order_id == order_id).order_by(DispatchOffer.seq)
            )
        ).scalars()
    )


async def _give_up(session: AsyncSession, order: Order) -> None:
    await escrow.refund_order(session, order.id, "no_agent", SYSTEM)
    if order.customer_id is not None:
        await notices.queue(session, "customer", order.customer_id, "no_agent", {"code": order.code}, order_id=order.id)
    log.info("dispatch_no_agent", order=order.code)


async def offer_next(session: AsyncSession, order_id: uuid.UUID, now: datetime | None = None) -> DispatchOffer | None:
    """Open the next offer, or refund when nobody is left. No-op unless the order is funded
    with no open offer."""
    from app.orders.service import OrderService

    now = now or datetime.now(UTC)
    order = await lock_order(session, order_id)
    if order.status != OrderStatus.funded or order.vehicle_class is None:
        return None
    offered = await _offered(session, order.id)
    if any(o.status == "offered" for o in offered):
        return None
    settings = await load_settings(session)
    if len(offered) >= settings.get_int("dispatch.max_offers"):
        await _give_up(session, order)
        return None
    seen = {o.agent_id for o in offered}
    ranked = await OrderService(session, agents=DbAgentDirectory(session, now=now)).rank_for(order, order.vehicle_class)
    left = [m for m in ranked if uuid.UUID(m.candidate.ref) not in seen]
    preferred = (order.agent_preference or {}).get("ref")
    picked = next((m for m in left if m.candidate.ref == preferred), left[0] if left else None)
    if picked is None:
        await _give_up(session, order)
        return None
    agent_id = uuid.UUID(picked.candidate.ref)
    expires = now + timedelta(seconds=settings.get_int("agents.pick_timeout_seconds"))
    offer = DispatchOffer(
        order_id=order.id, agent_id=agent_id, seq=len(offered) + 1, status="offered", offered_at=now, expires_at=expires
    )
    session.add(offer)
    await session.flush()
    await defer_in_tx(session, EXPIRE, scheduled_at=expires, offer_id=str(offer.id))
    view = await describe(session, offer, order)
    await notices.queue(
        session,
        "agent",
        agent_id,
        "offer",
        {
            "earn": _naira(view.earn_kobo),
            "items": view.item_count,
            "area": view.area,
            "seconds": settings.get_int("agents.pick_timeout_seconds"),
            "vehicle": order.vehicle_class.capitalize(),
            "url": "/agent",
            "tag": f"offer-{order.id}",
        },
        order_id=order.id,
    )
    log.info("dispatch_offered", order=order.code, seq=offer.seq)
    return offer


async def expire(session: AsyncSession, offer_id: uuid.UUID, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    offer = await session.get(DispatchOffer, offer_id, with_for_update=True)
    if offer is None or offer.status != "offered" or offer.expires_at > now:
        return False
    offer.status, offer.decided_at = "expired", now
    await session.flush()
    await offer_next(session, offer.order_id, now)
    return True


async def _open_offer(session: AsyncSession, offer_id: uuid.UUID, agent: Agent) -> DispatchOffer:
    offer = await session.get(DispatchOffer, offer_id)
    if offer is None or offer.agent_id != agent.id:
        raise OfferError("not_found", "no such offer")
    return offer


async def accept(session: AsyncSession, agent: Agent, offer_id: uuid.UUID, now: datetime | None = None) -> Order:
    now = now or datetime.now(UTC)
    offer = await _open_offer(session, offer_id, agent)
    order = await lock_order(session, offer.order_id)
    await session.refresh(offer, with_for_update=True)
    if offer.status == "expired" or (offer.status == "offered" and offer.expires_at <= now):
        raise OfferError("offer_expired", "this offer has expired")
    if offer.status != "offered" or order.status != OrderStatus.funded:
        raise OfferError("offer_taken", "this order is no longer available")
    busy = await session.execute(
        select(func.count()).select_from(Order).where(Order.agent_id == agent.id, Order.status.in_(BUSY))
    )
    if busy.scalar_one():
        raise OfferError("busy", "finish your current order first")
    try:
        await escrow.assign(session, order.id, agent.id, Actor("agent", str(agent.id)))
    except escrow.EscrowError as exc:
        raise OfferError(exc.code, str(exc)) from None
    offer.status, offer.decided_at = "accepted", now
    await session.execute(
        update(DispatchOffer)
        .where(DispatchOffer.order_id == order.id, DispatchOffer.id != offer.id, DispatchOffer.status == "offered")
        .values(status="withdrawn", decided_at=now)
    )
    if order.customer_id is not None:
        await notices.queue(
            session,
            "customer",
            order.customer_id,
            "agent_accepted",
            {"agent": agent.display_name, "code": order.code, "tag": f"order-{order.id}"},
            order_id=order.id,
        )
    await notices.mark_read(session, order.id, "agent")
    await session.flush()
    return order


async def decline(session: AsyncSession, agent: Agent, offer_id: uuid.UUID, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    offer = await _open_offer(session, offer_id, agent)
    await lock_order(session, offer.order_id)
    await session.refresh(offer, with_for_update=True)
    if offer.status != "offered":
        return
    offer.status, offer.decided_at = "declined", now
    await session.flush()
    await offer_next(session, offer.order_id, now)


@dataclass(frozen=True)
class OfferView:
    id: uuid.UUID
    order_id: uuid.UUID
    code: str
    earn_kobo: int
    item_count: int
    budget_kobo: int
    area: str
    distance_m: int | None
    vehicle: str
    note: str | None
    note_media_id: uuid.UUID | None
    slot_key: str | None
    expires_at: datetime
    seconds_left: int


async def describe(session: AsyncSession, offer: DispatchOffer, order: Order, now: datetime | None = None) -> OfferView:
    """What the agent sees before accepting: never the customer's phone, name, landmark or pin."""
    now = now or datetime.now(UTC)
    shopping, delivery, _, commission = await escrow.quoted_fees(session, order)
    items = (
        await session.execute(select(func.count()).select_from(OrderItem).where(OrderItem.order_id == order.id))
    ).scalar_one()
    delivery_spot = order.details.get("delivery") or {}
    pin = GeoPoint(float(delivery_spot["lat"]), float(delivery_spot["lng"])) if "lat" in delivery_spot else None
    area = "Uyo"
    distance = None
    if pin is not None:
        hit = await reverse(session, pin)
        area = hit.name if hit else area
        where = (
            await session.execute(
                select(func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point)).where(
                    RiderPresence.agent_id == offer.agent_id
                )
            )
        ).first()
        if where is not None:
            maps = StraightLineMaps((await load_settings(session)).get_int("geo.road_factor_bp"))
            distance = maps.distance_m(GeoPoint(float(where[0]), float(where[1])), pin)
    return OfferView(
        id=offer.id,
        order_id=order.id,
        code=order.code,
        earn_kobo=shopping + delivery - commission,
        item_count=int(items),
        budget_kobo=order.basket_kobo,
        area=area,
        distance_m=distance,
        vehicle=order.vehicle_class or "",
        note=order.agent_note,
        note_media_id=order.agent_note_media_id,
        slot_key=order.slot_key,
        expires_at=offer.expires_at,
        seconds_left=max(0, int((offer.expires_at - now).total_seconds())),
    )


async def current(session: AsyncSession, agent: Agent, now: datetime | None = None) -> OfferView | None:
    now = now or datetime.now(UTC)
    offer = (
        await session.execute(
            select(DispatchOffer).where(
                DispatchOffer.agent_id == agent.id, DispatchOffer.status == "offered", DispatchOffer.expires_at > now
            )
        )
    ).scalar_one_or_none()
    if offer is None:
        return None
    order = await session.get_one(Order, offer.order_id)
    return await describe(session, offer, order, now)
