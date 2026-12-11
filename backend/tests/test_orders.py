"""Ordering core: OrderService, the state machine, quote versions, timers and tokens."""

from __future__ import annotations

import ast
import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.customers.models import Customer
from app.dispatch.matching import Candidate
from app.jobs import tasks
from app.orders import service as service_module
from app.orders.models import Order, OrderEvent, OrderItem, OrderLeg, OrderQuote, OrderStatus
from app.orders.service import OrderError, OrderService
from app.orders.state_machine import (
    LATER_EDGES,
    SYSTEM,
    TRANSITIONS,
    Actor,
    OrderEventName,
    TransitionError,
    TransitionInfo,
    on_transition,
    remove_listener,
    transition,
)
from app.orders.supply import SupplyResult
from tests.conftest import db_exec

CUSTOMER = Actor("customer")
# Tomorrow 10:00 UTC (11:00 in Lagos, before the 21:00 cutoff): always after the seeded fee
# rules take effect, whatever time the suite runs.
NOW = (datetime.now(UTC) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Near the church"}


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


def _clock(at: datetime) -> Callable[[], datetime]:
    return lambda: at


async def _item_id(session: AsyncSession, slug: str) -> str:
    index = await get_index(session, await load_settings(session))
    return str(index.by_slug[slug].id)


async def _details(session: AsyncSession, **overrides: Any) -> dict[str, Any]:
    details: dict[str, Any] = {
        "delivery": PIN,
        "items": [
            {"text": "garri 2 paint", "item_id": await _item_id(session, "garri-white"), "quantity_milli": 2_000},
            {"text": "ugwu 1000", "cap_kobo": 100_000},
            {"text": "tomatoes 2000", "cap_kobo": 200_000},
        ],
        "slot": "morning",
    }
    return {**details, **overrides}


async def _customer(session: AsyncSession, phone: str = "+2348030000001") -> uuid.UUID:
    customer = Customer(phone_e164=phone, first_channel="web")
    session.add(customer)
    await session.flush()
    return customer.id


async def _quoted(session: AsyncSession, at: datetime = NOW, **overrides: Any) -> service_module.QuoteResult:
    svc = OrderService(session, clock=_clock(at))
    result = await svc.create("market", await _details(session, **overrides), "web", CUSTOMER)
    await session.commit()
    return result


def _jobs(task: str) -> list[tuple[Any, ...]]:
    return db_exec("SELECT args, scheduled_at FROM procrastinate_jobs WHERE task_name = %s ORDER BY id", task)


# ---- create and quote ----


def _road_north(road_km: float) -> GeoPoint:
    """A spot due north of PIN, `road_km` by road (straight line × 1.3)."""
    return GeoPoint(PIN["lat"] + road_km * 1000 / 1.3 / 111_195, PIN["lng"])


class _Agents:
    """A directory with exactly these agents: {vehicle: [(ref, road km north of the pin)]}."""

    def __init__(self, where: dict[str, list[tuple[str, float]]]) -> None:
        self.where = where

    async def candidates(self, pin: GeoPoint, vehicle: str, basket_kobo: int = 0) -> list[Candidate]:
        return [
            Candidate(ref, ref.title(), ref[:2].upper(), None, 47, 10, None, _road_north(km))
            for ref, km in self.where.get(vehicle, [])
        ]


async def test_a_far_walker_needs_the_customers_ok_and_only_when_nobody_else_is_free(session: AsyncSession) -> None:
    """4B §3.17: walker 5 km; 5–10 km only with no walker within 5 km, no bicycle or motorbike
    free, and the customer's OK; never beyond 10 km."""
    created = await _quoted(session)
    lone = OrderService(session, clock=_clock(NOW), agents=_Agents({"walker": [("far", 7), ("too-far", 10.5)]}))
    await lone.select(created.order.id, CUSTOMER, vehicle="walker")
    match = await lone.match(created.order.id, "walker")
    assert match.far
    assert [a.ref for a in match.agents] == ["far"]  # never beyond 10 km
    assert await lone.rank_for(created.order, "walker") == []  # dispatch skips them until the OK
    with pytest.raises(OrderError) as err:
        await lone.select(created.order.id, CUSTOMER, agent_ref="best_match")
    assert err.value.code == "far_agent"
    order = await lone.select(created.order.id, CUSTOMER, agent_ref="best_match", far_ok=True)
    assert order.agent_preference == {"kind": "best_match", "ref": "far", "far_ok": True}
    assert [m.candidate.ref for m in await lone.rank_for(order, "walker")] == ["far"]
    events = [e.event for e in (await session.execute(select(OrderEvent))).scalars()]
    assert "far_agent_agreed" in events

    # A free bicycle or motorbike within its own limit, or a walker within 5 km: no stretch.
    for others in ({"bicycle": [("bike", 9)]}, {"motorbike": [("moto", 20)]}, {"walker": [("near", 4)]}):
        svc = OrderService(session, clock=_clock(NOW), agents=_Agents({"walker": [("far", 7)], **others}))
        refs = [a.ref for a in (await svc.match(created.order.id, "walker")).agents]
        assert "far" not in refs, others


async def test_create_quotes_a_market_order(session: AsyncSession) -> None:
    result = await _quoted(session)
    order, quote = result.order, result.quote
    assert order.status == OrderStatus.quoted
    assert order.code.startswith("RN-")
    assert (order.quote_version, order.current_quote_id) == (1, quote.id)
    assert order.slot_key == "morning"
    assert order.slot_date == (NOW + timedelta(days=1)).date()
    assert order.zone_id is not None
    assert order.market_choice is None  # no place named: Uyo-wide prices, flat fee (4B §3.17)
    assert order.is_sample
    # The Uyo-wide median (₦3,000):
    # garri 2 × ₦3,000 × 1.1 = ₦6,600; + ₦1,000 + ₦2,000
    assert order.basket_kobo == 660_000 + 100_000 + 200_000
    assert quote.summary["price_basis"] == ["uyo", None, None]
    assert [o["vehicle"] for o in quote.options] == ["bicycle", "walker", "motorbike"]
    assert sum(o["best"] for o in quote.options) == 1
    for option in quote.options:
        assert option["total_kobo"] == order.basket_kobo + option["fees_kobo"]
        assert 19_000 <= option["costs"]["profit"] <= 21_000
    assert quote.summary["blockers"] == []
    assert quote.fee_rule_versions["delivery_fee.bicycle"] == 1
    items = (await session.execute(select(OrderItem).order_by(OrderItem.position))).scalars().all()
    assert [(i.kind, i.est_kobo, i.cap_kobo) for i in items] == [
        ("B", 660_000, None),
        ("A", None, 100_000),
        ("A", None, 200_000),
    ]
    events = (await session.execute(select(OrderEvent))).scalars().all()
    assert [(e.from_status, e.to_status, e.event) for e in events] == [(OrderStatus.draft, OrderStatus.quoted, "quote")]
    ((args, scheduled_at),) = _jobs(tasks.EXPIRE_QUOTE)
    assert args == {"order_id": str(order.id), "version": 1}
    assert scheduled_at == NOW + timedelta(minutes=30)


async def test_tokens_resolve_to_the_order_and_quote(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW))
    assert result.draft_token
    found = await svc.by_token(result.draft_token, "draft")
    assert found is not None
    assert found.id == result.order.id
    assert await svc.by_token(result.draft_token, "order") is None
    assert await svc.by_token("not-a-token") is None
    stored = db_exec("SELECT token_hash FROM order_access_tokens")
    assert result.draft_token not in str(stored)  # only hashes are stored
    quote = await svc.quote_by_token(result.quote_token)
    assert quote is not None
    assert quote.id == result.quote.id
    later = OrderService(session, clock=_clock(NOW + timedelta(minutes=31)))
    assert await later.quote_by_token(result.quote_token) is None


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"delivery": {"lat": 6.45, "lng": 3.39}}, "outside_zone"),  # Lagos
        ({"slot": "midnight"}, "unknown_slot"),
        ({"items": [{"text": "x", "cap_kobo": -5}]}, "invalid_details"),
        ({"buy_from": {"label": "x", "lat": 5.03, "lng": 7.92}}, "invalid_details"),  # label too short
    ],
)
async def test_create_refuses_bad_input(session: AsyncSession, overrides: dict[str, Any], code: str) -> None:
    svc = OrderService(session, clock=_clock(NOW))
    details = await _details(session, **overrides)
    with pytest.raises(OrderError) as err:
        await svc.create("market", details, "web", CUSTOMER)
    assert err.value.code == code


