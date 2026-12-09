"""Agents shop wherever the price is right (Phase 2.1 rules): approvals with an automatic
tolerance, expiry skips the item, leaving the area needs approval, and fraud flags."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import default_settings, load_settings
from app.catalog.maps import GeoPoint
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.chat.models import OrderMessage
from app.core.config import get_settings
from app.orders.models import Order, OrderApproval, OrderEvent, OrderFlag, OrderItem
from app.orders.purchases import (
    Fix,
    PurchaseRejected,
    Purchases,
    auto_approvable,
    auto_tolerance_kobo,
    item_states,
    too_fast,
)
from app.orders.service import OrderService
from app.orders.state_machine import Actor

SETTINGS = default_settings()
AGENT = Actor("agent", "sample-aniekan")
CUSTOMER = Actor("customer", "c1")
# Tomorrow 10:00 UTC: after the seeded fee rules take effect (seeded at now()) whenever CI runs.
NOW = (datetime.now(UTC) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Blue gate"}


# ---- pure ----


@pytest.mark.parametrize(
    ("quoted", "delta", "ok"),
    [
        (200_000, 10_000, True),  # 5% of ₦2,000 = ₦100: exactly at the limit
        (200_000, 10_100, False),
        (200_000, -10_000, True),  # cheaper by the same amount
        (1_000_000, 20_000, True),  # 5% would be ₦500, the ₦200 cap wins
        (1_000_000, 20_100, False),
        (0, 1, False),
    ],
)
def test_auto_tolerance_is_the_smaller_of_five_percent_and_200_naira(quoted: int, delta: int, ok: bool) -> None:
    assert auto_approvable(delta, quoted, SETTINGS) is ok
    assert auto_tolerance_kobo(1_000_000, SETTINGS) == 20_000


@pytest.mark.parametrize(
    ("price", "qty_milli", "asks"),
    [
        (500, 3_000_000, "Check this: ₦5 for 3,000 cup for Rice, foreign?"),  # RN-1009: price and quantity swapped
        (300_000, 5_000, None),  # ₦3,000 for 5 cups at ₦600 a cup
        (300_000, None, None),  # no quantity: the total is checked against the limit
        (50_000, None, "Check this: ₦500 for Rice, foreign?"),  # under 25% of the ₦3,000 limit
        (300_000, 200_000, "Check this: ₦3,000 for 200 cup for Rice, foreign?"),  # ₦15 a cup
        (1_000_000, 4_000, "Check this: ₦10,000 for 4 cup for Rice, foreign?"),  # ₦2,500 a cup: over 400%
        (1_200_000, 30_000, "Check this: ₦12,000 for 30 cup for Rice, foreign?"),  # 6 × what the limit buys
    ],
)
def test_a_mistyped_purchase_asks_the_agent_to_check(price: int, qty_milli: int | None, asks: str | None) -> None:
    from app.orders.models import OrderItem
    from app.orders.purchases import implausible

    rice = OrderItem(name="Rice, foreign", kind="A", cap_kobo=300_000, unit="cup", unit_price_kobo=60_000)
    assert implausible(rice, price, qty_milli, SETTINGS) == asks


def _fix(seconds: int, lat: float, accuracy: int | None = 10) -> Fix:
    return Fix(NOW + timedelta(seconds=seconds), GeoPoint(lat, 7.92), accuracy)


@pytest.mark.parametrize(
    ("vehicle", "metres_per_minute", "flagged"),
    [
        ("walker", 240, False),  # 14.4 km/h
        ("walker", 260, True),  # 15.6 km/h
        ("bicycle", 490, False),  # 29.4 km/h
        ("bicycle", 510, True),
        ("motorbike", 1_150, False),  # 69 km/h
        ("motorbike", 1_190, True),
    ],
)
def test_speed_limit_per_vehicle(vehicle: str, metres_per_minute: int, flagged: bool) -> None:
    a = _fix(0, 5.0)
    b = _fix(60, 5.0 + metres_per_minute / 111_195)
    assert (too_fast(a, b, vehicle, SETTINGS) is not None) is flagged


def test_fixes_less_accurate_than_50_m_are_ignored() -> None:
    a = _fix(0, 5.0, accuracy=51)
    b = _fix(10, 5.1)
    assert too_fast(a, b, "walker", SETTINGS) is None
    assert too_fast(_fix(0, 5.0, accuracy=None), b, "walker", SETTINGS) is None
    assert too_fast(_fix(0, 5.0, accuracy=50), b, "walker", SETTINGS) is not None


# ---- database ----


async def _matched_order(session: AsyncSession) -> tuple[Order, list[OrderItem]]:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()
    index = await get_index(session, await load_settings(session))
    svc = OrderService(session, clock=lambda: NOW)
    details = {
        "delivery": PIN,
        "items": [
            {"text": "garri 2 paint", "item_id": str(index.by_slug["garri-white"].id), "quantity_milli": 2000},
            {"text": "tomatoes", "cap_kobo": 200_000},
            {"text": "pepper", "cap_kobo": 1_000_000},
        ],
        "slot": "morning",
    }
    result = await svc.create("market", details, "web", CUSTOMER)
    await svc.select(result.order.id, CUSTOMER, vehicle="bicycle")
    await svc.select(result.order.id, CUSTOMER, agent_ref="best_match")
    await session.commit()
    items = list(
        (
            await session.execute(
                select(OrderItem).where(OrderItem.order_id == result.order.id).order_by(OrderItem.position)
            )
        )
        .scalars()
        .all()
    )
    return result.order, items


async def test_agent_pick_sets_the_internal_shopping_area(session: AsyncSession) -> None:
    order, _ = await _matched_order(session)
    await session.refresh(order)
    assert order.area_market_id is not None
    assert order.area_radius_m == 1_000
    assert order.matched_point is not None
    events = [e.event for e in (await session.execute(select(OrderEvent))).scalars()]
    assert "area_set" in events


async def test_small_difference_is_approved_automatically_with_a_chat_notice(session: AsyncSession) -> None:
    order, items = await _matched_order(session)
    tomatoes = items[1]  # ₦2,000: tolerance ₦100
    approval = await Purchases(session, now=NOW).request(
        order.id, "price_over", AGENT, item_id=tomatoes.id, delta_kobo=10_000
    )
    await session.commit()
    assert approval.status == "auto_approved"
    notices = (await session.execute(select(OrderMessage).where(OrderMessage.kind == "notice"))).scalars().all()
    assert len(notices) == 1
    assert "Approved automatically" in (notices[0].body or "")
    assert (await item_states(session, order.id))[tomatoes.id] == "auto_approved"


async def test_larger_difference_asks_and_the_customer_decides(session: AsyncSession) -> None:
    order, items = await _matched_order(session)
    purchases = Purchases(session, now=NOW)
    approval = await purchases.request(order.id, "price_over", AGENT, item_id=items[1].id, delta_kobo=30_000)
    await session.commit()
    assert approval.status == "pending"
    assert approval.expires_at == NOW + timedelta(minutes=10)
    cards = (await session.execute(select(OrderMessage).where(OrderMessage.kind == "approval"))).scalars().all()
    assert [c.approval_id for c in cards] == [approval.id]
    assert (await item_states(session, order.id))[items[1].id] == "needs_ok"

    # Buying before the OK is refused.
    with pytest.raises(PurchaseRejected) as err:
        await purchases.record(order.id, items[1].id, AGENT, price_kobo=230_000, vehicle="bicycle",
                               fix=Fix(NOW, GeoPoint(5.0300, 7.9235), 10))  # fmt: skip
    assert err.value.code == "needs_approval"

    decided = await purchases.decide(order.id, approval.id, True, CUSTOMER)
    await session.commit()
    assert decided.status == "approved"
    bought = await purchases.record(order.id, items[1].id, AGENT, price_kobo=230_000, vehicle="bicycle",
                                    fix=Fix(NOW, GeoPoint(5.0300, 7.9235), 10), approval_id=approval.id)  # fmt: skip
    await session.commit()
    assert bought.price_kobo == 230_000
    with pytest.raises(PurchaseRejected) as err:
        await purchases.decide(order.id, approval.id, False, CUSTOMER)
    assert err.value.code == "already_decided"


async def test_unanswered_approval_expires_the_item_is_skipped_and_never_bought(session: AsyncSession) -> None:
    order, items = await _matched_order(session)
    await Purchases(session, now=NOW).request(order.id, "price_over", AGENT, item_id=items[1].id, delta_kobo=30_000)
    await session.commit()
    assert await Purchases(session, now=NOW + timedelta(minutes=9)).expire_due() == 0
    later = Purchases(session, now=NOW + timedelta(minutes=10, seconds=1))
    assert await later.expire_due() == 1
    await session.commit()
    (approval,) = (await session.execute(select(OrderApproval))).scalars().all()
    assert approval.status == "expired"
    assert (await item_states(session, order.id))[items[1].id] == "skipped"
    events = [e.event for e in (await session.execute(select(OrderEvent).order_by(OrderEvent.created_at))).scalars()]
    assert {"approval_expired", "item_skipped"} <= set(events)
    notice = (await session.execute(select(OrderMessage).where(OrderMessage.kind == "notice"))).scalars().one()
    assert "stays held for your refund" in (notice.body or "")
    with pytest.raises(PurchaseRejected) as err:
        await later.record(order.id, items[1].id, AGENT, price_kobo=150_000, vehicle="bicycle",
                           fix=Fix(NOW, GeoPoint(5.0300, 7.9235), 10))  # fmt: skip
    assert err.value.code == "skipped"
    assert await later.expire_due() == 0  # idempotent


async def test_leaving_the_area_needs_approval_and_raises_a_flag(session: AsyncSession) -> None:
    order, items = await _matched_order(session)
    purchases = Purchases(session, now=NOW)
    far = GeoPoint(5.0700, 7.9700)  # well outside the 1 km shopping area, still in Uyo
    with pytest.raises(PurchaseRejected) as err:
        await purchases.record(
            order.id, items[1].id, AGENT, price_kobo=150_000, vehicle="bicycle", fix=Fix(NOW, far, 10)
        )
    assert err.value.code == "outside_area"
    await session.commit()
    assert [f.kind for f in (await session.execute(select(OrderFlag))).scalars()] == ["outside_area_unapproved"]

    leave = await purchases.request(order.id, "leave_area", AGENT, delta_kobo=20_000, payload={"item": "Tomatoes"})
    assert leave.status == "pending"  # never automatic
    await purchases.decide(order.id, leave.id, True, CUSTOMER)
    bought = await purchases.record(
        order.id, items[1].id, AGENT, price_kobo=150_000, vehicle="bicycle", fix=Fix(NOW, far, 10)
    )
    assert bought.place_kind == "shop"


async def test_purchase_inside_a_market_is_tagged_and_fast_moves_are_flagged(session: AsyncSession) -> None:
    order, items = await _matched_order(session)
    await session.refresh(order)
    purchases = Purchases(session, now=NOW)
    akpan = GeoPoint(5.0285, 7.9225)
    first = await purchases.record(
        order.id, items[1].id, AGENT, price_kobo=150_000, vehicle="bicycle", fix=Fix(NOW, akpan, 8)
    )
    assert first.place_kind == "market"
    assert first.market_id is not None
    # 800 m in 30 s on a bicycle is 96 km/h: flagged, not blocked.
    hop = GeoPoint(5.0285 + 800 / 111_195, 7.9225)
    second = await purchases.record(order.id, items[2].id, AGENT, price_kobo=900_000, vehicle="bicycle",
                                    fix=Fix(NOW + timedelta(seconds=30), hop, 8))  # fmt: skip
    await session.commit()
    assert second.id is not None
    flags = [(f.kind, f.evidence["vehicle"]) for f in (await session.execute(select(OrderFlag))).scalars()]
    assert flags == [("impossible_speed", "bicycle")]


async def test_unknown_approval_and_item_are_refused(session: AsyncSession) -> None:
    order, _ = await _matched_order(session)
    purchases = Purchases(session, now=NOW)
    with pytest.raises(PurchaseRejected) as err:
        await purchases.decide(order.id, uuid.uuid4(), True, CUSTOMER)
    assert err.value.code == "not_found"
    with pytest.raises(PurchaseRejected) as err:
        await purchases.record(
            order.id, uuid.uuid4(), AGENT, price_kobo=1, vehicle="walker", fix=Fix(NOW, GeoPoint(5.03, 7.92), 5)
        )
    assert err.value.code == "unknown_item"
