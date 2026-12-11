"""An agent's work on their order (Phase 4A; spec §3.9-3.11): start shopping (M1), record
purchases with a photo (M2 proof in the same transaction), ask for approvals, skip, done
shopping, arrive at the gate, complete with the customer's PIN, or report they can't deliver.

Every money step goes through `app.escrow.service`, every status change through `transition`.
An agent only ever acts on the order assigned to them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, great_circle_m
from app.chat import service as chat
from app.dispatch import presence
from app.escrow import service as escrow
from app.media.models import MediaRecord
from app.media.store import MediaKind
from app.notify import service as notices
from app.ops.alerts import raise_alert
from app.orders import pin as delivery_pin
from app.orders.models import Order, OrderApproval, OrderItem, OrderPurchase, OrderStatus
from app.orders.purchases import Fix, PurchaseRejected, Purchases, implausible, item_states
from app.orders.state_machine import SYSTEM, Actor, OrderEventName, lock_order, record_event, transition

log = structlog.get_logger(__name__)

ASK_KINDS = ("price_over", "quantity_change", "substitute")
CANT_DELIVER = ("not_answering", "cant_find", "unsafe", "not_at_address", "refused")
# Reasons that can come before reaching the gate, with no wait (4B Part A, agent-cant-deliver board).
CANT_DELIVER_EN_ROUTE = ("cant_find", "unsafe")


class WorkError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.extra = extra


def _actor(agent: Agent) -> Actor:
    return Actor("agent", str(agent.id))


async def own_order(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, *, lock: bool = False, role: str = "shopper"
) -> Order:
    """The order, if this agent may act on it: `shopper` (the shopping agent: buying, Done
    shopping), `custodian` (whoever holds the bags: arrive, PIN, can't deliver; 4B), or `any`
    (the shopper or an agent on one of its legs: viewing)."""
    from app.orders import legs as order_legs

    order = await lock_order(session, order_id) if lock else await session.get(Order, order_id)
    if order is None:
        raise WorkError("not_found", "no such order", 404)
    if role == "custodian":
        ok = await order_legs.custodian(session, order) == agent.id
    elif role == "any":
        ok = order.agent_id == agent.id or any(
            leg.agent_id == agent.id for leg in await order_legs.for_order(session, order.id)
        )
    else:
        ok = order.agent_id == agent.id
    if not ok:
        raise WorkError("not_found", "no such order", 404)
    return order


def pin_point(order: Order) -> GeoPoint | None:
    spot = order.details.get("delivery") or {}
    if "lat" not in spot or "lng" not in spot:
        return None
    return GeoPoint(float(spot["lat"]), float(spot["lng"]))


def _escrow(exc: escrow.EscrowError) -> WorkError:
    return WorkError(exc.code, str(exc), 409 if exc.code in ("wrong_status", "money_released") else 422)


# ---- start shopping (M1) ----


@dataclass(frozen=True)
class Started:
    first_tranche_kobo: int
    bank_last4: str | None


async def start_shopping(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, *, selfie_id: uuid.UUID, fix: GeoPoint, accuracy_m: int,
    now: datetime | None = None,
) -> Started:  # fmt: skip
    await own_order(session, agent, order_id)
    selfie = await session.get(MediaRecord, selfie_id)
    if selfie is None or selfie.kind != MediaKind.selfie_live.value:
        raise WorkError("selfie_missing", "take the selfie again", 422)
    try:
        m1 = await escrow.check_in(
            session, order_id, agent.id, lat=fix.lat, lng=fix.lng, accuracy_m=accuracy_m,
            selfie_media_id=selfie_id, now=now,
        )  # fmt: skip
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None
    reasons = (m1.reason or "").split(",")
    if "too_far" in reasons:
        km = round(int(m1.evidence.get("distance_m") or 0) / 1000, 1)
        raise WorkError("too_far", f"You're too far from this order ({km} km). Shop near the customer.", 422,
                        distance_m=m1.evidence.get("distance_m"))  # fmt: skip
    if "selfie_stale" in reasons:
        raise WorkError("selfie_stale", "take the selfie again", 422)
    await _away_from_named_place(session, agent, order_id, m1.evidence.get("place") or {})
    await presence.report(session, agent, lat=fix.lat, lng=fix.lng, accuracy_m=accuracy_m, now=now)
    sent = await escrow.released_kobo(session, order_id)
    recipient = await escrow.recipient_for(session, agent)
    return Started(sent, recipient.account_last4 if recipient else None)


async def _away_from_named_place(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, place: dict[str, Any]
) -> None:
    """The customer named a place and the agent checked in elsewhere: the money still goes out,
    the customer is told in the chat and ops get a review flag (4B §3.17)."""
    from app.orders import checkin
    from app.orders.purchases import _flag

    order = await session.get_one(Order, order_id)
    named = checkin.named_place(order)
    if named is None or place.get("kind") == "named_place":
        return
    name = agent.first_name or "Your agent"
    await chat.notice(session, order, f"{name} is shopping somewhere other than {named[1]}.")
    await _flag(session, order, "away_from_named_place", {"place": place, "asked_for": named[1]})


# ---- shopping ----


async def record_purchase(
    session: AsyncSession,
    agent: Agent,
    order_id: uuid.UUID,
    *,
    item_id: uuid.UUID,
    price_kobo: int,
    quantity_milli: int | None,
    photo_id: uuid.UUID | None,
    fix: GeoPoint,
    accuracy_m: int,
    approval_id: uuid.UUID | None = None,
    confirmed: bool = False,
    review: bool = False,
    now: datetime | None = None,
) -> bool:
    """Record one purchase and prove it. Returns True when it released the next tranche.
    A purchase that looks mistyped is refused (`check_purchase`) until `confirmed`. With
    `review` (a WhatsApp photo whose proof code couldn't be read) it is saved but isn't proof
    until ops accept it (`accept_review`)."""
    now = now or datetime.now(UTC)
    order = await own_order(session, agent, order_id)
    if order.status not in (OrderStatus.shopping, OrderStatus.extra_approval):
        raise WorkError("wrong_status", "start shopping first")
    if photo_id is None:
        raise WorkError("photo_required", "take a photo of the item and its price", 422)
    photo = await session.get(MediaRecord, photo_id)
    if photo is None or photo.kind != MediaKind.receipt.value:
        raise WorkError("photo_required", "take a photo of the item and its price", 422)
    if price_kobo <= 0:
        raise WorkError("invalid_price", "enter what you paid", 422)
    if not confirmed:
        item = await session.get(OrderItem, item_id)
        if item is not None and item.order_id == order.id:
            question = implausible(item, price_kobo, quantity_milli, await load_settings(session))
            if question:
                raise WorkError("check_purchase", question, 409)
    try:
        purchase = await Purchases(session, now=now).record(
            order_id, item_id, _actor(agent), price_kobo=price_kobo, vehicle=order.vehicle_class or "walker",
            fix=Fix(now, fix, accuracy_m), quantity_milli=quantity_milli, approval_id=approval_id,
            photo_media_id=photo_id,
        )  # fmt: skip
    except PurchaseRejected as exc:
        raise WorkError(exc.code, str(exc), 409 if exc.code in ("skipped", "needs_approval") else 422) from None
    if review:
        purchase.proof_status = "review"
        await session.flush()
        return False
    try:
        released = await escrow.record_proof(session, order_id, agent.id, [purchase.id])
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None
    return released is not None


async def accept_review(session: AsyncSession, purchase_id: uuid.UUID, *, accepted: bool) -> bool:
    """Ops looked at a WhatsApp item photo held for review. Accepted: it becomes proof (and may
    release the next tranche; returns True then). Rejected: it never counts."""
    purchase = await session.get(OrderPurchase, purchase_id, with_for_update=True)
    if purchase is None or purchase.proof_status != "review":
        raise WorkError("not_found", "no photo waiting for review", 404)
    if not accepted:
        purchase.proof_status = "rejected"
        await session.flush()
        return False
    purchase.proof_status = "ok"
    order = await session.get_one(Order, purchase.order_id)
    if order.agent_id is None:
        return False
    try:
        released = await escrow.record_proof(session, order.id, order.agent_id, [purchase.id])
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None
    return released is not None


async def ask(
    session: AsyncSession,
    agent: Agent,
    order_id: uuid.UUID,
    kind: str,
    *,
    item_id: uuid.UUID | None,
    delta_kobo: int,
    note: str | None,
    photo_id: uuid.UUID | None,
    fix: GeoPoint | None,
    now: datetime | None = None,
) -> OrderApproval:
    """Ask the customer (price over, quantity or substitute). Where to buy is the agent's call."""
    now = now or datetime.now(UTC)
    order = await own_order(session, agent, order_id)
    if kind not in ASK_KINDS:
        raise WorkError("invalid_kind", "that isn't something to ask for", 422)
    allowed = (OrderStatus.agent_assigned, OrderStatus.shopping, OrderStatus.extra_approval)
    if order.status not in allowed or order.status == OrderStatus.agent_assigned:
        raise WorkError("wrong_status", "you can't ask for that now")
    if item_id is None:
        raise WorkError("item_needed", "choose the item", 422)
    if kind == "substitute" and photo_id is None:
        raise WorkError("photo_required", "take a photo of the substitute", 422)
    payload: dict[str, object] = {}
    if note:
        payload["note"] = note.strip()[:300]
    if photo_id:
        payload["photo_media_id"] = str(photo_id)
    if fix:
        payload["lat"], payload["lng"] = fix.lat, fix.lng
    approval = await Purchases(session, now=now).request(
        order_id, kind, _actor(agent), item_id=item_id, delta_kobo=delta_kobo, payload=payload
    )
    if approval.status == "pending" and order.customer_id is not None:
        item = await session.get(OrderItem, item_id) if item_id else None
        settings = await load_settings(session)
        await notices.queue(
            session, "customer", order.customer_id, "approval_needed",
            {"agent": agent.display_name, "item": item.name if item else "a shop outside the area", "code": order.code,
             "minutes": settings.get_int("approvals.ttl_minutes"), "tag": f"order-{order.id}"},
            order_id=order.id,
        )  # fmt: skip
    return approval


async def skip(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, item_id: uuid.UUID, reason: str | None
) -> None:
    order = await own_order(session, agent, order_id, lock=True)
    if order.status not in (OrderStatus.shopping, OrderStatus.extra_approval):
        raise WorkError("wrong_status", "start shopping first")
    item = await session.get(OrderItem, item_id)
    if item is None or item.order_id != order.id:
        raise WorkError("not_found", "that item isn't on this order", 404)
    states = await item_states(session, order.id)
    if states.get(item_id) == "bought":
        raise WorkError("already_bought", "you already bought this item")
    if states.get(item_id) == "skipped":
        return
    session.add(
        OrderApproval(
            order_id=order.id, order_item_id=item_id, kind="skip", status="declined", decided_at=datetime.now(UTC),
            decided_by="agent", payload={"reason": (reason or "").strip()[:200]},
        )
    )  # fmt: skip
    await session.flush()
    await chat.notice(session, order, f"{item.name} wasn't available, so it was skipped. You won't pay for it.")
    await record_event(session, order, "item_skipped", _actor(agent), data={"item": str(item_id)})


async def items_left(session: AsyncSession, order_id: uuid.UUID) -> int:
    states = await item_states(session, order_id)
    return sum(1 for s in states.values() if s not in ("bought", "skipped"))


async def done_shopping(session: AsyncSession, agent: Agent, order_id: uuid.UUID) -> Order:
    order = await own_order(session, agent, order_id, lock=True)
    if order.status != OrderStatus.shopping:
        raise WorkError("wrong_status", "finish what's waiting for the customer's OK first")
    left = await items_left(session, order.id)
    if left:
        raise WorkError("items_left", f"{left} item(s) still to buy or skip", left=left)
    from app.orders import legs as order_legs

    legs = await order_legs.for_order(session, order.id)
    if order_legs.is_split(legs):
        from app.dispatch import riders

        await riders.await_rider(session, order)  # a rider delivers: wait at the meeting point (4B)
        return order
    settings = await load_settings(session)
    if settings.get_bool("features.start_delivery_handshake") and legs:
        await _hold_for_start(session, order, legs[0], agent, settings)
        return order
    try:
        return await escrow.dispatch(session, order_id, agent.id)
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None


# ---- Start delivery (decision 10) ----


def start_deadline(order: Order, now: datetime, settings: Any) -> datetime:
    """As soon as possible: within `delivery.start_within_minutes`. A slot: that long before its
    deliver-by time, never earlier than now."""
    from app.orders.slots import deliver_by_at

    within = timedelta(minutes=settings.get_int("delivery.start_within_minutes"))
    by = deliver_by_at(order.slot_key, order.slot_date, settings)
    return now + within if by is None else max(now, by - within)


async def _hold_for_start(session: AsyncSession, order: Order, leg: Any, agent: Agent, settings: Any) -> None:
    """Done shopping with the handshake on: the items are bought and the order waits for the
    agent's Start delivery. No dispatch, no live map; ops are alerted at the deadline."""
    from app.jobs.defer import defer_in_tx
    from app.jobs.tasks import ORDERS_START_DELIVERY_DUE

    now = datetime.now(UTC)
    leg.status, leg.start_by = "ready", start_deadline(order, now, settings)
    await record_event(session, order, "ready_to_deliver", _actor(agent), data={"start_by": leg.start_by.isoformat()})
    await defer_in_tx(session, ORDERS_START_DELIVERY_DUE, scheduled_at=leg.start_by, leg_id=str(leg.id))


async def start_delivery(session: AsyncSession, agent: Agent, order_id: uuid.UUID) -> Order:
    """The agent sets off with the bought items: the order goes out for delivery and tracking starts."""
    from app.orders import legs as order_legs

    order = await own_order(session, agent, order_id, lock=True)
    legs = await order_legs.for_order(session, order.id)
    if order.status != OrderStatus.shopping or not legs or legs[0].status != "ready":
        raise WorkError("wrong_status", "tap Done shopping first")
    try:
        return await escrow.dispatch(session, order_id, agent.id)  # the leg follows the order
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None


async def start_delivery_due(session: AsyncSession, leg_id: uuid.UUID) -> None:
    """The deadline passed: if the items still wait, alert ops (once per leg)."""
    from app.orders.models import OrderLeg

    leg = await session.get(OrderLeg, leg_id)
    if leg is None or leg.status != "ready":
        return
    order = await session.get_one(Order, leg.order_id)
    await raise_alert(
        session, "start_delivery_late", f"Order {order.code}: items bought but the delivery hasn't started",
        ref=str(leg.id),
    )  # fmt: skip


# ---- delivery ----


async def arrive(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, *, fix: GeoPoint, accuracy_m: int,
    now: datetime | None = None,
) -> Order:  # fmt: skip
    now = now or datetime.now(UTC)
    order = await own_order(session, agent, order_id, lock=True, role="custodian")
    if order.status != OrderStatus.out_for_delivery:
        raise WorkError("wrong_status", "finish shopping first")
    settings = await load_settings(session)
    if accuracy_m > escrow.max_fix_accuracy_m(settings):
        raise WorkError("gps_inaccurate", "GPS isn't accurate enough; step outside and try again", 422)
    spot = pin_point(order)
    if spot is not None:
        away = round(great_circle_m(fix, spot))
        if away > settings.get_int("delivery.arrive_radius_m"):
            raise WorkError("too_far", f"You're {away:,} m away", 422, distance_m=away)
    try:
        order = await escrow.arrive(session, order_id, agent.id)
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None
    order.arrived_at = now
    await presence.report(session, agent, lat=fix.lat, lng=fix.lng, accuracy_m=accuracy_m, now=now)
    if order.customer_id is not None:
        await notices.queue(
            session, "customer", order.customer_id, "agent_arrived",
            {"agent": agent.display_name, "code": order.code, "tag": f"order-{order.id}"}, order_id=order.id,
        )  # fmt: skip
    return order


async def complete(session: AsyncSession, agent: Agent, order_id: uuid.UUID, typed_pin: str) -> Order:
    order = await own_order(session, agent, order_id, lock=True, role="custodian")
    if order.status != OrderStatus.arrived:
        raise WorkError("wrong_status", "mark Arrived first")
    if order.pin_locked_at is not None:
        raise WorkError("pin_locked", "Too many wrong PINs. Chat with Runns ops to unlock it.", 423)
    if not delivery_pin.matches(order, typed_pin):
        settings = await load_settings(session)
        order.pin_attempts += 1
        left = settings.get_int("delivery.pin_max_attempts") - order.pin_attempts
        if left <= 0:
            order.pin_locked_at = datetime.now(UTC)
            await raise_alert(
                session, "pin_locked", f"Order {order.code}: delivery PIN locked after wrong tries",
                ref=str(order.id), severity="critical",
            )  # fmt: skip
            await record_event(session, order, "pin_locked", _actor(agent))
            await session.flush()
            raise WorkError("pin_locked", "Too many wrong PINs. Chat with Runns ops to unlock it.", 423)
        await session.flush()
        raise WorkError("wrong_pin", f"That PIN isn't right. {left} tries left.", 422, attempts_left=left)
    try:
        order = await escrow.complete(session, order_id, _actor(agent))
    except escrow.EscrowError as exc:
        raise _escrow(exc) from None
    agent.completed_orders += 1
    session.add(AgentEvent(agent_id=agent.id, kind="completed", actor_type="agent", actor_id=str(agent.id),
                           data={"order": order.code}))  # fmt: skip
    if order.agent_id is not None and order.agent_id != agent.id:  # a split order: the shopper counts too
        shopper = await session.get_one(Agent, order.agent_id)
        shopper.completed_orders += 1
        session.add(AgentEvent(agent_id=shopper.id, kind="completed", actor_type="agent", actor_id=str(agent.id),
                               data={"order": order.code, "leg": "shop"}))  # fmt: skip
    return order


async def cant_deliver(
    session: AsyncSession, agent: Agent, order_id: uuid.UUID, reason: str, now: datetime | None = None
) -> None:
    now = now or datetime.now(UTC)
    order = await own_order(session, agent, order_id, lock=True, role="custodian")
    if reason not in CANT_DELIVER:
        raise WorkError("invalid_reason", "choose what happened", 422)
    en_route = reason in CANT_DELIVER_EN_ROUTE
    if en_route and order.status not in (OrderStatus.out_for_delivery, OrderStatus.arrived):
        raise WorkError("wrong_status", "start the delivery first")
    if not en_route and (order.status != OrderStatus.arrived or order.arrived_at is None):
        raise WorkError("wrong_status", "mark Arrived first")
    settings = await load_settings(session)
    ready = (order.arrived_at or now) + timedelta(minutes=settings.get_int("delivery.wait_minutes"))
    if not en_route and now < ready:
        wait = int((ready - now).total_seconds() // 60) + 1
        raise WorkError("wait", f"Wait {wait} more minute(s) at the gate first", wait_minutes=wait)
    words = {
        "not_answering": "the customer isn't answering",
        "cant_find": "the agent can't find the place",
        "unsafe": "it isn't safe to go there",
        "not_at_address": "the customer isn't at the address",
        "refused": "the customer refused the order",
    }[reason]
    await raise_alert(session, "cant_deliver", f"Order {order.code}: {words}", ref=str(order.id), severity="critical")
    await chat.notice(session, order, "Your agent couldn't hand over your order. Runns support will call you.")
    await record_event(session, order, "cant_deliver", _actor(agent), data={"reason": reason})


# ---- an agent who goes silent before shopping ----


async def unassign_silent(session: AsyncSession, now: datetime | None = None) -> int:
    """Assigned orders whose agent has sent no location for `agents.assigned_stale_seconds`
    go back to offering (no money has moved before M1). Returns how many."""
    from app.dispatch import offers
    from app.dispatch.models import RiderPresence

    now = now or datetime.now(UTC)
    settings = await load_settings(session)
    cutoff = now - timedelta(seconds=settings.get_int("agents.assigned_stale_seconds"))
    last = select(RiderPresence.at).where(RiderPresence.agent_id == Order.agent_id).scalar_subquery()
    stale = (
        (
            await session.execute(
                select(Order.id).where(
                    Order.status == OrderStatus.agent_assigned, func.coalesce(last, Order.updated_at) < cutoff
                )
            )
        )
        .scalars()
        .all()
    )
    for order_id in stale:
        order = await lock_order(session, order_id)
        if order.status != OrderStatus.agent_assigned or await escrow.released_kobo(session, order.id):
            continue
        gone = order.agent_id
        await escrow.cancel_planned(session, order.id)
        order.agent_id = None
        await transition(session, order.id, OrderEventName.unassign, SYSTEM, data={"agent": str(gone)})
        await offers.start(session, order, now)
        log.info("agent_unassigned", order=order.code)
    return len(stale)