async def test_disabled_run_type_is_refused(session: AsyncSession) -> None:
    with pytest.raises(OrderError) as err:
        await OrderService(session).create("courier", {}, "web", CUSTOMER)
    assert err.value.code == "run_type_unavailable"


async def test_whatsapp_prices_differ_from_web(session: AsyncSession) -> None:
    svc = OrderService(session, clock=_clock(NOW))
    details = await _details(session)
    web = await svc.create("market", details, "web", CUSTOMER)
    wa = await svc.create("market", details, "whatsapp", CUSTOMER)
    assert web.quote.options[0]["costs"]["comms"] == 5_800
    assert wa.quote.options[0]["costs"]["comms"] == 8_400


async def test_after_the_cutoff_delivery_is_the_day_after_tomorrow(session: AsyncSession) -> None:
    late = NOW.replace(hour=20, minute=30)  # 21:30 in Lagos
    result = await _quoted(session, at=late)
    assert result.order.slot_date == (NOW + timedelta(days=2)).date()


async def test_unpriced_item_and_small_basket_are_blockers(session: AsyncSession) -> None:
    result = await _quoted(session, items=[{"text": "stockfish head"}, {"text": "ugwu", "cap_kobo": 100_000}])
    assert set(result.quote.summary["blockers"]) == {"unpriced_items", "min_basket"}
    svc = OrderService(session, clock=_clock(NOW))
    await svc.select(result.order.id, CUSTOMER, vehicle="bicycle")
    with pytest.raises(OrderError) as err:
        await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session))
    assert err.value.code == "blocked"
    assert set(err.value.extra["blockers"]) == {"unpriced_items", "min_basket"}


