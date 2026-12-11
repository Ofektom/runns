"""Customer app API (Phase 2.1): no markets anywhere, matching and re-matching, the note for
the agent, saved places, tracking, Call agent, chat (with ops), approvals, fees and popular."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.catalog.config_store import load_settings
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.catalog.seed_data import FEE_RULES
from app.core.config import get_settings
from app.customers.sms import FakeSms
from app.media import store as media_store
from app.orders import live_router, tracking
from app.orders import router as orders_router
from app.orders.models import Order, OrderEvent, OrderItem, OrderStatus
from app.orders.purchases import Purchases
from app.orders.state_machine import Actor
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in
from tests.fakes import JPEG, OPUS, FakeMediaStore, deep_strings

PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Blue gate"}
PHONE = "0803 123 4567"
MARKET_NAMES = re.compile(r"itam|akpan|andem", re.IGNORECASE)
MARKET_KEYS = {"market", "markets", "market_id", "market_slug", "market_choice", "area_market_id"}


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
def sms() -> Iterator[FakeSms]:
    fake = FakeSms()
    orders_router.use_sms(fake)
    yield fake
    orders_router.use_sms(None)


@pytest.fixture
def media() -> Iterator[FakeMediaStore]:
    fake = FakeMediaStore()
    media_store.use_media_store(fake)
    yield fake
    media_store.use_media_store(None)


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver") as c:
        yield c


async def _details(session: AsyncSession, pin: dict[str, Any] = PIN) -> dict[str, Any]:
    index = await get_index(session, await load_settings(session))
    return {
        "delivery": pin,
        "items": [
            {"text": "garri 2 paint", "item_id": str(index.by_slug["garri-white"].id), "quantity_milli": 2000},
            {"text": "ugwu", "cap_kobo": 100_000},
            {"text": "tomatoes", "cap_kobo": 400_000},
        ],
        "slot": "morning",
    }


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _no_market(body: Any) -> None:
    """No market field and no market name anywhere in a customer response."""
    assert not (_keys(body) & MARKET_KEYS), _keys(body) & MARKET_KEYS
    leaks = [s for s in deep_strings(body) if MARKET_NAMES.search(s)]
    assert leaks == [], leaks


async def _ordered(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms, *, note: str | None = None, voice: bool = False
) -> dict[str, Any]:
    r = await web.post("/v1/orders", json={"details": await _details(session)})
    assert r.status_code == 201, r.text
    _no_market(r.json())
    extra: dict[str, Any] = {"agent_note": note} if note else {}
    if voice:
        v = await web.post("/v1/orders/current/note-voice", content=OPUS, headers={"content-type": "audio/ogg"})
        assert v.status_code == 204, v.text
    r = await web.patch("/v1/orders/current", json={"vehicle": "bicycle", "agent": "best_match", **extra})
    assert r.status_code == 200, r.text
    _no_market(r.json())
    await web.post("/v1/otp", json={"phone": PHONE, "purpose": "checkout"})
    code = re.search(r"\b(\d{6})\b", sms.sent[-1][1]).group(1)  # type: ignore[union-attr]
    body = {
        "phone": PHONE,
        "code": code,
        "consent_version": "2026-12-draft",
        "saved_places": [
            {
                "label": "Home",
                "address_text": "Ewet Housing Estate",
                "place_id": None,
                "lat": 5.0377,
                "lng": 7.9128,
                "landmark": "Blue gate",
            }
        ],
    }
    r = await web.post("/v1/orders/current/checkout", json=body)
    assert r.status_code == 200, r.text
    _no_market(r.json())
    return r.json()


# ---- no markets for customers ----


async def test_no_customer_response_schema_has_a_market_field(web: httpx.AsyncClient) -> None:
    spec = (await web.get("/openapi.json")).json()
    customer_paths = {p: v for p, v in spec["paths"].items() if not p.startswith("/v1/admin")}
    refs: set[str] = set()
    for ops in customer_paths.values():
        for op in ops.values():
            for resp in op.get("responses", {}).values():
                refs |= set(re.findall(r'"#/components/schemas/([^"]+)"', str(resp).replace("'", '"')))
    seen: set[str] = set()
    while refs - seen:
        name = (refs - seen).pop()
        seen.add(name)
        schema = spec["components"]["schemas"][name]
        assert not ({"market", "markets", "market_slug", "market_id"} & set(schema.get("properties", {}))), name
        refs |= set(re.findall(r'"#/components/schemas/([^"]+)"', str(schema).replace("'", '"')))
    assert "/v1/areas" not in spec["paths"]


async def test_customer_flow_never_shows_a_market_and_customers_cant_choose_one(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms
) -> None:
    _no_market((await web.get("/v1/public/config")).json())
    _no_market((await web.post("/v1/locations/resolve", json={"lat": 5.0377, "lng": 7.9128})).json())
    details = {**await _details(session), "market": "itam"}  # an old client sending a market
    r = await web.post("/v1/orders", json={"details": details})
    assert r.status_code == 201
    assert db_exec("SELECT details->>'market' FROM orders") == [("nearest",)]
    _no_market((await web.get("/v1/orders/current/agents", params={"vehicle": "bicycle"})).json())
    nearby = (await web.get("/v1/orders/nearby", params={"lat": PIN["lat"], "lng": PIN["lng"]})).json()
    assert nearby["count"] >= 1
    _no_market(nearby)


# ---- matching ----


async def test_a_named_place_far_away_hides_the_bicycle_but_no_place_offers_every_vehicle(
    web: httpx.AsyncClient, session: AsyncSession
) -> None:
    """4B §3.17: distance limits on the quote apply only from a place the customer named."""
    far = {"lat": 5.0750, "lng": 7.9750, "landmark": "Shelter Afrique junction"}
    itam = {"label": "Itam Market", "lat": 5.0450, "lng": 7.9010}  # ~11.5 km by road
    r = await web.post("/v1/orders", json={"details": {**await _details(session, far), "buy_from": itam}})
    assert r.status_code == 201, r.text
    assert [o["vehicle"] for o in r.json()["quote"]["options"]] == ["walker", "motorbike"]
    assert r.json()["quote"]["notes"][0].startswith("Bicycle isn't offered for 11.")
    moto = (await web.get("/v1/orders/current/agents", params={"vehicle": "motorbike"})).json()
    assert moto["best_match"] is not None  # anywhere in the zone
    # The sample walkers are near Itam: Itam then the pin is past even the 10 km stretch.
    walker = (await web.get("/v1/orders/current/agents", params={"vehicle": "walker"})).json()
    assert walker["best_match"] is None
    picked = await web.patch("/v1/orders/current", json={"vehicle": "walker", "agent": "best_match"})
    assert picked.status_code == 422
    assert picked.json()["code"] == "no_agent"
    anywhere = await web.patch("/v1/orders/current", json={"details": await _details(session, far)})
    assert anywhere.status_code == 200, anywhere.text
    assert [o["vehicle"] for o in anywhere.json()["quote"]["options"]] == ["bicycle", "walker", "motorbike"]


async def test_closer_agent_market_means_a_lower_or_equal_fee(web: httpx.AsyncClient, session: AsyncSession) -> None:
    await web.post("/v1/orders", json={"details": await _details(session)})
    await web.patch("/v1/orders/current", json={"vehicle": "motorbike"})
    match = (await web.get("/v1/orders/current/agents")).json()
    fees = {}
    for agent in match["agents"]:
        r = await web.patch("/v1/orders/current", json={"agent": agent["ref"]})
        assert r.status_code == 200, r.text
        option = next(o for o in r.json()["quote"]["options"] if o["vehicle"] == "motorbike")
        fees[agent["ref"]] = (r.json()["quote"]["distance_m"], option["delivery_fee_kobo"])
    by_distance = sorted(fees.values())
    assert [fee for _, fee in by_distance] == sorted(fee for _, fee in by_distance)


async def test_moving_the_pin_more_than_a_kilometre_matches_again(
    web: httpx.AsyncClient, session: AsyncSession
) -> None:
    await web.post("/v1/orders", json={"details": await _details(session)})
    await web.patch("/v1/orders/current", json={"vehicle": "bicycle", "agent": "best_match"})
    near = {**await _details(session), "delivery": {**PIN, "lat": PIN["lat"] + 0.005}}  # ~550 m
    await web.patch("/v1/orders/current", json={"details": near})
    assert db_exec("SELECT matched_point IS NOT NULL FROM orders") == [(True,)]
    far = {**await _details(session), "delivery": {**PIN, "lat": PIN["lat"] + 0.02}}  # ~2.2 km
    r = await web.patch("/v1/orders/current", json={"details": far})
    assert r.status_code == 200
    assert r.json()["agent_preference"] == {"kind": "best_match"}
    assert db_exec("SELECT matched_point IS NULL, area_market_id IS NULL FROM orders") == [(True, True)]
    events = [e for (e,) in db_exec("SELECT event FROM order_events ORDER BY created_at")]
    assert "rematched" in events


# ---- checkout: note for the agent, saved places ----


async def test_note_for_agent_opens_the_chat_and_places_are_saved(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms, media: FakeMediaStore
) -> None:
    checkout = await _ordered(web, session, sms, note="Buy from Mama Ekaette", voice=True)
    assert checkout["saved_places"] == [
        {
            "label": "Home",
            "address_text": "Ewet Housing Estate",
            "place_id": None,
            "lat": 5.0377,
            "lng": 7.9128,
            "landmark": "Blue gate",
        }
    ]
    thread = (await web.get(f"/v1/orders/by-token/{checkout['token']}/messages")).json()
    first, second = thread["messages"][:2]
    assert (first["sender"], first["kind"], first["body"]) == ("customer", "text", "Buy from Mama Ekaette")
    assert (second["kind"], second["duration_ms"]) == ("voice", 12_000)
    assert second["media_url"].startswith("https://media.test/test/private/chat/")
    assert media.uploads[0].delivery_type == "authenticated"


async def test_note_voice_over_a_minute_is_refused(
    web: httpx.AsyncClient, session: AsyncSession, media: FakeMediaStore
) -> None:
    media.voice_seconds = 75
    await web.post("/v1/orders", json={"details": await _details(session)})
    r = await web.post("/v1/orders/current/note-voice", content=OPUS, headers={"content-type": "audio/ogg"})
    assert r.status_code == 422
    assert r.json()["code"] == "too_long"


# ---- tracking and calls ----


async def _raw_get(web: httpx.AsyncClient, url: str) -> httpx.Response:
    """GET without httpx's redirect handling (it can't parse a tel: Location)."""
    response = await web._transport.handle_async_request(web.build_request("GET", url))
    await response.aread()
    return response


class _Assigned(tracking.NoAssignments):
    async def agent(self, order: Order) -> tracking.AssignedAgent | None:
        return tracking.AssignedAgent("sample-aniekan", "Aniekan E.", "AE", None, 49, "bicycle")

    async def position(self, order: Order) -> tuple[float, float, datetime] | None:
        return (5.03, 7.92, datetime(2026, 12, 3, tzinfo=UTC))

    async def phone_for_call(self, order: Order) -> str | None:
        return "+2348030000000"


async def test_tracking_states_and_no_phone_anywhere(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms
) -> None:
    token = (await _ordered(web, session, sms))["token"]
    track = (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()
    _no_market(track)
    assert (track["status"], track["label"], track["steps_done"]) == ("awaiting_payment", "Payment not live yet", 0)
    assert (track["agent"], track["agent_position"], track["can_call"]) == (None, None, False)
    assert track["items_total"] == 3
    assert track["delivery"]["landmark"] == "Blue gate"
    assert track["chat_open"]

    db_exec("UPDATE orders SET status = 'funded'")
    track = (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert (track["label"], track["steps_done"]) == ("Finding your agent", 1)

    db_exec("UPDATE orders SET status = 'shopping'")
    live_router.use_assignments(_Assigned())
    try:
        track = (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()
        assert track["label"] == "Shopping · 0 of 3"
        assert track["can_call"]
        assert track["agent_position"] is None  # features.order_live_gps is off until Phase 4
        assert "+234" not in str(track)
        db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.order_live_gps'")
        track = (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()
        assert track["agent_position"]["lat"] == 5.03
        call = await _raw_get(web, f"/v1/orders/by-token/{token}/call")
        assert call.status_code == 302
        assert call.headers["location"] == "tel:+2348030000000"
        assert db_exec("SELECT count(*) FROM order_events WHERE event = 'call_started'") == [(1,)]
    finally:
        live_router.use_assignments(None)


async def test_call_is_closed_outside_the_active_window(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms
) -> None:
    token = (await _ordered(web, session, sms))["token"]
    live_router.use_assignments(_Assigned())
    try:
        r = await _raw_get(web, f"/v1/orders/by-token/{token}/call")
        assert r.status_code == 409  # awaiting payment: no agent working yet
        db_exec("UPDATE orders SET status = 'completed'")
        assert (await _raw_get(web, f"/v1/orders/by-token/{token}/call")).status_code == 409
    finally:
        live_router.use_assignments(None)
    assert db_exec("SELECT count(*) FROM order_events WHERE event = 'call_started'") == [(0,)]


# ---- chat with Runns support, approvals ----


async def test_chat_with_ops_masking_idempotency_and_unread(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms, media: FakeMediaStore
) -> None:
    token = (await _ordered(web, session, sms))["token"]
    url = f"/v1/orders/by-token/{token}/messages"
    sent = await web.post(url, json={"body": "Call me on 0803 123 4567", "client_id": "client-0001"})
    assert sent.status_code == 201
    assert sent.json()["body"] == "Call me on •••"
    assert sent.json()["masked"]
    again = await web.post(url, json={"body": "Call me on 0803 123 4567", "client_id": "client-0001"})
    assert again.json()["id"] == sent.json()["id"]
    photo = await web.post(f"{url}/media", params={"kind": "photo", "client_id": "client-0002"}, content=JPEG,
                           headers={"content-type": "image/jpeg"})  # fmt: skip
    assert photo.status_code == 201, photo.text
    assert photo.json()["media_url"].startswith("https://media.test/")
    bad = await web.post(f"{url}/media", params={"kind": "photo", "client_id": "client-0003"}, content=b"%PDF-1.4",
                         headers={"content-type": "application/pdf"})  # fmt: skip
    assert bad.status_code == 415

    _, secret = await make_admin(session, "support@example.com", AdminRole.support)
    support = await sign_in(web, "support@example.com", secret)
    inbox = (await web.get("/v1/admin/order-chats", headers=support.headers)).json()
    assert (inbox[0]["unread"], inbox[0]["order_status"]) == (2, "awaiting_payment")
    thread = (await web.get(f"/v1/admin/order-chats/{inbox[0]['order_id']}", headers=support.headers)).json()
    assert thread[0]["original_body"] == "Call me on 0803 123 4567"  # admins keep the evidence
    reply = await web.post(f"/v1/admin/order-chats/{inbox[0]['order_id']}/messages", headers=support.headers,
                           json={"body": "Hi from Runns support", "client_id": "ops-000001"})  # fmt: skip
    assert reply.status_code == 201

    customer_view = (await web.get(url)).json()
    assert customer_view["unread"] == 1
    assert "0803" not in str(customer_view)
    assert customer_view["messages"][-1]["sender"] == "ops"
    assert (await web.post(f"{url}/read")).status_code == 204
    assert (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()["unread"] == 0

    db_exec("UPDATE orders SET status = 'cancelled'")
    closed = await web.post(url, json={"body": "hello?", "client_id": "client-0004"})
    assert closed.status_code == 409


async def test_customer_approves_from_the_app(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    token = (await _ordered(web, session, sms))["token"]
    order = (await session.execute(select(Order))).scalar_one()
    tomatoes = (await session.execute(select(OrderItem).where(OrderItem.name == "tomatoes"))).scalar_one()
    approval = await Purchases(session, now=datetime.now(UTC)).request(
        order.id, "price_over", Actor("agent", "a"), item_id=tomatoes.id, delta_kobo=50_000
    )
    await session.commit()
    track = (await web.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert [(a["kind"], a["item"], a["delta_kobo"]) for a in track["approvals"]] == [("price_over", "tomatoes", 50_000)]
    thread = (await web.get(f"/v1/orders/by-token/{token}/messages")).json()["messages"]
    assert thread[-1]["kind"] == "approval"
    r = await web.post(f"/v1/orders/by-token/{token}/approvals/{approval.id}", json={"decision": "approve"})
    assert r.json() == {"status": "approved"}
    again = await web.post(f"/v1/orders/by-token/{token}/approvals/{approval.id}", json={"decision": "decline"})
    assert again.status_code == 409
    decided = (await session.execute(select(OrderEvent).where(OrderEvent.event == "approval_decided"))).scalars().all()
    assert len(decided) == 1
    assert order.status == OrderStatus.awaiting_payment


# ---- website data ----


async def test_public_fees_match_the_seeded_bands(web: httpx.AsyncClient) -> None:
    fees = (await web.get("/v1/public/fees")).json()
    seeded = {code: rule for code, _, rule in FEE_RULES}
    assert [b["amount_kobo"] for b in fees["shopping"]] == [b["amount_kobo"] for b in seeded["shopping_fee"]["bands"]]
    assert [b["label"] for b in fees["shopping"]] == ["1 to 5 items", "6 to 12 items", "13 items or more"]
    for vehicle in ("bicycle", "motorbike", "walker"):
        bands = seeded[f"delivery_fee.{vehicle}"]["bands"]
        assert [b["amount_kobo"] for b in fees["delivery"][vehicle]] == [b["amount_kobo"] for b in bands]
    assert [b["label"] for b in fees["delivery"]["bicycle"]] == ["under 2 km", "2 to 4 km", "4 to 7 km", "over 7 km"]
    example = fees["example"]
    assert example["total_kobo"] == (
        example["basket_kobo"]
        + example["shopping_fee_kobo"]
        + example["delivery_fee_kobo"]
        + example["service_fee_kobo"]
    )
    assert (example["shopping_fee_kobo"], example["delivery_fee_kobo"]) == (150_000, 150_000)
    assert fees["prelaunch_notice"] is True


async def test_popular_items_near_the_spot_are_names_only(web: httpx.AsyncClient) -> None:
    near = (await web.get("/v1/public/popular", params={"lat": 5.0377, "lng": 7.9128})).json()
    assert 0 < len(near) <= 5
    assert set(near[0]) == {"name", "item_id"}
    nowhere = (await web.get("/v1/public/popular", params={"lat": 4.98, "lng": 7.86})).json()
    assert nowhere  # nothing nearby: Uyo-wide instead
    _no_market(near)


async def test_place_search_is_rate_limited(web: httpx.AsyncClient) -> None:
    db_exec("UPDATE settings SET value = '2'::jsonb WHERE key = 'public.max_place_searches_per_ip_hour'")
    for _ in range(2):
        assert (await web.get("/v1/places/search", params={"q": "oron"})).status_code == 200
    assert (await web.get("/v1/places/search", params={"q": "oron"})).status_code == 429


# ---- pricing that isn't set up yet ----


async def test_a_vehicle_without_a_fee_is_left_out_instead_of_failing_the_order(
    web: httpx.AsyncClient, session: AsyncSession
) -> None:
    db_exec("DELETE FROM fee_rules WHERE code LIKE 'delivery_fee.walker%'")  # as on production before re-seeding
    r = await web.post("/v1/orders", json={"details": await _details(session)})
    assert r.status_code == 201, r.text
    assert [o["vehicle"] for o in r.json()["quote"]["options"]] == ["bicycle", "motorbike"]


async def test_orders_need_no_active_market(web: httpx.AsyncClient, session: AsyncSession) -> None:
    """4B §3.17: agents buy anywhere, so an order is quoted with every market switched off."""
    db_exec("UPDATE markets SET status = 'rejected', is_active = false")
    r = await web.post("/v1/orders", json={"details": await _details(session)})
    assert r.status_code == 201, r.text
    assert r.json()["quote"]["options"]
