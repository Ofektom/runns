"""The customer's tracking page: one payload, polled every `tracking.poll_seconds`.

Never names or locates a market. The agent's live position appears only while the order
is active (shopping to delivery, CLAUDE.md rule 20 as amended) and only once
`features.order_live_gps` is on (Phase 4). No phone numbers: Call agent goes through
`call_target`, which logs the call and hands the number only to the dialer redirect.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import GeoPoint, great_circle_m
from app.chat import service as chat
from app.core.config import get_settings
from app.ledger.models import LedgerAccount, LedgerEntry, LedgerJournal
from app.ledger.service import Ledger, acct
from app.orders import cancel as cancellation
from app.orders import pin as delivery_pin
from app.orders.models import Order, OrderApproval, OrderItem, OrderStatus
from app.orders.purchases import item_states
from app.orders.state_machine import Actor, record_event
from app.orders.street import STREET_LINES

S = OrderStatus

# Paid, Shopping, On the way, Delivered: how many of the four steps are done.
_STEP = {
    S.awaiting_payment: 0,
    S.funded: 1,
    S.agent_assigned: 1,
    S.shopping: 1,
    S.extra_approval: 1,
    S.out_for_delivery: 2,
    S.arrived: 3,
    S.completed: 4,
    S.settled: 4,
    S.disputed: 3,
}
_LABEL = {
    S.awaiting_payment: "Payment not live yet",
    S.funded: "Finding your agent",
    S.agent_assigned: "Agent heading to shop",
    S.shopping: "Shopping",
    S.extra_approval: "Needs your OK",
    S.out_for_delivery: "On the way",
    S.arrived: "Arrived",
    S.completed: "Delivered",
    S.settled: "Delivered",
    S.disputed: "Problem reported",
    S.cancelled: "Cancelled",
    S.expired: "Expired",
    S.refunded: "Refunded",
}


def status_label(status: OrderStatus) -> str:
    """The customer-facing word for an order's status (tracking page and Your orders)."""
    return _LABEL.get(status, status.value)


# While the order is active the agent can be called and (Phase 4) seen on the map.
ACTIVE = (S.agent_assigned, S.shopping, S.extra_approval, S.out_for_delivery, S.arrived)
LIVE_POSITION = (S.shopping, S.extra_approval, S.out_for_delivery, S.arrived)
_BEFORE_ARRIVAL = (S.funded, S.agent_assigned, S.shopping, S.extra_approval, S.out_for_delivery)


@dataclass(frozen=True)
class AssignedAgent:
    ref: str
    first_name: str
    initials: str
    photo_public_id: str | None
    rating_tenths: int
    vehicle: str


class AssignmentLookup(Protocol):
    """Phase 4: who is on this order, where they are, and the number the dialer needs."""

    async def agent(self, order: Order) -> AssignedAgent | None: ...

    async def position(self, order: Order) -> tuple[float, float, datetime] | None: ...

    async def phone_for_call(self, order: Order) -> str | None: ...


class NoAssignments:
    """Until Phase 4 there are no assigned agents: no card, no position, no calls."""

    async def agent(self, order: Order) -> AssignedAgent | None:
        return None

    async def position(self, order: Order) -> tuple[float, float, datetime] | None:
        return None

    async def phone_for_call(self, order: Order) -> str | None:
        return None


def call_window_open(order: Order, has_agent: bool) -> bool:
    return has_agent and order.status in ACTIVE