# ---- requote and selection ----


async def test_update_requotes_and_keeps_a_still_offered_vehicle(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW + timedelta(minutes=5)))
    order = await svc.select(result.order.id, CUSTOMER, vehicle="motorbike")
    assert order.total_kobo == result.quote.options[2]["total_kobo"]
    details = await _details(session, items=[{"text": "ugwu", "cap_kobo": 900_000}])
    second = await svc.update(result.order.id, CUSTOMER, details=details)
    await session.commit()
    assert (second.order.quote_version, second.quote.version) == (2, 2)
    assert second.order.vehicle_class == "motorbike"
    assert second.quote.selected_option == "motorbike"
    assert second.order.basket_kobo == 900_000
    assert second.order.total_kobo == next(o for o in second.quote.options if o["vehicle"] == "motorbike")["total_kobo"]
    items = (await session.execute(select(OrderItem))).scalars().all()
    assert [i.name for i in items] == ["ugwu"]
    events = (await session.execute(select(OrderEvent.event).order_by(OrderEvent.created_at))).scalars().all()
    assert list(events) == ["quote", "requote"]
    assert [a["version"] for a, _ in _jobs(tasks.EXPIRE_QUOTE)] == [1, 2]


async def test_select_rejects_unknown_options_and_agents(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW))
    with pytest.raises(OrderError) as err:
        await svc.select(result.order.id, CUSTOMER, agent_ref="sample-idara")
    assert err.value.code == "no_option"
    with pytest.raises(OrderError) as err:
        await svc.select(result.order.id, CUSTOMER, vehicle="helicopter")
    assert err.value.code == "unknown_option"
    match = await svc.match(result.order.id, "bicycle")
    assert match.best is not None
    assert match.count == 4  # the sample agents who ride bicycles, all within 6 km
    assert all(c.is_sample for c in match.agents)
    assert not any(hasattr(c, "phone") or hasattr(c, "market") for c in match.agents)
    order = await svc.select(result.order.id, CUSTOMER, vehicle="bicycle", agent_ref="sample-mfon")
    assert order.agent_preference == {"kind": "agent", "ref": "sample-mfon", "fallback": "best_match"}
    with pytest.raises(OrderError) as err:
        await svc.select(result.order.id, CUSTOMER, agent_ref="sample-idara")  # a walker, not on a bicycle
    assert err.value.code == "unknown_agent"
    order = await svc.select(result.order.id, CUSTOMER, agent_ref="best_match")
    assert order.agent_preference == {"kind": "best_match", "ref": match.best.ref}


