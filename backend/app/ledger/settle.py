"""Settled (spec phase-3 §3.5): the order is `completed`, every tranche, refund and fee for it
has posted, and `customer_funds:{order}` is zero. Checked after each money event on the order.

The daily payout moves the agent's wallet, not the order's money, so Settled doesn't wait for
it unless `ledger.settle_waits_for_payout` is on.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.jobs.defer import defer_in_tx
from app.ledger.service import Ledger, acct
from app.orders.models import Order, OrderStatus
from app.orders.state_machine import SYSTEM, OrderEventName, lock_order, transition

log = structlog.get_logger(__name__)

TRY_SETTLE = "ledger.try_settle"


async def request_settle(session: AsyncSession, order_id: uuid.UUID) -> None:
    await defer_in_tx(session, TRY_SETTLE, order_id=str(order_id), queueing_lock=f"settle:{order_id}")


async def blockers(session: AsyncSession, order: Order) -> list[str]:
    """Why the order isn't settled yet (empty when it can settle)."""
    from app.escrow.models import Tranche
    from app.payments.models import Refund, Transfer

    reasons: list[str] = []
    if order.status != OrderStatus.completed:
        reasons.append(f"status is {order.status.value}")
    open_tranches = (
        await session.execute(
            select(Tranche.id).where(
                Tranche.order_id == order.id, Tranche.status.in_(("unlocked", "sending", "failed"))
            )
        )
    ).first()
    if open_tranches is not None:
        reasons.append("a tranche is still being sent")
    open_transfers = (
        await session.execute(
            select(Transfer.id).where(Transfer.order_id == order.id, Transfer.status.in_(("queued", "pending")))
        )
    ).first()
    if open_transfers is not None:
        reasons.append("a transfer is still pending")
    open_refunds = (
        await session.execute(select(Refund.id).where(Refund.order_id == order.id, Refund.status != "processed"))
    ).first()
    if open_refunds is not None:
        reasons.append("a refund is still open")
    ledger = Ledger(session)
    held = await ledger.balance(acct("customer_funds", order.id))
    if held != 0:
        reasons.append(f"customer funds are {held}")
    waits = (await load_settings(session)).get_bool("ledger.settle_waits_for_payout")
    if waits and order.agent_id is not None and await ledger.balance(acct("agent_wallet", order.agent_id)) > 0:
        reasons.append("the agent's payout hasn't gone yet")
    return reasons


async def try_settle(session: AsyncSession, order_id: uuid.UUID) -> bool:
    """Job body. Idempotent: only a completed order with nothing left open moves."""
    order = await lock_order(session, order_id)
    if order.status != OrderStatus.completed:
        return False
    reasons = await blockers(session, order)
    if reasons:
        log.info("not_settled_yet", order=order.code, reasons=reasons)
        return False
    order.settled_at = datetime.now(UTC)
    await transition(session, order.id, OrderEventName.settle, SYSTEM)
    log.info("order_settled", order=order.code)
    return True
