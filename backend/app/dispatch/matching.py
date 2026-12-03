"""Automatic matching: the agents close enough to serve a delivery spot, best first.

score = road(agent → the agent's nearest active market) + road(that market → the pin),
road = great circle × `geo.road_factor_bp`. Anyone whose score passes the vehicle's hard
cap (`agents.max_km.{vehicle}`) is never offered. The best-scored agent is Best match; the
customer may also pick one of the next few. The chosen agent's market becomes the order's
internal shopping area (customers never see it).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint, MapsProvider, MarketInfo, nearest


@dataclass(frozen=True)
class Candidate:
    """An online, verified agent who can do this vehicle (from the AgentDirectory)."""

    ref: str
    first_name: str
    initials: str
    photo_public_id: str | None
    rating_tenths: int
    completed_orders: int
    badge: str | None
    point: GeoPoint
    is_sample: bool = False


@dataclass(frozen=True)
class Matched:
    candidate: Candidate
    market: MarketInfo  # the agent's nearest active market: the shopping area if chosen
    to_market_m: int
    market_to_pin_m: int
    to_pin_m: int  # shown to the customer as "0.6 km away"
    eta_minutes: int

    @property
    def score_m(self) -> int:
        return self.to_market_m + self.market_to_pin_m


def _speed_kmh(settings: SettingsView, vehicle: str) -> float:
    speeds = settings.get("eta.speed_kmh")
    return float(speeds.get(vehicle) or speeds.get("walker") or 12)


def travel_minutes(distance_m: int, vehicle: str, settings: SettingsView) -> float:
    return distance_m / 1000 / _speed_kmh(settings, vehicle) * 60


def eta_minutes(to_market_m: int, market_to_pin_m: int, vehicle: str, settings: SettingsView) -> int:
    """Agent to market + shopping + market to the pin, rounded up to 5 minutes."""
    minutes = (
        travel_minutes(to_market_m, vehicle, settings)
        + settings.get_int("eta.shopping_minutes_base")
        + travel_minutes(market_to_pin_m, vehicle, settings)
    )
    return max(5, math.ceil(minutes / 5) * 5)


def cap_m(settings: SettingsView, vehicle: str) -> int:
    caps = settings.get("agents.max_km")
    return int(float(caps[vehicle]) * 1000) if vehicle in caps else 0


def rank(
    candidates: Sequence[Candidate],
    pin: GeoPoint,
    vehicle: str,
    markets: Sequence[MarketInfo],
    maps: MapsProvider,
    settings: SettingsView,
) -> list[Matched]:
    if not markets:
        return []
    limit = cap_m(settings, vehicle)
    ranked: list[Matched] = []
    for c in candidates:
        market, to_market = nearest(tuple(markets), c.point, maps)
        to_pin = maps.distance_m(market.point, pin)
        if to_market + to_pin > limit:
            continue
        ranked.append(
            Matched(
                candidate=c,
                market=market,
                to_market_m=to_market,
                market_to_pin_m=to_pin,
                to_pin_m=maps.distance_m(c.point, pin),
                eta_minutes=eta_minutes(to_market, to_pin, vehicle, settings),
            )
        )
    ranked.sort(key=lambda m: (m.score_m, -m.candidate.rating_tenths, -m.candidate.completed_orders, m.candidate.ref))
    return ranked


def nearest_market_to(pin: GeoPoint, markets: Sequence[MarketInfo], maps: MapsProvider) -> tuple[MarketInfo, int]:
    """The basis for "from" fees before an agent is chosen."""
    return nearest(tuple(markets), pin, maps)