# ---- confirm ----


async def test_confirm_reaches_awaiting_payment(session: AsyncSession) -> None:
    result = await _quoted(session)
    customer_id = await _customer(session)
    svc = OrderService(session, clock=_clock(NOW + timedelta(minutes=10)))
    confirmed = await svc.confirm(result.order.id, CUSTOMER, customer_id=customer_id, vehicle="walker")
    await session.commit()
    order = confirmed.order
    assert confirmed.outcome == "confirmed"
    assert order.status == OrderStatus.awaiting_payment
    assert order.customer_id == customer_id
    assert order.payment_expires_at == NOW + timedelta(minutes=40)
    legs = (await session.execute(select(OrderLeg).order_by(OrderLeg.seq))).scalars().all()
    assert [(leg.kind, leg.vehicle_class) for leg in legs] == [("shop_deliver", "walker")]  # split at dispatch (4B)
    assert confirmed.order_token
    by_token = await svc.by_token(confirmed.order_token, "order")
    assert by_token is not None
    ((args, scheduled_at),) = _jobs(tasks.EXPIRE_PAYMENT)
    assert args == {"order_id": str(order.id)}
    assert scheduled_at == order.payment_expires_at
    payment = await svc.start_payment(order.id)
    assert (payment.status, payment.message) == ("not_live", "Payment is not live yet. We'll message you when it is.")
    view = await svc.public_view(order.id)
    assert view["status"] == "awaiting_payment"
    assert "costs" not in view["quote"]["options"][0]
    assert "phone" not in str(view)


async def test_confirm_needs_an_option(session: AsyncSession) -> None:
    result = await _quoted(session)
    with pytest.raises(OrderError) as err:
        await OrderService(session, clock=_clock(NOW)).confirm(
            result.order.id, CUSTOMER, customer_id=await _customer(session)
        )
    assert err.value.code == "no_option"


async def test_confirm_on_an_expired_quote_returns_a_refreshed_quote(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW + timedelta(minutes=31)))
    outcome = await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    await session.commit()
    assert outcome.outcome == "refreshed"
    assert outcome.refreshed is not None
    assert outcome.refreshed.quote.version == 2
    assert outcome.order.status == OrderStatus.quoted
    assert outcome.order.vehicle_class == "bicycle"  # still offered, so kept
    assert outcome.order_token is None


async def test_confirm_when_no_agent_is_available(session: AsyncSession) -> None:
    class NoSupply:
        async def check(self, order: Order) -> SupplyResult:
            return SupplyResult(available=False, reason="no_agents")

    result = await _quoted(session)
    svc = OrderService(session, supply=NoSupply(), clock=_clock(NOW))
    outcome = await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    assert (outcome.outcome, outcome.reason, outcome.order.status) == ("unavailable", "no_agents", OrderStatus.quoted)


