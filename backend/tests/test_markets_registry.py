"""Markets registry (internal): OpenStreetMap import, agent dwell, Google place_id, admin verify;
and the customer places index (search and reverse lookup)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.catalog import osm, places, registry
from app.catalog.config_store import default_settings
from app.catalog.google_places import GooglePlacesLookup
from app.catalog.maps import GeoPoint, load_markets
from app.catalog.models import Market
from app.catalog.seed import run_seed
from app.core.config import get_settings
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in

FIXTURES = Path(__file__).parent / "fixtures" / "osm"
SETTINGS = default_settings()
T0 = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def _doc(name: str) -> dict[str, object]:
    return json.loads((FIXTURES / name).read_text())


def _samples(
    points: list[tuple[float, float]], *, every_s: int = 60, accuracy: int = 15
) -> list[registry.PositionSample]:
    return [
        registry.PositionSample(T0 + timedelta(seconds=i * every_s), GeoPoint(lat, lng), accuracy)
        for i, (lat, lng) in enumerate(points)
    ]


# ---- pure: Overpass parsing and dwell ----


def test_parse_elements_takes_nodes_and_way_centres_and_skips_points_without_coordinates() -> None:
    features = osm.parse_elements(_doc("markets.json"))
    assert [f.ref for f in features] == ["node/101", "way/202", "node/303"]
    assert features[0].name is None
    assert features[1].name == "Urua Ekpa"
    assert features[1].point == GeoPoint(5.03, 7.95)


def test_dwell_of_five_minutes_outside_every_market_is_found() -> None:
    spot = (5.0300, 7.9500)  # nowhere near a seeded market
    stay = _samples([spot] * 6)  # 0..5 minutes
    centre = registry.find_dwell(stay, [], SETTINGS)
    assert centre is not None
    assert abs(centre.lat - spot[0]) < 1e-6


def test_dwell_shorter_than_five_minutes_is_ignored() -> None:
    stay = _samples([(5.03, 7.95)] * 5)  # 0..4 minutes
    assert registry.find_dwell(stay, [], SETTINGS) is None
    almost = _samples([(5.03, 7.95)] * 2, every_s=299)
    assert registry.find_dwell(almost, [], SETTINGS) is None
    enough = _samples([(5.03, 7.95)] * 2, every_s=301)
    assert registry.find_dwell(enough, [], SETTINGS) is not None


def test_dwell_inside_an_active_market_is_not_a_candidate() -> None:
    from app.catalog.maps import sample_markets

    itam = next(m for m in sample_markets() if m.slug == "itam")
    stay = _samples([(itam.point.lat, itam.point.lng)] * 8)
    assert registry.find_dwell(stay, sample_markets(), SETTINGS) is None


def test_dwell_ignores_inaccurate_fixes_and_moving_agents() -> None:
    blurry = _samples([(5.03, 7.95)] * 8, accuracy=80)
    assert registry.find_dwell(blurry, [], SETTINGS) is None
    walking = _samples([(5.03 + i * 0.002, 7.95) for i in range(10)])  # ~220 m a minute
    assert registry.find_dwell(walking, [], SETTINGS) is None


# ---- database ----


async def test_osm_import_adds_pending_candidates_once_and_skips_known_markets(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await session.commit()
    features = osm.parse_elements(_doc("markets.json"))
    report = await registry.import_osm_markets(session, features, 150)
    await session.commit()
    assert (report.added, report.skipped_near) == (2, 1)  # node/303 sits on seeded Itam
    again = await registry.import_osm_markets(session, features, 150)
    assert (again.added, again.skipped_known) == (0, 2)
    pending = (await session.execute(select(Market).where(Market.status == "pending"))).scalars().all()
    assert {m.source for m in pending} == {"osm"}
    assert all(not m.is_active for m in pending)
    # Candidates are never used until verified.
    assert {m.slug for m in await load_markets(session)} == {"itam", "akpan-andem"}


async def test_agent_dwell_creates_one_pending_candidate_with_a_google_place_id_only(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await session.commit()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"places": [{"id": "ChIJ-test-place"}]})

    lookup = GooglePlacesLookup("key", "https://places.example/v1", 5, transport=httpx.MockTransport(handler))
    markets = await load_markets(session)
    stay = _samples([(5.03, 7.95)] * 6)
    market = await registry.record_agent_dwell(
        session, stay, agent_ref="agent-1", markets=markets, settings=SETTINGS, lookup=lookup
    )
    await session.commit()
    assert market is not None
    assert market.status == "pending"
    assert market.source == "agent"
    assert market.external_ref == "ChIJ-test-place"
    assert market.name == "Unnamed spot"
    assert calls[0].headers["X-Goog-FieldMask"] == "places.id"
    # A second stay at the same spot adds nothing; the agent's lookup quota is used up anyway.
    again = await registry.record_agent_dwell(
        session, stay, agent_ref="agent-1", markets=markets, settings=SETTINGS, lookup=lookup
    )
    assert again is None
    assert len(calls) == 1


async def test_google_lookup_is_rate_limited_per_agent(session: AsyncSession) -> None:
    from app.catalog.google_places import place_id_for_candidate

    lookup = GooglePlacesLookup(
        "key",
        "https://places.example/v1",
        5,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"places": [{"id": "p"}]})),
    )
    first = await place_id_for_candidate(session, lookup, GeoPoint(5.0, 7.9), agent_ref="a", config=SETTINGS)
    second = await place_id_for_candidate(session, lookup, GeoPoint(5.1, 7.9), agent_ref="a", config=SETTINGS)
    other = await place_id_for_candidate(session, lookup, GeoPoint(5.1, 7.9), agent_ref="b", config=SETTINGS)
    assert (first, second, other) == ("p", None, "p")
    assert await place_id_for_candidate(session, None, GeoPoint(5.0, 7.9), agent_ref="c", config=SETTINGS) is None


async def test_admin_verifies_and_rejects_candidates(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await registry.import_osm_markets(session, osm.parse_elements(_doc("markets.json")), 150)
    await session.commit()
    _, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = await sign_in(client, "ops@example.com", secret)

    r = await client.get("/v1/admin/markets?status=pending", headers=ops.headers)
    assert r.status_code == 200
    assert r.json()["counts"] == {"active": 2, "pending": 2}
    unnamed, named = sorted(r.json()["items"], key=lambda m: m["name"] != "Unnamed market")

    # Known by its community: "Urua Ekpa" -> "Urua Ekpa market" (founder, 11 Dec 2026).
    r = await client.post(
        f"/v1/admin/markets/{named['id']}/verify",
        json={"community": "Urua Ekpa Market", "lat": 5.0301, "lng": 7.9501, "radius_m": 200},
        headers=ops.headers,
    )
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["community"], r.json()["name"]) == ("active", "Urua Ekpa", "Urua Ekpa market")
    r = await client.post(f"/v1/admin/markets/{unnamed['id']}/reject", headers=ops.headers)
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert {m.name for m in await load_markets(session)} == {"Itam market", "Akpan Andem market", "Urua Ekpa market"}

    # An active market is edited the same way; a proper name wins over the community.
    r = await client.post(
        f"/v1/admin/markets/{named['id']}/verify",
        json={"community": "Urua Ekpa", "proper_name": "Watt", "lat": 5.0301, "lng": 7.9501, "radius_m": 200},
        headers=ops.headers,
    )
    assert (r.json()["proper_name"], r.json()["name"]) == ("Watt", "Watt market")

    r = await client.post(
        "/v1/admin/markets",
        json={"community": "Itam again", "lat": 5.0450, "lng": 7.9010, "radius_m": 150},
        headers=ops.headers,
    )
    assert r.status_code == 409


def test_market_display_names() -> None:
    from app.catalog.models import community_of, market_display_name

    assert community_of("Itam Market") == "Itam"
    assert community_of("  Itam   market ") == "Itam"
    assert community_of("Market") == "Market"
    assert market_display_name("Itam", None) == "Itam market"
    assert market_display_name("Uyo Town", "Akpan Andem") == "Akpan Andem market"
    assert market_display_name("Calabar", "Watt Market") == "Watt Market"


async def test_place_search_finds_markets_by_community_or_proper_name(session: AsyncSession) -> None:
    from app.catalog import places

    await run_seed(session, get_settings())
    await session.commit()
    assert [(h.name, h.kind) for h in await places.search(session, "itam", None)] == [("Itam market", "market")]
    assert [h.name for h in await places.search(session, "akpan andem", None)] == ["Akpan Andem market"]


async def test_markets_admin_needs_owner_or_ops(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session, "mk@example.com", AdminRole.marketing)
    marketing = await sign_in(client, "mk@example.com", secret)
    assert (await client.get("/v1/admin/markets", headers=marketing.headers)).status_code == 403


async def test_places_import_search_and_reverse(session: AsyncSession) -> None:
    report = await places.import_osm_places(session, osm.parse_elements(_doc("places.json")))
    await session.commit()
    assert report.added == 4  # the unnamed residential way is skipped
    hits = await places.search(session, "oron rd", GeoPoint(5.026, 7.94))
    assert hits
    assert hits[0].name == "Oron Road"
    assert hits[0].distance_m is not None
    assert hits[0].distance_m < 50
    assert [h.name for h in await places.search(session, "ewet", None)] == ["Ewet Housing Estate"]
    # 4B 0.16 (RN-1009): the place's own name beats a shared word like "junction".
    for name, lng in (("Shelter Junction Keke Bus Stop", 7.91), ("Ifa Atai Street", 7.93)):
        db_exec(
            "INSERT INTO places (id, name, kind, point, geom, source) VALUES (gen_random_uuid(), %s, 'road', "
            "ST_SetSRID(ST_MakePoint(%s, 5.03), 4326), ST_SetSRID(ST_MakePoint(%s, 5.03), 4326), 'admin')",
            name, lng, lng,
        )  # fmt: skip
    assert (await places.search(session, "Ifa small junction", None))[0].name == "Ifa Atai Street"
    assert await places.search(session, "x", None) == []
    near = await places.reverse(session, GeoPoint(5.0105, 7.9005))
    assert near is not None
    assert near.name == "Ewet Housing Estate"
    assert await places.reverse(session, GeoPoint(4.5, 7.0)) is None
