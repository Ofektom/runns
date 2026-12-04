"""Automatic matching (Phase 2.1): score, per-vehicle caps, ordering, ETA; price basis by area."""

from __future__ import annotations

import uuid

from app.catalog.config_store import default_settings
from app.catalog.maps import GeoPoint, MarketInfo, StraightLineMaps
from app.catalog.price_index import UYO, IndexItem, IndexUnit
from app.dispatch.matching import Candidate, eta_minutes, rank

SETTINGS = default_settings()
MAPS = StraightLineMaps.from_settings(SETTINGS)
MARKET = MarketInfo(uuid.uuid4(), "m", "Market M", GeoPoint(5.0300, 7.9200))
FAR_MARKET = MarketInfo(uuid.uuid4(), "far", "Market Far", GeoPoint(5.0800, 7.9800))


def _agent(ref: str, lat: float, lng: float, rating: int = 48, orders: int = 50) -> Candidate:
    return Candidate(ref, ref.title(), ref[:2].upper(), None, rating, orders, None, GeoPoint(lat, lng))


def _pin_at_road_m(origin: GeoPoint, road_m: int) -> GeoPoint:
    """A point due north of `origin` whose road distance (straight × 1.3) is `road_m`."""
    straight = road_m * 10_000 / SETTINGS.get_int("geo.road_factor_bp")
    return GeoPoint(origin.lat + straight / 111_195, origin.lng)


def test_score_is_agent_to_market_plus_market_to_pin() -> None:
    pin = GeoPoint(5.0200, 7.9200)
    near = _agent("near", 5.0305, 7.9200)  # ~70 m from the market
    [m] = rank([near], pin, "bicycle", [MARKET], MAPS, SETTINGS)
    assert m.market == MARKET
    assert m.score_m == m.to_market_m + m.market_to_pin_m
    assert m.to_pin_m == MAPS.distance_m(near.point, pin)


def test_each_agent_shops_at_their_own_nearest_market() -> None:
    pin = GeoPoint(5.0500, 7.9500)
    a = _agent("a", 5.0301, 7.9201)
    b = _agent("b", 5.0799, 7.9799)
    by_ref = {m.candidate.ref: m for m in rank([a, b], pin, "motorbike", [MARKET, FAR_MARKET], MAPS, SETTINGS)}
    assert by_ref["a"].market == MARKET
    assert by_ref["b"].market == FAR_MARKET


def test_per_vehicle_cap_is_hard_just_inside_and_just_outside() -> None:
    agent = _agent("x", MARKET.point.lat, MARKET.point.lng)  # 0 m to the market
    cap = int(SETTINGS.get("agents.max_km")["bicycle"] * 1000)
    inside = _pin_at_road_m(MARKET.point, cap - 20)
    outside = _pin_at_road_m(MARKET.point, cap + 20)
    assert [m.candidate.ref for m in rank([agent], inside, "bicycle", [MARKET], MAPS, SETTINGS)] == ["x"]
    assert rank([agent], outside, "bicycle", [MARKET], MAPS, SETTINGS) == []
    # A trip inside the bicycle cap is too far for a walker (3 km cap).
    assert rank([agent], inside, "walker", [MARKET], MAPS, SETTINGS) == []


def test_ordering_by_score_then_rating_then_orders() -> None:
    pin = GeoPoint(5.0250, 7.9200)
    close = _agent("close", 5.0301, 7.9200, rating=45)
    farther = _agent("farther", 5.0320, 7.9200, rating=49)
    twin_a = _agent("twin-a", 5.0301, 7.9200, rating=47, orders=10)
    twin_b = _agent("twin-b", 5.0301, 7.9200, rating=47, orders=90)
    order = [m.candidate.ref for m in rank([farther, close, twin_a, twin_b], pin, "walker", [MARKET], MAPS, SETTINGS)]
    assert order == ["twin-b", "twin-a", "close", "farther"]


def test_no_markets_or_no_candidates_means_nobody() -> None:
    pin = GeoPoint(5.02, 7.92)
    assert rank([_agent("a", 5.03, 7.92)], pin, "bicycle", [], MAPS, SETTINGS) == []
    assert rank([], pin, "bicycle", [MARKET], MAPS, SETTINGS) == []


def test_eta_adds_travel_and_shopping_and_rounds_up_to_five() -> None:
    # 1.4 km to market + 2.8 km to the pin by bicycle (14 km/h) = 6 + 12 min, + 20 shopping = 38 → 40.
    assert eta_minutes(1_400, 2_800, "bicycle", SETTINGS) == 40
    assert eta_minutes(0, 0, "walker", SETTINGS) == 20
    assert eta_minutes(0, 1, "motorbike", SETTINGS) == 25


def _item(
    recent: dict[str, tuple[int, bool]],
    counts: dict[str, int],
    uyo: tuple[int, bool] | None,
    older: dict[str, tuple[int, bool]] | None = None,
) -> IndexItem:
    unit = IndexUnit(uuid.uuid4(), UYO, "custard bucket", (), 1000, 0, recent, older or {}, counts, uyo)
    return IndexItem(uuid.uuid4(), "garri", "Garri", (), "staples", False, (unit,))


def test_market_median_needs_three_recent_observations_else_uyo_wide() -> None:
    item = _item({"itam": (300_000, False), "akpan": (340_000, False)}, {"itam": 2, "akpan": 3}, (320_000, False))
    at_itam = item.price("itam", 3)
    at_akpan = item.price("akpan", 3)
    assert at_itam is not None
    assert (at_itam.price_kobo, at_itam.basis) == (320_000, "uyo")  # 2 observations: not enough
    assert at_akpan is not None
    assert (at_akpan.price_kobo, at_akpan.basis) == (340_000, "market")
    unknown_spot = item.price(None, 3)
    assert unknown_spot is not None
    assert unknown_spot.market_slug == UYO


def test_stale_price_only_when_nothing_recent() -> None:
    item = _item({}, {}, None, {"itam": (5_000, False)})
    price = item.price("akpan", 3)
    assert price is not None
    assert price.basis == "stale"