async def test_two_confirms_on_one_order_one_wins() -> None:
    maker = get_sessionmaker()
    async with maker() as s:
        result = await _quoted(s)
        await OrderService(s, clock=_clock(NOW)).select(result.order.id, CUSTOMER, vehicle="bicycle")
        customer_id = await _customer(s)
        await s.commit()

    async def attempt() -> str:
        async with maker() as s:
            try:
                await OrderService(s, clock=_clock(NOW)).confirm(result.order.id, CUSTOMER, customer_id=customer_id)
                await asyncio.sleep(0.05)  # hold the row lock a moment
                await s.commit()
                return "confirmed"
            except OrderError as exc:
                await s.rollback()
                return exc.code

    outcomes = sorted(await asyncio.gather(attempt(), attempt()))
    assert outcomes == ["confirmed", "not_quoted"]
    assert db_exec("SELECT count(*) FROM order_events WHERE event = 'confirm'") == [(1,)]


# ---- cancel and expire ----


async def test_cancel_from_quoted_and_awaiting_payment(session: AsyncSession) -> None:
    svc = OrderService(session, clock=_clock(NOW))
    first = await _quoted(session)
    order = await svc.cancel(first.order.id, CUSTOMER, reason="changed my mind")
    assert order.status == OrderStatus.cancelled
    with pytest.raises(OrderError) as err:
        await svc.cancel(first.order.id, CUSTOMER)
    assert err.value.code == "not_cancellable"

    second = await _quoted(session)
    await svc.confirm(second.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    order = await svc.cancel(second.order.id, Actor("admin", "ops"))
    assert order.status == OrderStatus.cancelled
    with pytest.raises(OrderError) as err:
        await svc.update(second.order.id, CUSTOMER)
    assert err.value.code == "not_editable"


async def test_quote_timer_is_idempotent_and_version_aware(session: AsyncSession) -> None:
    result = await _quoted(session)
    order_id = result.order.id
    assert not await OrderService(session, clock=_clock(NOW + timedelta(minutes=29))).expire_quote(order_id, 1)
    later = OrderService(session, clock=_clock(NOW + timedelta(minutes=31)))
    await later.update(order_id, CUSTOMER)  # version 2, expires at +61 min
    assert not await later.expire_quote(order_id, 1)  # a stale timer
    end = OrderService(session, clock=_clock(NOW + timedelta(minutes=62)))
    assert await end.expire_quote(order_id, 2)
    assert not await end.expire_quote(order_id, 2)  # run twice
    assert (await session.get_one(Order, order_id)).status == OrderStatus.expired
    assert not await end.expire_quote(uuid.uuid4(), 1)


async def test_payment_timer_expires_an_unpaid_order(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW))
    await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    assert not await OrderService(session, clock=_clock(NOW + timedelta(minutes=29))).expire_payment(result.order.id)
    assert await OrderService(session, clock=_clock(NOW + timedelta(minutes=31))).expire_payment(result.order.id)
    assert (await session.get_one(Order, result.order.id)).status == OrderStatus.expired


async def test_timer_tasks_run_against_the_database(session: AsyncSession) -> None:
    result = await _quoted(session, at=datetime.now(UTC))
    db_exec("UPDATE order_quotes SET expires_at = now() - interval '1 minute' WHERE id = %s", result.quote.id)
    await tasks.expire_quote(str(result.order.id), 1)
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", result.order.id) == [("expired",)]
    await tasks.expire_payment(str(result.order.id))  # not awaiting payment: a no-op
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", result.order.id) == [("expired",)]
    assert tasks.EXPIRE_QUOTE == service_module.EXPIRE_QUOTE_TASK
    assert tasks.EXPIRE_PAYMENT == service_module.EXPIRE_PAYMENT_TASK


# ---- state machine ----


