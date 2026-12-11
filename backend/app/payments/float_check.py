"""The float check behind same-day delivery (CLAUDE.md rule 19; spec phase-3 §3.9).

Available = the Paystack balance (GET /balance), read at most once per
`float.balance_cache_seconds`. If Paystack can't be reached, a value no older than
`float.balance_stale_seconds` is used, else 0: fail closed, Book ahead only.

Commitments = item money not yet released on every funded order that isn't completed (except
orders paid but not yet settled whose slot is a later day: their own money arrives first)
+ approved refunds not yet paid + today's payout lines not yet sent.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import PayoutLine
from app.catalog.config_store import load_settings
from app.core.config import get_settings
from app.escrow.models import Tranche
from app.ledger.service import Ledger, acct
from app.orders.float_gate import BalanceGate
from app.orders.models import Order, OrderStatus
from app.orders.slots import LAGOS
from app.payments.gateway import GatewayError
from app.payments.models import Payment
from app.payments.provider import get_gateway

log = structlog.get_logger(__name__)

OPEN_ORDERS = (OrderStatus.funded, OrderStatus.agent_assigned, OrderStatus.shopping, OrderStatus.extra_approval)

_cache: tuple[int, float] | None = None  # (balance kobo, monotonic time read)


def reset_cache() -> None:
    global _cache
    _cache = None


async def available_kobo(session: AsyncSession) -> int:
    return (await _available(session))[0]


async def _available(session: AsyncSession) -> tuple[int, str]:
    """(balance, source): source is `test_mode` (Paystack test keys never get a balance, so
    `float.test_mode_balance_kobo` stands in; 4B 0.10), `paystack`, `cache` or `none`."""
    views = await load_settings(session)
    if get_settings().paystack_test_mode:
        return views.get_int("float.test_mode_balance_kobo"), "test_mode"
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[1] < views.get_int("float.balance_cache_seconds"):
        return _cache[0], "paystack"
    gateway = get_gateway()
    if gateway is None:
        return 0, "none"
    try:
        balance = await gateway.balance()
    except GatewayError:
        if _cache is not None and now - _cache[1] < views.get_int("float.balance_stale_seconds"):
            log.warning("balance_unreachable_using_cache")
            return _cache[0], "cache"
        log.warning("balance_unreachable_failing_closed")
        return 0, "none"
    _cache = (balance, now)
    return balance, "paystack"


async def committed_kobo(session: AsyncSession, now: datetime | None = None) -> int:
    return sum((await commitments(session, now)).values())


async def commitments(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """The money same-day must keep back, by kind (shown in Finance, 4B 0.9)."""
    now = now or datetime.now(UTC)
    today = now.astimezone(LAGOS).date()
    released = (
        select(Tranche.order_id, func.sum(Tranche.amount_kobo).label("out"))
        .where(Tranche.status.in_(("sending", "sent")), Tranche.kind == "planned")
        .group_by(Tranche.order_id)
        .subquery()
    )
    unsettled_later = (
        select(Payment.order_id).where(Payment.status == "success", Payment.settled_at.is_(None)).subquery()
    )
    stmt = (
        select(func.coalesce(func.sum(Order.basket_kobo - func.coalesce(released.c.out, 0)), 0))
        .outerjoin(released, released.c.order_id == Order.id)
        .where(Order.status.in_(OPEN_ORDERS))
        .where(
            ~(
                (Order.slot_date.is_not(None))
                & (Order.slot_date > today)
                & Order.id.in_(select(unsettled_later.c.order_id))
            )
        )
    )
    tranches = int((await session.execute(stmt)).scalar_one())
    extras = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(Tranche.amount_kobo), 0)).where(
                    Tranche.kind == "extra", Tranche.status == "planned"
                )
            )
        ).scalar_one()
    )
    refunds = max(await Ledger(session).balance(acct("refunds_payable")), 0)
    payouts = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(PayoutLine.net_kobo), 0)).where(PayoutLine.status == "planned")
            )
        ).scalar_one()
    )
    return {"tranches": tranches + extras, "refunds": refunds, "payouts": payouts}


async def gate_status(session: AsyncSession, now: datetime | None = None) -> dict[str, Any]:
    """Why ordering for today is open or closed, for Finance (4B 0.9)."""
    from app.orders.slots import now_open

    now = now or datetime.now(UTC)
    views = await load_settings(session)
    available, source = await _available(session)
    parts = await commitments(session, now)
    margin = views.get_int("float.safety_margin_kobo")
    float_ok = sum(parts.values()) <= available - margin
    hours_ok = now_open(now, views)
    enabled = views.get_bool("orders.same_day_enabled")
    if not enabled:
        reason = "Same-day is switched off (orders.same_day_enabled)."
    elif not float_ok:
        reason = "Not enough money in the float: commitments exceed the balance minus the safety margin."
    elif not hours_ok:
        reason = "Outside the hours for ordering today (orders.now_hours)."
    else:
        reason = "Open."
    return {
        "open": enabled and float_ok and hours_ok,
        "reason": reason,
        "available_kobo": available,
        "balance_source": source,
        "safety_margin_kobo": margin,
        "committed": parts,
        "committed_kobo": sum(parts.values()),
        "headroom_kobo": available - margin - sum(parts.values()),
        "now_hours": views.get("orders.now_hours"),
        "same_day_enabled": enabled,
    }


async def balance_gate(session: AsyncSession) -> BalanceGate:
    views = await load_settings(session)
    return BalanceGate(
        available_kobo=await available_kobo(session),
        committed_kobo=await committed_kobo(session),
        safety_margin_kobo=views.get_int("float.safety_margin_kobo"),
    )
