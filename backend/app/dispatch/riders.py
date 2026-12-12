"""Riders and hand-offs (Phase 4B, spec §3.3–§3.7), behind `features.order_split_legs`.

A split order has a `shop` leg (the foot agent) and a `deliver` leg (a rider). After Done
shopping the shop leg waits (`awaiting_handoff`) at a meeting point while the deliver leg is
offered to riders one at a time. The rider types the foot agent's 4-digit hand-off code at
pick-up: the shop leg is done, the deliver leg in progress, and the order is dispatched with the
rider as the actor. Nobody accepting never refunds the order (the items are bought): ops are
alerted and can re-offer, or let the foot agent deliver.

Every step acts only on the state it expects, under the order's row lock, so jobs may run twice.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from geoalchemy2.elements import WKTElement
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, great_circle_m
from app.dispatch.directory import DbAgentDirectory, busy_clause
from app.dispatch.models import DispatchOffer, RiderPresence
from app.jobs.defer import defer_in_tx
from app.notify import service as notices
from app.ops.alerts import raise_alert
from app.orders import legs as order_legs
from app.orders import pin
from app.orders.models import Order, OrderItem, OrderLeg, OrderStatus
from app.orders.state_machine import Actor, OrderEventName, lock_order, record_event, transition

log = structlog.get_logger(__name__)

RIDER_OFFER_NEXT = "dispatch.rider_offer_next"
EXPIRE = "dispatch.expire_offer"


class RiderError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.extra = extra


def _point(p: GeoPoint) -> WKTElement:
    return WKTElement(f"POINT({p.lng} {p.lat})", srid=4326)


async def _xy(session: AsyncSession, geom: Any) -> GeoPoint | None:
    if geom is None:
        return None
    row = (await session.execute(select(func.ST_Y(geom), func.ST_X(geom)))).one()
    return GeoPoint(float(row[0]), float(row[1]))


async def position(session: AsyncSession, agent_id: uuid.UUID | None) -> tuple[GeoPoint, datetime] | None:
    if agent_id is None:
        return None
    row = (
        await session.execute(
            select(func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point), RiderPresence.at).where(
                RiderPresence.agent_id == agent_id
            )
        )
    ).first()
    return (GeoPoint(float(row[0]), float(row[1])), row[2]) if row else None


async def legs_of(session: AsyncSession, order: Order) -> tuple[OrderLeg, OrderLeg]:
    found = await order_legs.for_order(session, order.id)
    shop, deliver = order_legs.leg_of_kind(found, "shop"), order_legs.leg_of_kind(found, "deliver")
    if shop is None or deliver is None:
        raise RiderError("not_split", "this order has no rider leg")
    return shop, deliver


# ---- meeting point (§3.5) ----

_NEAREST_LANDMARK = text(
    """
    SELECT name, ST_Y(point) AS lat, ST_X(point) AS lng FROM places
    WHERE NOT hidden AND kind = 'landmark'
      AND ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    ORDER BY ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography)
    LIMIT 1
    """
)


async def suggest_meeting_point(session: AsyncSession, order: Order, shop: OrderLeg, deliver: OrderLeg) -> None:
    """The nearest landmark to the foot agent (within `handoff.landmark_radius_m`), else where
    they are. Labelled "… · nearest to you". No market involved (4B §3.17)."""
    from app.orders.purchases import focus

    here = await position(session, shop.agent_id)
    origin = here[0] if here else focus(order)
    if origin is None:
        return
    radius = (await load_settings(session)).get_int("handoff.landmark_radius_m")
    hit = (await session.execute(_NEAREST_LANDMARK, {"lat": origin.lat, "lng": origin.lng, "radius": radius})).first()
    if hit is not None:
        deliver.meeting_point = _point(GeoPoint(float(hit.lat), float(hit.lng)))
        deliver.meeting_label = f"{hit.name} · nearest to you"
    else:
        deliver.meeting_point = _point(origin)
        deliver.meeting_label = "Where you are now"


async def set_meeting_point(
    session: AsyncSession, shopper: Agent, order_id: uuid.UUID, *, lat: float, lng: float, label: str | None
) -> OrderLeg:
    """The foot agent moves the meeting point, until a rider accepts."""
    order = await lock_order(session, order_id)
    shop, deliver = await legs_of(session, order)
    if shop.agent_id != shopper.id:
        raise RiderError("not_found", "no such order", 404)
    if shop.status != "awaiting_handoff" or deliver.status not in ("planned", "offered"):
        raise RiderError("rider_accepted", "a rider has accepted; call them to change where you meet")
    deliver.meeting_point = _point(GeoPoint(lat, lng))
    deliver.meeting_label = (label or "").strip()[:160] or "Pin on the map"
    await session.flush()
    return deliver


# ---- waiting for a rider ----


async def await_rider(session: AsyncSession, order: Order) -> None:
    """Done shopping on a split order: no dispatch. The shop leg waits at a meeting point and
    the deliver leg is offered to riders (§3.3)."""
    shop, deliver = await legs_of(session, order)
    shop.status = "awaiting_handoff"
    if deliver.meeting_point is None:
        await suggest_meeting_point(session, order, shop, deliver)
    await record_event(session, order, "awaiting_rider", Actor("agent", str(shop.agent_id)))
    await defer_in_tx(session, RIDER_OFFER_NEXT, leg_id=str(deliver.id))  # at once


async def hand_off_by_choice(session: AsyncSession, shopper: Agent, order_id: uuid.UUID) -> Order:
    """After Done shopping, the agent of a shop_deliver leg hands delivery to a rider (load too
    heavy). The rider's vehicle is the customer's; on a walker order, bicycle first (§3.3)."""
    settings = await load_settings(session)
    if not settings.get_bool("features.order_split_legs"):
        raise RiderError("not_available", "handing off to a rider isn't available yet")
    order = await lock_order(session, order_id)
    if order.agent_id != shopper.id:
        raise RiderError("not_found", "no such order", 404)
    if order.status != OrderStatus.shopping:
        raise RiderError("wrong_status", "finish shopping first")
    from app.agents.work import items_left

    if await items_left(session, order.id):
        raise RiderError("items_left", "buy or skip every item first")
    vehicle = order.vehicle_class if order.vehicle_class in ("bicycle", "motorbike") else "bicycle"
    try:
        await order_legs.split(
            session, order, shop_vehicle=shopper.transport_mode or "walker", deliver_vehicle=vehicle, settings=settings
        )
    except order_legs.LegError as exc:
        raise RiderError(exc.code, str(exc)) from None
    found = await order_legs.for_order(session, order.id)
    shop = order_legs.leg_of_kind(found, "shop")
    if shop is not None:  # the shop leg was already in progress with this agent
        shop.agent_id, shop.status = shopper.id, "in_progress"
    await record_event(session, order, "handoff_chosen", Actor("agent", str(shopper.id)))
    await await_rider(session, order)
    return order


# ---- rider offers (§3.4) ----


async def _leg_offers(session: AsyncSession, leg_id: uuid.UUID) -> list[DispatchOffer]:
    return list(
        (
            await session.execute(
                select(DispatchOffer).where(DispatchOffer.leg_id == leg_id).order_by(DispatchOffer.seq)
            )
        ).scalars()
    )


async def _riders(
    session: AsyncSession, order: Order, deliver: OrderLeg, vehicle: str, seen: set[uuid.UUID], now: datetime
) -> list[tuple[uuid.UUID, int]]:
    """Free riders of this vehicle within `agents.max_km`, nearest to the meeting point first."""
    settings = await load_settings(session)
    from app.dispatch.matching import limit_m
    from app.orders.purchases import focus

    meet = await _xy(session, deliver.meeting_point) or focus(order)
    if meet is None:
        return []
    limit = limit_m(settings, vehicle)  # None: anywhere in the zone (motorbike)
    found = await DbAgentDirectory(session, now=now).candidates(meet, vehicle, 0)
    near = [(uuid.UUID(c.ref), round(great_circle_m(c.point, meet))) for c in found]
    return sorted(((a, d) for a, d in near if a not in seen and (limit is None or d <= limit)), key=lambda x: x[1])


async def _nobody(session: AsyncSession, order: Order, shop: OrderLeg, deliver: OrderLeg) -> None:
    deliver.status = "planned"  # ops can re-offer or let the foot agent deliver
    await raise_alert(
        session, "rider_not_found", f"Order {order.code}: no rider accepted the delivery", ref=str(deliver.id),
        severity="critical",
    )  # fmt: skip
    if shop.agent_id is not None:
        await notices.queue(session, "agent", shop.agent_id, "no_rider", {"code": order.code, "url": "/agent"},
                            order_id=order.id)  # fmt: skip
    log.info("dispatch_no_rider", order=order.code)


async def rider_offer_next(
    session: AsyncSession, leg_id: uuid.UUID, now: datetime | None = None
) -> DispatchOffer | None:
    """Offer the deliver leg to the next rider. No-op unless the leg is waiting with no open offer."""
    from app.dispatch.offers import _naira, delivery_area, leg_net, near_label
    from app.escrow.service import quoted_fees

    now = now or datetime.now(UTC)
    leg = await session.get(OrderLeg, leg_id)
    if leg is None or leg.kind != "deliver":
        return None
    order = await lock_order(session, leg.order_id)
    await session.refresh(leg)
    shop, deliver = await legs_of(session, order)
    if order.status != OrderStatus.shopping or shop.status != "awaiting_handoff":
        return None
    if deliver.status not in ("planned", "offered"):
        return None
    offered = await _leg_offers(session, deliver.id)
    if any(o.status == "offered" for o in offered):
        return None
    settings = await load_settings(session)
    if len(offered) >= settings.get_int("dispatch.max_offers"):
        await _nobody(session, order, shop, deliver)
        return None
    seen = {o.agent_id for o in offered} | ({shop.agent_id} if shop.agent_id else set())
    ranked = await _riders(session, order, deliver, deliver.vehicle_class, seen, now)
    if not ranked and order.vehicle_class == "walker" and deliver.vehicle_class == "bicycle":
        ranked = await _riders(session, order, deliver, "motorbike", seen, now)  # then motorbike (Q3)
        if ranked:
            deliver.vehicle_class = "motorbike"
    if not ranked:
        await _nobody(session, order, shop, deliver)
        return None
    rider_id, distance = ranked[0]
    seconds = settings.get_int("dispatch.rider_offer_seconds")
    offer = DispatchOffer(
        order_id=order.id, leg_id=deliver.id, agent_id=rider_id, seq=len(offered) + 1, status="offered",
        offered_at=now, expires_at=now + timedelta(seconds=seconds),
    )  # fmt: skip
    session.add(offer)
    deliver.status = "offered"
    await session.flush()
    await defer_in_tx(session, EXPIRE, scheduled_at=offer.expires_at, offer_id=str(offer.id))
    shopping, delivery, _, commission = await quoted_fees(session, order)
    items = await session.scalar(select(func.count()).where(OrderItem.order_id == order.id)) or 0
    await notices.queue(
        session, "agent", rider_id, "offer",
        {"code": order.code, "near": await near_label(session, order), "area": await delivery_area(session, order),
         "lead": "deliver to",
         "earn": _naira(leg_net(deliver, shopping + delivery, commission)), "items": items, "seconds": seconds,
         "vehicle": "Delivery only", "url": "/agent", "tag": f"offer-{order.id}"},
        order_id=order.id,
    )  # fmt: skip
    log.info("dispatch_rider_offered", order=order.code, seq=offer.seq, distance_m=distance)
    return offer


async def accept(session: AsyncSession, rider: Agent, offer: DispatchOffer, now: datetime) -> Order:
    """A rider accepts a delivery offer (called by `offers.accept` for deliver legs)."""
    from app.dispatch.offers import OfferError

    order = await lock_order(session, offer.order_id)
    await session.refresh(offer, with_for_update=True)
    deliver = await session.get_one(OrderLeg, offer.leg_id)
    if offer.status == "expired" or (offer.status == "offered" and offer.expires_at <= now):
        raise OfferError("offer_expired", "this offer has expired")
    if offer.status != "offered" or deliver.status != "offered" or order.status != OrderStatus.shopping:
        raise OfferError("offer_taken", "this order is no longer available")
    if (await session.execute(select(busy_clause(rider.id)))).scalar_one():
        raise OfferError("busy", "finish your current order first")
    offer.status, offer.decided_at = "accepted", now
    deliver.agent_id, deliver.status, deliver.accepted_at = rider.id, "accepted", now
    await session.execute(
        update(DispatchOffer)
        .where(DispatchOffer.leg_id == deliver.id, DispatchOffer.id != offer.id, DispatchOffer.status == "offered")
        .values(status="withdrawn", decided_at=now)
    )
    await record_event(session, order, "rider_accepted", Actor("agent", str(rider.id)))
    await notices.mark_read(session, order.id, "agent")
    shop = order_legs.leg_of_kind(await order_legs.for_order(session, order.id), "shop")
    if shop is not None and shop.agent_id is not None:  # tell the foot agent (WhatsApp-mode agents rely on it)
        await notices.queue(
            session, "agent", shop.agent_id, "rider_found",
            {"rider": rider.first_name or rider.display_name or "A rider",
             "place": (deliver.meeting_label or "the meeting point"),
             "code": order.code, "handoff_code": order_legs.handoff_code(deliver) or "",
             "url": f"/agent/orders/{order.id}", "tag": f"rider-{order.id}"},
            order_id=order.id,
        )  # fmt: skip
    await session.flush()
    return order


async def choose_another(session: AsyncSession, shopper: Agent, order_id: uuid.UUID) -> None:
    """The foot agent turns down the rider who accepted (before pick-up); the next rider is offered."""
    order = await lock_order(session, order_id)
    shop, deliver = await legs_of(session, order)
    if shop.agent_id != shopper.id:
        raise RiderError("not_found", "no such order", 404)
    if deliver.status != "accepted" or shop.status != "awaiting_handoff":
        raise RiderError("wrong_status", "no rider to change")
    await session.execute(
        update(DispatchOffer)
        .where(DispatchOffer.leg_id == deliver.id, DispatchOffer.status == "accepted")
        .values(status="declined")
    )
    gone = deliver.agent_id
    deliver.agent_id, deliver.status, deliver.accepted_at = None, "planned", None
    await record_event(session, order, "rider_changed", Actor("agent", str(shopper.id)), data={"rider": str(gone)})
    await defer_in_tx(session, RIDER_OFFER_NEXT, leg_id=str(deliver.id))


async def reoffer(session: AsyncSession, order_id: uuid.UUID, leg_id: uuid.UUID, by: str) -> None:
    """Ops retry the rider search: closed offers are cleared so every rider can be asked again."""
    order = await lock_order(session, order_id)
    shop, deliver = await legs_of(session, order)
    if deliver.id != leg_id:
        raise RiderError("not_found", "no such leg", 404)
    if shop.status != "awaiting_handoff" or deliver.status not in ("planned", "offered"):
        raise RiderError("wrong_status", "this delivery isn't waiting for a rider")
    await session.execute(
        delete(DispatchOffer).where(DispatchOffer.leg_id == deliver.id, DispatchOffer.status != "offered")
    )
    await record_event(session, order, "rider_reoffered", Actor("admin", by))
    await defer_in_tx(session, RIDER_OFFER_NEXT, leg_id=str(deliver.id))


async def assign_to_shopper(session: AsyncSession, order_id: uuid.UUID, leg_id: uuid.UUID, by: str) -> Order:
    """Ops let the foot agent deliver: they get the deliver leg and its fee, and the order is dispatched."""
    order = await lock_order(session, order_id)
    shop, deliver = await legs_of(session, order)
    if deliver.id != leg_id:
        raise RiderError("not_found", "no such leg", 404)
    if shop.status != "awaiting_handoff" or deliver.status not in ("planned", "offered"):
        raise RiderError("wrong_status", "this delivery isn't waiting for a rider")
    now = datetime.now(UTC)
    await session.execute(
        update(DispatchOffer)
        .where(DispatchOffer.leg_id == deliver.id, DispatchOffer.status == "offered")
        .values(status="withdrawn", decided_at=now)
    )
    shop.status, shop.handed_off_at = "done", now
    deliver.agent_id, deliver.status, deliver.accepted_at, deliver.handed_off_at = (
        shop.agent_id,
        "in_progress",
        now,
        now,
    )
    return await transition(session, order.id, OrderEventName.dispatch, Actor("admin", by),
                            data={"assigned_to_shopper": True})  # fmt: skip


# ---- pick-up (§3.5, §3.7) ----


async def _rider_leg(session: AsyncSession, rider: Agent, order: Order) -> tuple[OrderLeg, OrderLeg]:
    shop, deliver = await legs_of(session, order)
    if deliver.agent_id != rider.id:
        raise RiderError("not_found", "no such order", 404)
    return shop, deliver


async def pickup(
    session: AsyncSession, rider: Agent, order_id: uuid.UUID, code: str, *, fix: GeoPoint | None = None,
    now: datetime | None = None,
) -> Order:  # fmt: skip
    """The rider types the foot agent's code. Right: the bags change hands and the order is
    dispatched with the rider as the actor. Wrong: counted; the code locks at the limit."""
    now = now or datetime.now(UTC)
    order = await lock_order(session, order_id)
    shop, deliver = await _rider_leg(session, rider, order)
    if deliver.status != "accepted" or shop.status != "awaiting_handoff":
        raise RiderError("wrong_status", "this order isn't waiting for pick-up")
    if deliver.handoff_locked_at is not None:
        raise RiderError("code_locked", "the code is locked; Runns support will unlock it", 423)
    if not pin.code_matches(deliver.handoff_salt, deliver.handoff_hash, code):
        settings = await load_settings(session)
        deliver.handoff_attempts += 1
        left = settings.get_int("handoff.code_max_tries") - deliver.handoff_attempts
        if left <= 0:
            deliver.handoff_locked_at = now
            await raise_alert(session, "handoff_locked", f"Order {order.code}: hand-off code locked",
                              ref=str(deliver.id), severity="critical")  # fmt: skip
            await session.flush()
            raise RiderError("code_locked", "too many wrong codes; Runns support will unlock it", 423)
        await session.flush()
        raise RiderError("wrong_code", "that code is wrong", 422, attempts_left=left)
    shopper_at = await position(session, shop.agent_id)
    shop.status, shop.handed_off_at = "done", now
    deliver.status, deliver.handed_off_at = "in_progress", now
    await transition(session, order.id, OrderEventName.dispatch, Actor("agent", str(rider.id)))
    await record_event(
        session, order, "handoff", Actor("agent", str(rider.id)),
        data={"shopper": str(shop.agent_id), "rider": str(rider.id), "at": now.isoformat(),
              "shopper_at": [shopper_at[0].lat, shopper_at[0].lng] if shopper_at else None,
              "rider_at": [fix.lat, fix.lng] if fix else None},
    )  # fmt: skip
    if order.customer_id is not None:
        await notices.queue(session, "customer", order.customer_id, "rider_on_way",
                            {"agent": rider.display_name, "code": order.code, "tag": f"order-{order.id}"},
                            order_id=order.id)  # fmt: skip
    return order


async def pickup_issue(
    session: AsyncSession, rider: Agent, order_id: uuid.UUID, kind: str, note: str | None, photo_id: uuid.UUID | None
) -> None:
    """Damaged or missing bags at pick-up: no hand-off; ops decide (§3.7)."""
    if kind not in ("damaged", "missing"):
        raise RiderError("invalid_kind", "choose damaged or missing", 422)
    order = await lock_order(session, order_id)
    shop, deliver = await _rider_leg(session, rider, order)
    if deliver.status != "accepted" or shop.status != "awaiting_handoff":
        raise RiderError("wrong_status", "this order isn't waiting for pick-up")
    deliver.pickup_issue = {"kind": kind, "note": (note or "").strip()[:300],
                            "photo_media_id": str(photo_id) if photo_id else None,
                            "at": datetime.now(UTC).isoformat()}  # fmt: skip
    await raise_alert(session, "pickup_issue", f"Order {order.code}: rider reports {kind} bags at pick-up",
                      ref=str(deliver.id), severity="critical")  # fmt: skip
    await record_event(session, order, "pickup_issue", Actor("agent", str(rider.id)), data={"kind": kind})


async def unlock_handoff(session: AsyncSession, order_id: uuid.UUID, leg_id: uuid.UUID, by: str) -> None:
    order = await lock_order(session, order_id)
    _, deliver = await legs_of(session, order)
    if deliver.id != leg_id:
        raise RiderError("not_found", "no such leg", 404)
    deliver.handoff_attempts, deliver.handoff_locked_at = 0, None
    await record_event(session, order, "handoff_unlocked", Actor("admin", by))
