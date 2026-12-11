"""Automatic matching: the agents close enough to serve a delivery spot, closest first (4B §3.17).

distance = road(agent → the place the customer named → the pin), or road(agent → pin) with no
place named; road = great circle × `geo.road_factor_bp`. Limits by vehicle in `agents.max_km`
(walker 5, bicycle 10; motorbike null: anywhere, the directory keeps agents to the delivery's
zone). A walker up to `agents.walker_stretch_km` (10) is used only when no walker within 5 km and
no bicycle or motorbike is free, and only after the customer agrees (`Matched.far`). Ties go to
rating, then completed orders. The best is Best match; the customer may pick one of the next few.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint, MapsProvider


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
    distance_m: int  # the score: agent (→ named place) → pin, road metres
    to_pin_m: int  # shown to the customer as "0.6 km away"
    eta_minutes: int
    far: bool = False  # a walker beyond the usual limit: the customer must agree first


def _speed_kmh(settings: SettingsView, vehicle: str) -> float:
    speeds = settings.get("eta.speed_kmh")
    return float(speeds.get(vehicle) or speeds.get("walker") or 12)


def travel_minutes(distance_m: int, vehicle: str, settings: SettingsView) -> float:
    return distance_m / 1000 / _speed_kmh(settings, vehicle) * 60


def eta_minutes(distance_m: int, vehicle: str, settings: SettingsView) -> int:
    """The agent's trip (via the named place) + shopping, rounded up to 5 minutes."""
    minutes = travel_minutes(distance_m, vehicle, settings) + settings.get_int("eta.shopping_minutes_base")
    return max(5, math.ceil(minutes / 5) * 5)


def limit_m(settings: SettingsView, vehicle: str, *, stretch: bool = False) -> int | None:
    """The vehicle's distance limit in metres; None for no limit (motorbike: the whole zone)."""
    caps = settings.get("agents.max_km")
    if vehicle not in caps:
        return 0
    if vehicle == "walker" and stretch:
        return int(float(settings.get("agents.walker_stretch_km")) * 1000)
    return None if caps[vehicle] is None else int(float(caps[vehicle]) * 1000)


def rank(
    candidates: Sequence[Candidate],
    pin: GeoPoint,
    vehicle: str,
    maps: MapsProvider,
    settings: SettingsView,
    *,
    via: GeoPoint | None = None,
    stretch: bool = False,
) -> list[Matched]:
    """Agents within the vehicle's limit, closest first. `stretch` lets walkers go to
    `agents.walker_stretch_km`, marking those past the usual limit `far`."""
    limit = limit_m(settings, vehicle, stretch=stretch)
    usual = limit_m(settings, vehicle)
    ranked: list[Matched] = []
    for c in candidates:
        to_pin = maps.distance_m(c.point, pin)
        distance = maps.distance_m(c.point, via) + maps.distance_m(via, pin) if via is not None else to_pin
        if limit is not None and distance > limit:
            continue
        ranked.append(
            Matched(
                candidate=c,
                distance_m=distance,
                to_pin_m=to_pin,
                eta_minutes=eta_minutes(distance, vehicle, settings),
                far=usual is not None and distance > usual,
            )
        )
    ranked.sort(
        key=lambda m: (m.distance_m, -m.candidate.rating_tenths, -m.candidate.completed_orders, m.candidate.ref)
    )
    return ranked
