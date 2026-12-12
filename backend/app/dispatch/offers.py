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
from typing import Any

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, StraightLineMaps, great_circle_m
from app.catalog.places import reverse
from app.dispatch.directory import DbAgentDirectory, busy_clause
from app.dispatch.models import DispatchOffer, RiderPresence
from app.escrow import service as escrow
from app.jobs.defer import defer_in_tx
from app.notify import service as notices
from app.orders import legs as order_legs
from app.orders import pin
from app.orders.models import Order, OrderItem, OrderLeg, OrderStatus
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


NO_MARKET = "the market"


async def near_label(session: AsyncSession, order: Order) -> str:
    """Where the shopping happens, for job alerts only: the `agent_new_job` template and the
    push/SMS alert (founder, 11 Dec 2026). The offer screen and the WhatsApp offer show the
    delivery area instead (`delivery_area`). The customer's "Buy from" place when they named
    one, else the display name of the active market nearest the delivery spot ("Itam
    market"). Never a bare community, the city, or the customer's own landmark or address."""
    from app.catalog.models import Market
    from app.orders.checkin import named_place

    named = named_place(order)
    if named is not None:
        return named[1]
    spot = (order.details or {}).get("delivery") or {}
    if "lat" not in spot:
        return NO_MARKET
    here = func.ST_SetSRID(func.ST_MakePoint(float(spot["lng"]), float(spot["lat"])), 4326)
    name = await session.scalar(
        select(Market.name)
        .where(Market.status == "active", Market.point.is_not(None))
        .order_by(func.ST_Distance(func.Geography(Market.point), func.Geography(here)))
        .limit(1)
    )
    return name or NO_MARKET


async def delivery_area(session: AsyncSession, order: Order) -> str:
    """The area the delivery goes to, as the offer screen and the WhatsApp offer show it
    ("Deliver to Ewet Housing"): the nearest place in our places list, else Uyo."""
    spot = (order.details or {}).get("delivery") or {}
    if "lat" not in spot:
        return "Uyo"
    hit = await reverse(session, GeoPoint(float(spot["lat"]), float(spot["lng"])))
    return hit.name if hit else "Uyo"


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


async def _leg_to_offer(session: AsyncSession, order: Order) -> OrderLeg:
    """The leg a shopping offer is for: the first leg (shop_deliver, or shop once split)."""
    found = await order_legs.for_order(session, order.id)
    if found:
        return found[0]
    leg = OrderLeg(order_id=order.id, seq=1, kind="shop_deliver", vehicle_class=order.vehicle_class or "walker")
    session.add(leg)  # an order paid before legs were planned at confirm
    await session.flush()
    return leg