async def test_only_declared_edges_move_an_order(session: AsyncSession) -> None:
    result = await _quoted(session)
    svc = OrderService(session, clock=_clock(NOW))
    await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    await session.commit()
    db_exec("UPDATE orders SET status = 'arrived' WHERE id = %s", result.order.id)
    with pytest.raises(TransitionError) as err:
        await transition(session, result.order.id, OrderEventName.resolve, SYSTEM)
    assert (err.value.code, err.value.current) == ("not_allowed", OrderStatus.arrived)
    moved = await transition(session, result.order.id, OrderEventName.dispute, SYSTEM)  # 4B: built now
    assert moved.status == OrderStatus.disputed
    await session.commit()
    with pytest.raises(TransitionError) as err:
        await transition(session, result.order.id, OrderEventName.quote, SYSTEM)
    assert err.value.code == "not_allowed"
    with pytest.raises(TransitionError) as err:
        await transition(session, uuid.uuid4(), OrderEventName.cancel, SYSTEM)
    assert err.value.code == "not_found"


def test_every_status_is_reachable_on_paper() -> None:
    edges = {**TRANSITIONS, **{k: v[0] for k, v in LATER_EDGES.items()}}
    reached = {OrderStatus.draft} | set(edges.values())
    assert reached == set(OrderStatus)
    assert not set(TRANSITIONS) & set(LATER_EDGES)


async def test_listeners_run_inside_the_transition(session: AsyncSession) -> None:
    seen: list[tuple[str, str, str]] = []

    async def listener(s: AsyncSession, info: TransitionInfo) -> None:
        seen.append((info.from_status.value, info.to_status.value, info.event.value))

    on_transition(listener)
    try:
        await _quoted(session)
    finally:
        remove_listener(listener)
    assert seen == [("draft", "quoted", "quote")]


def test_nothing_else_assigns_order_status() -> None:
    """CLAUDE.md rule 6: only state_machine.transition() sets an order's status."""
    app = Path(__file__).resolve().parents[1] / "app"
    offenders: list[str] = []
    for path in app.rglob("*.py"):
        rel = str(path.relative_to(app))
        if rel in ("orders/state_machine.py", "orders/models.py"):
            continue
        source = path.read_text()
        for node in ast.walk(ast.parse(source)):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for t in targets:
                # Tranches, payments and refunds have their own status; only orders matter here.
                owner = ast.unparse(t.value).lower() if isinstance(t, ast.Attribute) else ""
                if isinstance(t, ast.Attribute) and t.attr == "status" and "order" in owner:
                    offenders.append(f"{rel}:{node.lineno}")
            if isinstance(node, ast.keyword) and node.arg == "status" and "OrderStatus." in ast.unparse(node.value):
                offenders.append(f"{rel}:{node.lineno}")
        if "UPDATE orders SET status" in source or "update(Order)" in source:
            offenders.append(rel)
    allowed = {f"orders/service.py:{n}" for n in _create_lines(app / "orders" / "service.py")}
    assert sorted(set(offenders) - allowed) == []


def _create_lines(path: Path) -> set[int]:
    """`Order(..., status=OrderStatus.draft)` creates a draft; it is not a transition."""
    lines = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Order":
            for kw in node.keywords:
                if kw.arg == "status" and ast.unparse(kw.value) == "OrderStatus.draft":
                    lines.add(kw.value.lineno)
    return lines


# ---- a second run type, with no change under app/ ----