async def payload(session: AsyncSession, order: Order, lookup: AssignmentLookup) -> dict[str, Any]:
    views = await load_settings(session)
    items = (
        (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position)))
        .scalars()
        .all()
    )
    states = await item_states(session, order.id)
    pending = (
        await session.execute(
            select(OrderApproval, OrderItem.name)
            .outerjoin(OrderItem, OrderItem.id == OrderApproval.order_item_id)
            .where(OrderApproval.order_id == order.id, OrderApproval.status == "pending")
            .order_by(OrderApproval.created_at)
        )
    ).all()
    agent = await lookup.agent(order)
    start_by = await _start_by(session, order)
    recorded = await _recorded(session, order)
    position = None
    # Bought and waiting for Start delivery: no live map until the agent sets off (decision 10).
    fix = await lookup.position(order) if order.status in LIVE_POSITION and start_by is None else None
    if views.get_bool("features.order_live_gps"):
        position = fix
    now = datetime.now(UTC)
    last_seen = None
    if fix is not None and (now - fix[2]).total_seconds() > views.get_int("tracking.stale_seconds"):
        last_seen = int((now - fix[2]).total_seconds())
    cancel = await cancellation.preview(session, order)
    pin = None
    if order.delivery_point is not None:
        lat, lng = (
            await session.execute(select(func.ST_Y(order.delivery_point), func.ST_X(order.delivery_point)))
        ).one()
        pin = {"lat": float(lat), "lng": float(lng), "landmark": order.landmark, "address_text": order.address_text}
    bought = sum(1 for s in states.values() if s == "bought")
    label = status_label(order.status)
    if order.status == S.awaiting_payment and get_settings().payments_live:
        label = "Waiting for payment"
    if order.status == S.shopping and items:
        label = f"Shopping · {bought} of {len(items)}"
    from app.orders.models import OrderQuote

    quote = await session.get(OrderQuote, order.current_quote_id) if order.current_quote_id else None
    return {
        "code": order.code,
        "status": order.status.value,
        "label": label,
        "steps_done": _STEP.get(order.status, 0),
        "live": order.status in ACTIVE,
        # The quote's estimate only means something until the agent arrives (4B, 0.18).
        "eta_minutes": (quote.summary.get("eta_minutes") if quote and order.status in _BEFORE_ARRIVAL else None),
        "delivered_at": order.completed_at.isoformat() if order.completed_at else None,
        "vehicle": order.vehicle_class,
        "agent": None
        if agent is None
        else {
            "first_name": agent.first_name,
            "initials": agent.initials,
            "rating_tenths": agent.rating_tenths,
            "vehicle": agent.vehicle,
        },
        "shopped_by": await _shopped_by(session, order, agent),
        "start_by": start_by.isoformat() if start_by else None,
        "street": STREET_LINES.get(order.id),  # "Aniekan is on <street>"; memory only
        "agent_position": None
        if position is None
        else {"lat": position[0], "lng": position[1], "at": position[2].isoformat()},
        "delivery": pin,
        "items": [_item(i, states, recorded) for i in items],
        "items_bought": bought,
        "items_total": len(items),
        "held_kobo": await Ledger(session).balance(acct("customer_funds", order.id)),
        "released_kobo": await released_to_agent(session, order.id),
        "total_kobo": order.total_kobo,
        "payment_expires_at": order.payment_expires_at.isoformat() if order.payment_expires_at else None,
        "approvals": [
            {
                "id": str(a.id),
                "kind": a.kind,
                "item": name,
                "delta_kobo": a.delta_kobo,
                "expires_at": a.expires_at.isoformat() if a.expires_at else None,
            }
            for a, name in pending
        ],
        "unread": await chat.unread(session, order.id, "customer"),
        "chat_open": chat.is_open(order),
        "can_call": call_window_open(order, agent is not None),
        "is_sample": order.is_sample,
        "features": {
            k: views.get_bool(f"features.{k}") for k in ("order_live_gps", "order_chat", "order_agent_approvals")
        },
        "delivery_pin": _pin_now(order, fix, pin, now, views),
        "agent_last_seen_s": last_seen,
        "can_cancel": cancel.kind in ("unpaid", "free", "fee"),
        "cancel_kind": cancel.kind,
        **(await _report(session, order, views, now)),
    }


async def _report(session: AsyncSession, order: Order, views: SettingsView, now: datetime) -> dict[str, Any]:
    """Report a problem (4B §3.9): at the gate, or within the window after delivery, once."""
    from app.disputes import service as disputes

    can = disputes.reportable(order, views, now)
    taken = await disputes.latest_for(session, order.id) is not None
    return {
        "can_report": can.stage is not None and not taken,
        "report_until": can.until.isoformat() if can.until and can.stage else None,
        "has_report": taken,
    }