async def _split_walker(session: AsyncSession, order: Order, seen: set[uuid.UUID], now: datetime, settings: Any):  # type: ignore[no-untyped-def]
    """A free walker within `dispatch.split_walker_radius_m` of the named place (else the
    delivery) who can carry the basket (the directory applies the tier cap), best first; None if
    there is none (§3.3, §3.17)."""
    from app.orders.purchases import focus
    from app.orders.service import OrderService

    centre = focus(order)
    if centre is None:
        return None
    radius = settings.get_int("dispatch.split_walker_radius_m")
    ranked = await OrderService(session, agents=DbAgentDirectory(session, now=now)).rank_for(order, "walker")
    return next(
        (
            m
            for m in ranked
            if uuid.UUID(m.candidate.ref) not in seen and great_circle_m(m.candidate.point, centre) <= radius
        ),
        None,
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
    leg = await _leg_to_offer(session, order)
    seen = {o.agent_id for o in offered}
    ranked = await OrderService(session, agents=DbAgentDirectory(session, now=now)).rank_for(order, order.vehicle_class)
    left = [m for m in ranked if uuid.UUID(m.candidate.ref) not in seen]
    preferred = (order.agent_preference or {}).get("ref")
    picked = next((m for m in left if m.candidate.ref == preferred), left[0] if left else None)
    if (
        picked is None
        and settings.get_bool("features.order_split_legs")
        and order.vehicle_class in ("bicycle", "motorbike")
        and leg.kind == "shop_deliver"
    ):
        picked = await _split_walker(session, order, seen, now, settings)
        if picked is not None:  # a walker shops, a rider delivers (§3.3)
            await order_legs.split(
                session, order, shop_vehicle="walker", deliver_vehicle=order.vehicle_class, settings=settings
            )
            log.info("dispatch_split", order=order.code)
    if picked is None:
        await _give_up(session, order)
        return None
    agent_id = uuid.UUID(picked.candidate.ref)
    expires = now + timedelta(seconds=settings.get_int("agents.pick_timeout_seconds"))
    offer = DispatchOffer(
        order_id=order.id, leg_id=leg.id, agent_id=agent_id, seq=len(offered) + 1, status="offered",
        offered_at=now, expires_at=expires,
    )  # fmt: skip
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
            "code": order.code,
            "near": view.near,  # job alerts only
            "area": view.area,  # the WhatsApp offer: "deliver to Ewet Housing"
            "lead": "customer in" if leg.kind == "shop" else "deliver to",
            "budget": _naira(view.budget_kobo),
            "distance_m": view.distance_m,
            "earn": _naira(view.earn_kobo),
            "items": view.item_count,
            "seconds": settings.get_int("agents.pick_timeout_seconds"),
            "vehicle": "Shopping only" if leg.kind == "shop" else order.vehicle_class.capitalize(),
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
    await _next_for(session, offer, now)
    return True


async def _next_for(session: AsyncSession, offer: DispatchOffer, now: datetime) -> None:
    """After an offer closes: the next rider for a deliver leg, else the next shopper."""
    leg = await session.get(OrderLeg, offer.leg_id)
    if leg is not None and leg.kind == "deliver":
        from app.dispatch import riders

        await riders.rider_offer_next(session, leg.id, now)
    else:
        await offer_next(session, offer.order_id, now)


async def _open_offer(session: AsyncSession, offer_id: uuid.UUID, agent: Agent) -> DispatchOffer:
    offer = await session.get(DispatchOffer, offer_id)
    if offer is None or offer.agent_id != agent.id:
        raise OfferError("not_found", "no such offer")
    return offer


async def _fresh_fix(session: AsyncSession, agent: Agent, now: datetime) -> None:
    """Accepting needs a location no older than `agents.location_fresh_seconds`: an agent found
    on an old fix (screen locked) sends a new one with Accept (4B 0.12)."""
    settings = await load_settings(session)
    at = await session.scalar(select(RiderPresence.at).where(RiderPresence.agent_id == agent.id))
    if at is None or at < now - timedelta(seconds=settings.get_int("agents.location_fresh_seconds")):
        raise OfferError("location_needed", "share your location to accept this order")


async def accept(session: AsyncSession, agent: Agent, offer_id: uuid.UUID, now: datetime | None = None) -> Order:
    now = now or datetime.now(UTC)
    offer = await _open_offer(session, offer_id, agent)
    await _fresh_fix(session, agent, now)
    leg = await session.get(OrderLeg, offer.leg_id)
    if leg is not None and leg.kind == "deliver":
        from app.dispatch import riders

        return await riders.accept(session, agent, offer, now)
    order = await lock_order(session, offer.order_id)
    await session.refresh(offer, with_for_update=True)
    if offer.status == "expired" or (offer.status == "offered" and offer.expires_at <= now):
        raise OfferError("offer_expired", "this offer has expired")
    if offer.status != "offered" or order.status != OrderStatus.funded:
        raise OfferError("offer_taken", "this order is no longer available")
    if (await session.execute(select(busy_clause(agent.id)))).scalar_one():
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
    await _next_for(session, offer, now)


leg_net = order_legs.leg_net


@dataclass(frozen=True)
class OfferView:
    id: uuid.UUID
    order_id: uuid.UUID
    code: str
    earn_kobo: int
    item_count: int
    budget_kobo: int
    area: str  # the delivery area the offer screen shows: "Ewet Housing"
    near: str  # job alerts only: "Itam market", or the customer's "Buy from" place
    distance_m: int | None
    vehicle: str
    kind: str  # shop_deliver | shop (a rider delivers) | deliver (items already bought)
    note: str | None
    note_media_id: uuid.UUID | None
    slot_key: str | None
    expires_at: datetime
    seconds_left: int
    buy_from: str | None = None  # the place the customer named (4B §3.17)


async def describe(session: AsyncSession, offer: DispatchOffer, order: Order, now: datetime | None = None) -> OfferView:
    """What the agent sees before accepting: never the customer's phone, name, landmark or pin."""
    now = now or datetime.now(UTC)
    shopping, delivery, _, commission = await escrow.quoted_fees(session, order)
    leg = await session.get(OrderLeg, offer.leg_id)
    earn = shopping + delivery - commission
    if leg is not None and leg.kind != "shop_deliver":
        earn = leg_net(leg, shopping + delivery, commission)
    items = (
        await session.execute(select(func.count()).select_from(OrderItem).where(OrderItem.order_id == order.id))
    ).scalar_one()
    from app.orders.checkin import named_place

    named = named_place(order)
    delivery_spot = order.details.get("delivery") or {}
    pin = GeoPoint(float(delivery_spot["lat"]), float(delivery_spot["lng"])) if "lat" in delivery_spot else None
    distance = None
    if pin is not None:
        where = (
            await session.execute(
                select(func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point)).where(
                    RiderPresence.agent_id == offer.agent_id
                )
            )
        ).first()
        if where is not None:
            maps = StraightLineMaps((await load_settings(session)).get_int("geo.road_factor_bp"))
            here = GeoPoint(float(where[0]), float(where[1]))
            # Through the named place when there is one: the trip the agent actually makes.
            distance = (
                maps.distance_m(here, named[0]) + maps.distance_m(named[0], pin)
                if named
                else maps.distance_m(here, pin)
            )
    return OfferView(
        buy_from=named[1] if named else None,
        id=offer.id,
        order_id=order.id,
        code=order.code,
        earn_kobo=earn,
        item_count=int(items),
        budget_kobo=order.basket_kobo,
        area=await delivery_area(session, order),
        near=await near_label(session, order),
        distance_m=distance,
        vehicle=order.vehicle_class or "",
        kind=leg.kind if leg is not None else "shop_deliver",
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