async def test_courier_orders_through_the_same_core(session: AsyncSession, courier: Any) -> None:
    await session.execute(
        text("UPDATE settings SET value = CAST(:v AS jsonb) WHERE key = 'run_types.enabled'"),
        {"v": '["market", "courier"]'},
    )
    rule = '{"kind": "bands", "unit": "kobo", "bands": [{"min": 0, "max": null, "amount_kobo": 30000}]}'
    await session.execute(
        text(
            "INSERT INTO fee_rules (id, code, version, rule, effective_from) "
            "VALUES (gen_random_uuid(), 'courier.pickup_fee', 1, CAST(:r AS jsonb), now() - interval '1 day')"
        ),
        {"r": rule},
    )
    await session.commit()
    svc = OrderService(session, clock=_clock(NOW))
    result = await svc.create("courier", courier.contract_sample(), "web", CUSTOMER)
    assert result.order.run_type == "courier"
    assert result.order.basket_kobo == 0
    assert [o["vehicle"] for o in result.quote.options] == ["bicycle", "motorbike"]
    confirmed = await svc.confirm(result.order.id, CUSTOMER, customer_id=await _customer(session), vehicle="bicycle")
    assert confirmed.order.status == OrderStatus.awaiting_payment
    legs = (await session.execute(select(OrderLeg))).scalars().all()
    assert [(leg.kind, leg.vehicle_class) for leg in legs] == [("deliver", "bicycle")]


def test_quote_rows_keep_per_option_costs() -> None:
    assert "summary" in OrderQuote.__table__.columns


# ---- delivery time: "as soon as possible" first, or book ahead ----


def _lagos(hour: int, minute: int = 0) -> datetime:
    from zoneinfo import ZoneInfo

    return datetime(2026, 12, 3, hour, minute, tzinfo=ZoneInfo("Africa/Lagos"))


def test_as_soon_as_possible_comes_first_while_open_and_the_float_allows() -> None:
    from app.catalog.config_store import default_settings
    from app.orders import slots

    views = default_settings()
    open_slots = slots.available_slots(_lagos(10), views, float_ok=True)
    assert open_slots[0].key == "now"
    assert open_slots[0].kind == "now"
    assert [s.key for s in open_slots if s.key.startswith("today-")] == [
        "today-morning",
        "today-afternoon",
        "today-evening",
    ]
    # At 11:30 the 13:00 slot is under 2 hours away, so only afternoon (17:00) and evening (20:00).
    later = slots.available_slots(_lagos(11, 30), views, float_ok=True)
    assert [s.key for s in later if s.key.startswith("today-")] == ["today-afternoon", "today-evening"]
    assert [s.label for s in open_slots[-3:]] == ["Tomorrow morning", "Tomorrow afternoon", "Tomorrow evening"]
    assert slots.resolve_slot(None, _lagos(10), views, float_ok=True).key == "now"


def test_book_ahead_only_when_closed_switched_off_or_the_float_is_short() -> None:
    from app.catalog.config_store import default_settings
    from app.orders import slots

    views = default_settings()
    assert slots.available_slots(_lagos(17, 30), views, float_ok=True)[0].key != "now"  # after close
    assert slots.available_slots(_lagos(6, 59), views, float_ok=True)[0].key != "now"  # before open
    short = slots.available_slots(_lagos(10), views, float_ok=False)
    assert [s.key for s in short] == ["morning", "afternoon", "evening"]  # no same-day at all
    off = views.with_overrides(**{"orders.same_day_enabled": False})
    assert [s.key for s in slots.available_slots(_lagos(10), off, float_ok=True)] == ["morning", "afternoon", "evening"]
    with pytest.raises(slots.UnknownSlot):
        slots.resolve_slot("now", _lagos(18), views, float_ok=True)
    # Past the next-day cutoff (21:00) the scheduled slots move to the day after tomorrow.
    late = slots.available_slots(_lagos(22), views, float_ok=True)
    assert late[0].label == "Saturday morning"


def test_balance_gate_needs_commitments_plus_order_within_balance_minus_margin() -> None:
    from app.orders.float_gate import BalanceGate

    gate = BalanceGate(available_kobo=10_000_000, committed_kobo=6_000_000, safety_margin_kobo=2_000_000)
    assert gate.allows_same_day(2_000_000)
    assert not gate.allows_same_day(2_000_001)