async def _recorded(session: AsyncSession, order: Order) -> dict[Any, tuple[int, int | None]]:
    """What the agent paid per item, once the order is delivered (4B 0.20)."""
    if order.status not in (OrderStatus.completed, OrderStatus.settled):
        return {}
    from app.orders.models import OrderPurchase

    rows = await session.execute(
        select(OrderPurchase.order_item_id, OrderPurchase.price_kobo, OrderPurchase.quantity_milli).where(
            OrderPurchase.order_id == order.id
        )
    )
    return {item_id: (price, qty) for item_id, price, qty in rows.all()}


def _item(item: OrderItem, states: dict[Any, str], recorded: dict[Any, tuple[int, int | None]]) -> dict[str, Any]:
    paid = recorded.get(item.id)
    return {
        "name": item.name,
        "state": states.get(item.id, "waiting"),
        "paid_kobo": paid[0] if paid else None,
        "paid_quantity_milli": paid[1] if paid else None,
        "unit": item.unit,
    }


async def _start_by(session: AsyncSession, order: Order) -> datetime | None:
    """When the bought items wait for the agent's Start delivery (decision 10): its deadline."""
    if order.status != OrderStatus.shopping:
        return None
    from app.orders import legs as order_legs

    legs = await order_legs.for_order(session, order.id)
    return legs[0].start_by if len(legs) == 1 and legs[0].status == "ready" else None


async def _shopped_by(session: AsyncSession, order: Order, agent: Any) -> str | None:
    """After a hand-off the card shows the rider "shopped by {foot agent}" (4B §3.6)."""
    if agent is None or order.agent_id is None or agent.ref == str(order.agent_id):
        return None
    from app.agents.models import Agent

    shopper = await session.get(Agent, order.agent_id)
    return (shopper.first_name or shopper.display_name.split(" ")[0]) if shopper else None


def _pin_now(
    order: Order, fix: tuple[float, float, datetime] | None, spot: dict[str, Any] | None, now: datetime, views: Any
) -> str | None:
    """The PIN shows at the gate (arrived), or once the agent's fresh fix is within
    `delivery.pin_reveal_m` of the pin while on the way. Otherwise "PIN at delivery"."""
    if order.status == S.arrived:
        return delivery_pin.reveal(order)
    if order.status != S.out_for_delivery or fix is None or spot is None:
        return None
    if (now - fix[2]).total_seconds() > views.get_int("delivery.pin_fix_fresh_seconds"):
        return None
    away = great_circle_m(GeoPoint(fix[0], fix[1]), GeoPoint(spot["lat"], spot["lng"]))
    return delivery_pin.reveal(order) if away <= views.get_int("delivery.pin_reveal_m") else None


async def released_to_agent(session: AsyncSession, order_id: Any) -> int:
    """Money sent to the agent for this order, from the ledger (releases less reversals)."""
    stmt = (
        select(func.coalesce(func.sum(LedgerEntry.debit_kobo - LedgerEntry.credit_kobo), 0))
        .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(
            LedgerJournal.order_id == order_id,
            LedgerJournal.kind.in_(("release", "unrelease")),
            LedgerAccount.code.like("agent_float:%"),
        )
    )
    return int((await session.execute(stmt)).scalar_one())


class CallClosed(Exception):
    pass


async def call_target(session: AsyncSession, order: Order, lookup: AssignmentLookup, actor: Actor) -> str:
    """The `tel:` target for Call agent, logged as an order event. Never rendered in the UI."""
    agent = await lookup.agent(order)
    if not call_window_open(order, agent is not None):
        raise CallClosed()
    phone = await lookup.phone_for_call(order)
    if not phone:
        raise CallClosed()
    await record_event(session, order, "call_started", actor, data={"to": "agent"})
    return phone
