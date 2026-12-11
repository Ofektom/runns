"""The only way `orders.status` changes (CLAUDE.md rule 6).

`transition()` locks the order row (SELECT ... FOR UPDATE), checks the edge against the
table below, sets the status, writes an `order_events` row and runs side effects
(transition listeners, deferred jobs) in the caller's transaction, so all of it commits
or none of it does.

Edges of the system-design §5 diagram that later phases build are declared in
`LATER_EDGES` and refused with a clear error, so a later phase only moves rows across.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.defer import defer_in_tx
from app.orders.models import Order, OrderEvent, OrderStatus

log = structlog.get_logger(__name__)

S = OrderStatus


class OrderEventName(enum.StrEnum):
    quote = "quote"
    requote = "requote"
    confirm = "confirm"
    cancel = "cancel"
    expire = "expire"
    # Phase 3 and 4
    pay = "pay"
    refund = "refund"
    assign = "assign"
    unassign = "unassign"  # Phase 4A: the agent went silent before shopping; offer it again
    start_shopping = "start_shopping"
    need_approval = "need_approval"
    approve = "approve"
    dispatch = "dispatch"
    arrive = "arrive"
    complete = "complete"
    dispute = "dispute"
    resolve = "resolve"
    settle = "settle"


E = OrderEventName

# (from, event) -> to.
TRANSITIONS: dict[tuple[OrderStatus, OrderEventName], OrderStatus] = {
    # Phase 2: ordering
    (S.draft, E.quote): S.quoted,
    (S.quoted, E.requote): S.quoted,
    (S.quoted, E.confirm): S.awaiting_payment,
    (S.draft, E.cancel): S.cancelled,
    (S.quoted, E.cancel): S.cancelled,
    (S.awaiting_payment, E.cancel): S.cancelled,
    (S.quoted, E.expire): S.expired,
    (S.awaiting_payment, E.expire): S.expired,
    # Phase 3: money. Only the apply-charge job pays; refund only while no tranche was sent.
    (S.awaiting_payment, E.pay): S.funded,
    (S.funded, E.refund): S.refunded,
    (S.agent_assigned, E.refund): S.refunded,
    (S.completed, E.settle): S.settled,
    # Opened early in Phase 3 for domain calls (escrow, completion); Phase 4 adds the agent API.
    (S.funded, E.assign): S.agent_assigned,
    (S.agent_assigned, E.unassign): S.funded,
    (S.agent_assigned, E.start_shopping): S.shopping,
    (S.shopping, E.need_approval): S.extra_approval,
    (S.extra_approval, E.approve): S.shopping,
    (S.shopping, E.dispatch): S.out_for_delivery,
    (S.out_for_delivery, E.arrive): S.arrived,
    (S.arrived, E.complete): S.completed,
    # Phase 4B §3.9: a problem reported at the gate; deciding it completes the order.
    (S.arrived, E.dispute): S.disputed,
    (S.disputed, E.resolve): S.completed,
}

# (from, event) -> (to, phase). Declared now, refused until that phase moves them above.
LATER_EDGES: dict[tuple[OrderStatus, OrderEventName], tuple[OrderStatus, int]] = {}


class TransitionError(Exception):
    def __init__(self, code: str, message: str, *, current: OrderStatus | None = None) -> None:
        super().__init__(message)
        self.code = code  # not_found | not_allowed | not_yet
        self.current = current


@dataclass(frozen=True)
class Actor:
    type: str  # customer | system | admin | agent
    id: str | None = None


SYSTEM = Actor("system")


@dataclass(frozen=True)
class DeferredJob:
    task_name: str
    kwargs: dict[str, Any] = field(default_factory=dict)
    scheduled_at: datetime | None = None
    queueing_lock: str | None = None


@dataclass(frozen=True)
class TransitionInfo:
    order: Order
    from_status: OrderStatus
    to_status: OrderStatus
    event: OrderEventName
    actor: Actor
    data: dict[str, Any]


# Listeners run inside the transition's transaction (the outbox seam: channels register
# here to queue messages; domain code never imports a channel).
Listener = Callable[[AsyncSession, TransitionInfo], Awaitable[None]]
_listeners: list[Listener] = []


def on_transition(listener: Listener) -> Listener:
    if listener not in _listeners:
        _listeners.append(listener)
    return listener


def remove_listener(listener: Listener) -> None:
    if listener in _listeners:
        _listeners.remove(listener)


async def lock_order(session: AsyncSession, order_id: uuid.UUID) -> Order:
    """Lock the row and reload it. Pending changes are flushed first so the reload keeps them."""
    await session.flush()
    order = (
        await session.execute(
            select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if order is None:
        raise TransitionError("not_found", f"order {order_id} not found")
    return order


def target(current: OrderStatus, event: OrderEventName) -> OrderStatus:
    to = TRANSITIONS.get((current, event))
    if to is not None:
        return to
    later = LATER_EDGES.get((current, event))
    if later is not None:
        raise TransitionError("not_yet", f"{event} from {current} arrives in Phase {later[1]}", current=current)
    raise TransitionError("not_allowed", f"cannot {event} an order that is {current}", current=current)


async def transition(
    session: AsyncSession,
    order_id: uuid.UUID,
    event: OrderEventName,
    actor: Actor,
    *,
    data: dict[str, Any] | None = None,
    jobs: tuple[DeferredJob, ...] = (),
) -> Order:
    """Move one order along one edge. The caller owns the transaction and commits it."""
    order = await lock_order(session, order_id)
    current = order.status
    to = target(current, event)
    payload = data or {}
    order.status = to
    session.add(
        OrderEvent(
            order_id=order.id,
            from_status=current,
            to_status=to,
            event=event.value,
            actor_type=actor.type,
            actor_id=actor.id,
            data=payload,
        )
    )
    for job in jobs:
        await defer_in_tx(
            session, job.task_name, scheduled_at=job.scheduled_at, queueing_lock=job.queueing_lock, **job.kwargs
        )
    from app.orders import legs

    await legs.follow(session, order)
    info = TransitionInfo(order, current, to, event, actor, payload)
    for listener in list(_listeners):
        await listener(session, info)
    await session.flush()
    log.info("order_transition", order=order.code, order_event=event.value, from_status=current.value, to=to.value)
    return order


async def record_event(
    session: AsyncSession, order: Order, event: str, actor: Actor, *, data: dict[str, Any] | None = None
) -> None:
    """An order event that doesn't move the status (area_set, call_started, approval_decided...).

    The caller must hold the order's row lock when the event comes with a change to the order.
    """
    session.add(
        OrderEvent(
            order_id=order.id,
            from_status=order.status,
            to_status=order.status,
            event=event,
            actor_type=actor.type,
            actor_id=actor.id,
            data=data or {},
        )
    )
