"""Automatic matching (4B §3.17): distance via the named place, per-vehicle limits, the walker
stretch, ordering, ETA; price basis by area."""

from __future__ import annotations

import uuid

from app.catalog.config_store import default_settings
from app.catalog.maps import GeoPoint, StraightLineMaps
from app.catalog.price_index import UYO, IndexItem, IndexUnit
from app.dispatch.matching import Candidate, eta_minutes, rank

SETTINGS = default_settings()
MAPS = StraightLineMaps.from_settings(SETTINGS)


def _agent(ref: str, lat: float, lng: float, rating: int = 48, orders: int = 50) -> Candidate:
    return Candidate(ref, ref.title(), ref[:2].upper(), None, rating, orders, None, GeoPoint(lat, lng))


def _pin_at_road_m(origin: GeoPoint, road_m: int) -> GeoPoint:
    """A point due north of `origin` whose road distance (straight × 1.3) is `road_m`."""
    straight = road_m * 10_000 / SETTINGS.get_int("geo.road_factor_bp")
    return GeoPoint(origin.lat + straight / 111_195, origin.lng)


def test_distance_is_agent_to_pin_or_through_the_named_place() -> None:
    pin = GeoPoint(5.0200, 7.9200)
    near = _agent("near", 5.0305, 7.9200)
    [direct] = rank([near], pin, "bicycle", MAPS, SETTINGS)
    assert direct.distance_m == direct.to_pin_m == MAPS.distance_m(near.point, pin)
    place = GeoPoint(5.0250, 7.9300)
    [via] = rank([near], pin, "bicycle", MAPS, SETTINGS, via=place)
    assert via.distance_m == MAPS.distance_m(near.point, place) + MAPS.distance_m(place, pin)
    assert via.to_pin_m == direct.to_pin_m  # the card still says how far the agent is from you


def test_limits_walker_5_bicycle_10_motorbike_none() -> None:
    origin = GeoPoint(5.0300, 7.9200)
    agent = _agent("x", origin.lat, origin.lng)
    for vehicle, km in (("walker", 5), ("bicycle", 10)):
        inside = _pin_at_road_m(origin, km * 1000 - 20)
        outside = _pin_at_road_m(origin, km * 1000 + 20)
        assert [m.candidate.ref for m in rank([agent], inside, vehicle, MAPS, SETTINGS)] == ["x"], vehicle
        assert rank([agent], outside, vehicle, MAPS, SETTINGS) == [], vehicle
    # Motorbike: no distance limit (the directory keeps agents inside the delivery's zone).
    far = _pin_at_road_m(origin, 25_000)
    assert [m.candidate.ref for m in rank([agent], far, "motorbike", MAPS, SETTINGS)] == ["x"]


def test_walker_stretch_reaches_10_km_and_marks_far() -> None:
    origin = GeoPoint(5.0300, 7.9200)
    agent = _agent("w", origin.lat, origin.lng)
    seven = _pin_at_road_m(origin, 7_000)
    assert rank([agent], seven, "walker", MAPS, SETTINGS) == []
    [m] = rank([agent], seven, "walker", MAPS, SETTINGS, stretch=True)
    assert m.far
    near = _pin_at_road_m(origin, 3_000)
    [close] = rank([agent], near, "walker", MAPS, SETTINGS, stretch=True)
    assert not close.far
    assert rank([agent], _pin_at_road_m(origin, 10_020), "walker", MAPS, SETTINGS, stretch=True) == []


def test_ordering_by_distance_then_rating_then_orders() -> None:
    pin = GeoPoint(5.0250, 7.9200)
    close = _agent("close", 5.0301, 7.9200, rating=45)
    farther = _agent("farther", 5.0320, 7.9200, rating=49)
    twin_a = _agent("twin-a", 5.0301, 7.9200, rating=47, orders=10)
    twin_b = _agent("twin-b", 5.0301, 7.9200, rating=47, orders=90)
    order = [m.candidate.ref for m in rank([farther, close, twin_a, twin_b], pin, "walker", MAPS, SETTINGS)]
    assert order == ["twin-b", "twin-a", "close", "farther"]


def test_no_candidates_means_nobody() -> None:
    assert rank([], GeoPoint(5.02, 7.92), "bicycle", MAPS, SETTINGS) == []


def test_eta_adds_travel_and_shopping_and_rounds_up_to_five() -> None:
    # 4.2 km by bicycle (14 km/h) = 18 min, + 20 shopping = 38 → 40.
    assert eta_minutes(4_200, "bicycle", SETTINGS) == 40
    assert eta_minutes(0, "walker", SETTINGS) == 20
    assert eta_minutes(1, "motorbike", SETTINGS) == 25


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
