"""Phase 2.2 maps: provider switches in config, Google usage caps and fallback counts, the
tracking street line (our list or Google, throttled, memory only), required landmarks on the
web, and keys never logged."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from app.admin.models import AdminRole
from app.catalog import osm, places
from app.catalog.config_store import default_settings, load_settings
from app.catalog.maps import GeoPoint
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.orders.street import GoogleStreetGeocoder, StreetLines, nearest_named_road, street_lookup
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in

SETTINGS = default_settings()
T0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
PIN = GeoPoint(5.0300, 7.9300)
ORON = GeoPoint(5.0201, 7.9302)  # "Oron Road" in tests/fixtures/osm/places.json
SECRET = "AIza-test-secret-key"


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    import json
    from pathlib import Path

    doc = json.loads((Path(__file__).parent / "fixtures" / "osm" / "places.json").read_text())
    await places.import_osm_places(session, osm.parse_elements(doc))
    await session.commit()


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver") as c:
        yield c


def _north(p: GeoPoint, metres: float) -> GeoPoint:
    return GeoPoint(p.lat + metres / 111_195, p.lng)


# ---- the street line ----


async def test_nearest_named_road_within_150_m_else_none(session: AsyncSession) -> None:
    assert await nearest_named_road(session, _north(ORON, 100), 150) == "Oron Road"
    assert await nearest_named_road(session, _north(ORON, 400), 150) is None


async def test_street_line_triggers_and_the_two_minute_limit() -> None:
    calls: list[GeoPoint] = []

    async def lookup(point: GeoPoint) -> str | None:
        calls.append(point)
        return f"road {len(calls)}"

    lines = StreetLines()
    order = uuid.uuid4()
    start = _north(PIN, -3_000)

    async def see(point: GeoPoint, seconds: int, event: str = "moving") -> str | None:
        return await lines.observe(order, point, pin=PIN, event=event, now=T0 + timedelta(seconds=seconds),  # type: ignore[arg-type]
                                   settings=SETTINGS, lookup=lookup)  # fmt: skip

    assert await see(start, 0, "left_shopping") == "road 1"  # leaving shopping
    assert await see(_north(start, 400), 200) == "road 1"  # under 500 m: no lookup
    assert await see(_north(start, 600), 230) == "road 2"  # 500 m step
    assert await see(_north(start, 1_200), 300) == "road 2"  # 500 m again, but under 2 minutes
    assert await see(_north(start, 1_250), 360) == "road 3"  # now allowed
    assert await see(_north(PIN, -250), 600) == "road 4"  # arrival (within 300 m)
    assert await see(_north(PIN, -240), 800) == "road 4"  # arrival only once
    assert len(calls) == 4
    assert lines.get(order) == "road 4"
    lines.forget(order)
    assert lines.get(order) is None


async def test_osm_tracking_uses_our_list_and_never_calls_google(session: AsyncSession) -> None:
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(500))
    lookup = await street_lookup(
        session, SETTINGS, server_key=SECRET, geocoding_url="https://geo.test", transport=transport
    )
    assert await lookup(_north(ORON, 50)) == "Oron Road"
    assert calls == []


async def test_google_tracking_reads_the_route_counts_usage_and_falls_back(session: AsyncSession) -> None:
    views = (await load_settings(session)).with_overrides(**{"maps.tracking_provider": "google"})
    ok = {"status": "OK", "results": [{"address_components": [{"long_name": "Aka Road", "types": ["route"]}]}]}
    responses = iter([httpx.Response(200, json=ok), httpx.Response(200, json={"status": "OVER_QUERY_LIMIT"})])
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return next(responses)

    with capture_logs() as logs:
        lookup = await street_lookup(
            session,
            views,
            server_key=SECRET,
            geocoding_url="https://geo.test/json",
            transport=httpx.MockTransport(handler),
        )
        assert await lookup(PIN) == "Aka Road"
        assert await lookup(_north(ORON, 50)) == "Oron Road"  # Google refused: our list instead
    assert seen[0].url.params["result_type"] == "route"
    assert SECRET not in str(logs)  # keys are never logged
    await session.commit()
    rows = dict(db_exec("SELECT bucket, count FROM rate_limits WHERE bucket LIKE 'maps-%'"))
    assert rows == {"maps-usage:geocoding": 2, "maps-error:google_geocode": 1}


async def test_google_tracking_stops_at_the_daily_cap(session: AsyncSession) -> None:
    from app.catalog import maps_usage

    views = (await load_settings(session)).with_overrides(
        **{"maps.tracking_provider": "google", "maps.daily_caps": {"geocoding": 2}}
    )
    await maps_usage.record_usage(session, "geocoding", 2)
    transport = httpx.MockTransport(lambda r: pytest.fail("Google must not be called at the cap"))
    lookup = await street_lookup(
        session, views, server_key=SECRET, geocoding_url="https://geo.test", transport=transport
    )
    assert await lookup(_north(ORON, 50)) == "Oron Road"


async def test_geocoder_handles_errors_without_raising() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    geocoder = GoogleStreetGeocoder(SECRET, "https://geo.test", 5, transport=httpx.MockTransport(boom))
    assert await geocoder.road(PIN) is None


# ---- config, telemetry, admin ----


async def test_config_defaults_to_osm_everywhere_and_lists_reached_caps(web: httpx.AsyncClient) -> None:
    maps = (await web.get("/v1/public/config")).json()["maps"]
    assert (maps["provider"], maps["tracking_provider"], maps["caps_reached"]) == ("osm", "osm", [])
    assert (
        maps["search_bias_m"],
        maps["search_debounce_ms"],
        maps["search_min_chars"],
        maps["landmark_min_chars"],
    ) == (
        15_000,
        400,
        3,
        5,
    )
    db_exec("UPDATE settings SET value = '\"GOOGLE \"'::jsonb WHERE key = 'maps.provider'")
    db_exec("UPDATE settings SET value = '\"nonsense\"'::jsonb WHERE key = 'maps.tracking_provider'")
    caps = '{"dynamic_maps": 3, "geocoding": 1000, "autocomplete": 2000, "place_details": 1000}'
    db_exec("UPDATE settings SET value = %s::jsonb WHERE key = 'maps.daily_caps'", caps)
    for _ in range(3):
        r = await web.post("/v1/telemetry/maps", json={"kind": "usage", "sku": "dynamic_maps"})
        assert r.status_code == 204
    maps = (await web.get("/v1/public/config")).json()["maps"]
    assert (maps["provider"], maps["tracking_provider"], maps["caps_reached"]) == ("google", "osm", ["dynamic_maps"])


async def test_fallbacks_are_counted_and_shown_to_admins(web: httpx.AsyncClient, session: AsyncSession) -> None:
    for reason in ("over_query_limit", "over_query_limit", "auth failure!"):
        assert (
            await web.post("/v1/telemetry/maps", json={"kind": "error", "reason": reason, "screen": "location"})
        ).status_code == 204
    await web.post("/v1/telemetry/maps", json={"kind": "usage", "sku": "place_details", "count": 2})
    _, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = await sign_in(web, "ops@example.com", secret)
    today = (await web.get("/v1/admin/maps/today", headers=ops.headers)).json()
    assert today["errors"] == {"over_query_limit": 2, "authfailure": 1}
    assert today["usage"] == {"place_details": 2}
    assert today["caps"]["dynamic_maps"] == 1_000
    assert (await web.get("/v1/admin/maps/today")).status_code == 401


# ---- the delivery spot ----


async def _details(session: AsyncSession, **delivery: object) -> dict[str, object]:
    index = await get_index(session, await load_settings(session))
    return {
        "delivery": {"lat": 5.0377, "lng": 7.9128, **delivery},
        "items": [{"text": "garri", "item_id": str(index.by_slug["garri-white"].id), "quantity_milli": 2000},
                  {"text": "tomatoes", "cap_kobo": 400_000}],
        "slot": "morning",
    }  # fmt: skip


async def test_web_orders_need_a_landmark(web: httpx.AsyncClient, session: AsyncSession) -> None:
    for landmark in (None, "", "gate"):
        r = await web.post("/v1/orders", json={"details": await _details(session, landmark=landmark)})
        assert r.status_code == 422, landmark
        assert r.json()["code"] == "invalid_details"
    ok = await web.post("/v1/orders", json={"details": await _details(session, landmark="Blue gate")})
    assert ok.status_code == 201


async def test_only_the_confirmed_address_and_place_id_are_stored(
    web: httpx.AsyncClient, session: AsyncSession
) -> None:
    details = await _details(
        session, landmark="Presbyterian Church gate", address_text="4a Akpabio Street, Uyo", place_id="ChIJtest123"
    )
    r = await web.post("/v1/orders", json={"details": details})
    assert r.status_code == 201, r.text
    assert r.json()["address_text"] == "4a Akpabio Street, Uyo"
    row = db_exec("SELECT address_text, place_id, landmark FROM orders")[0]
    assert row == ("4a Akpabio Street, Uyo", "ChIJtest123", "Presbyterian Church gate")
