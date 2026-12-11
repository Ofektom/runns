"""Where an agent is, for check-in and purchases (4B §3.17, founder 10 Dec 2026).

GPS decides only one thing: an agent much farther from the delivery spot than their vehicle's
limit can't check in, so no money goes out. The limit is `agents.max_km` plus `checkin.slack_km`
(a market or shop just outside still works); for a walker the customer agreed to, the stretch
`agents.walker_stretch_km`; for a motorbike (no limit), being inside the delivery's zone.

Everything else is a label, recorded and never a gate:
- `market`: inside a known market;
- `named_place`: within `checkin.place_radius_m` of the place the customer named;
- `known_place`: within `checkin.known_place_radius_m` of a landmark in the places directory;
- `elsewhere`: none of these.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint, StraightLineMaps, great_circle_m, load_markets, market_at, zone_for
from app.orders.models import Order

PlaceKind = Literal["market", "named_place", "known_place", "elsewhere"]

_LANDMARK_NEAR = text(
    """
    SELECT name FROM places
    WHERE NOT hidden AND kind = 'landmark'
      AND ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    ORDER BY ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography)
    LIMIT 1
    """
)


@dataclass(frozen=True)
class Where:
    kind: PlaceKind
    name: str | None

    def as_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name}


def _point(order: Order, key: str) -> GeoPoint | None:
    place = (order.details or {}).get(key)
    if isinstance(place, dict) and place.get("lat") is not None and place.get("lng") is not None:
        return GeoPoint(float(place["lat"]), float(place["lng"]))
    return None


def named_place(order: Order) -> tuple[GeoPoint, str] | None:
    """The place the customer asked the items to be bought from, with its label."""
    point = _point(order, "buy_from")
    if point is None:
        return None
    return point, str((order.details or {}).get("buy_from", {}).get("label") or "the place you named")


async def too_far(session: AsyncSession, order: Order, here: GeoPoint, settings: SettingsView) -> int | None:
    """The agent's road distance to the delivery when it's past their check-in limit, else None."""
    from app.dispatch.matching import limit_m

    drop = _point(order, "delivery")
    if drop is None or order.vehicle_class is None:
        return None
    distance = StraightLineMaps.from_settings(settings).distance_m(here, drop)
    stretch = order.vehicle_class == "walker" and bool(order.agent_preference.get("far_ok"))
    limit = limit_m(settings, order.vehicle_class, stretch=stretch)
    if limit is None:  # no distance limit (motorbike): inside the delivery's zone
        inside = order.zone_id is not None and await zone_for(session, here) == order.zone_id
        return None if inside else distance
    slack = int(float(settings.get("checkin.slack_km")) * 1000)
    return distance if distance > limit + slack else None


async def where(session: AsyncSession, order: Order, here: GeoPoint, settings: SettingsView) -> Where:
    market = market_at(here, await load_markets(session))
    if market is not None:
        return Where("market", market.name)
    named = named_place(order)
    if named is not None and great_circle_m(here, named[0]) <= settings.get_int("checkin.place_radius_m"):
        return Where("named_place", named[1])
    radius = settings.get_int("checkin.known_place_radius_m")
    landmark = (await session.execute(_LANDMARK_NEAR, {"lat": here.lat, "lng": here.lng, "radius": radius})).scalar()
    if landmark is not None:
        return Where("known_place", str(landmark))
    return Where("elsewhere", None)
