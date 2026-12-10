"""Distances and market locations behind `MapsProvider`.

Phase 2 uses the straight line (great-circle) distance × `geo.road_factor_bp`. A routing
provider can replace it later behind the same interface without touching run types.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import seed_data
from app.catalog.config_store import SettingsView

EARTH_RADIUS_M = 6_371_008.8  # mean Earth radius (IUGG)
_SEED_NAMESPACE = uuid.UUID("6f0c2b9e-6a43-4f4e-9d1e-2a3c5b7d9e10")


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lng: float


@dataclass(frozen=True)
class MarketInfo:
    id: uuid.UUID
    slug: str
    name: str
    point: GeoPoint  # the market's centre
    radius_m: int = 150


def market_at(point: GeoPoint, markets: Sequence[MarketInfo]) -> MarketInfo | None:
    """The known market this point is inside (within its radius), nearest first."""
    inside = [m for m in markets if great_circle_m(point, m.point) <= m.radius_m]
    return min(inside, key=lambda m: great_circle_m(point, m.point)) if inside else None


class MapsProvider(Protocol):
    def distance_m(self, a: GeoPoint, b: GeoPoint) -> int: ...


def great_circle_m(a: GeoPoint, b: GeoPoint) -> float:
    phi1, phi2 = math.radians(a.lat), math.radians(b.lat)
    dphi = phi2 - phi1
    dlmb = math.radians(b.lng - a.lng)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


class StraightLineMaps:
    """Road distance ≈ straight line × road factor (basis points, 13,000 = × 1.3)."""

    def __init__(self, road_factor_bp: int) -> None:
        self.road_factor_bp = road_factor_bp

    @classmethod
    def from_settings(cls, settings: SettingsView) -> StraightLineMaps:
        return cls(settings.get_int("geo.road_factor_bp"))

    def distance_m(self, a: GeoPoint, b: GeoPoint) -> int:
        return round(great_circle_m(a, b) * self.road_factor_bp / 10_000)


class NoActiveMarket(LookupError):
    """No active market can serve this order (none at all, or the chosen one was retired)."""


def nearest(markets: tuple[MarketInfo, ...], point: GeoPoint, maps: MapsProvider) -> tuple[MarketInfo, int]:
    if not markets:
        raise NoActiveMarket("no active market")
    return min(((m, maps.distance_m(m.point, point)) for m in markets), key=lambda pair: (pair[1], pair[0].slug))


_LOAD_MARKETS = text(
    """
    SELECT id, slug, name, ST_Y(point) AS lat, ST_X(point) AS lng, radius_m
    FROM markets WHERE status = 'active' ORDER BY slug
    """
)


async def load_markets(session: AsyncSession) -> tuple[MarketInfo, ...]:
    rows = (await session.execute(_LOAD_MARKETS)).all()
    return tuple(MarketInfo(r.id, r.slug, r.name, GeoPoint(float(r.lat), float(r.lng)), int(r.radius_m)) for r in rows)


def sample_markets() -> tuple[MarketInfo, ...]:
    """The seeded markets in memory (pure unit tests and contract samples)."""
    return tuple(
        MarketInfo(uuid.uuid5(_SEED_NAMESPACE, m["slug"]), m["slug"], m["name"], GeoPoint(m["lat"], m["lng"]))
        for m in sorted(seed_data.MARKETS, key=lambda m: str(m["slug"]))
    )


_ZONE_FOR = text(
    """
    SELECT id FROM zones
    WHERE is_active AND ST_Contains(area, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326))
    ORDER BY slug LIMIT 1
    """
)


async def zone_for(session: AsyncSession, point: GeoPoint) -> uuid.UUID | None:
    """The active delivery zone containing the point, or None when it is outside them all."""
    value = (await session.execute(_ZONE_FOR, {"lat": point.lat, "lng": point.lng})).scalar_one_or_none()
    return value if isinstance(value, uuid.UUID) else None


async def basis_market(session: AsyncSession, lat: float | None, lng: float | None) -> str | None:
    """The market whose prices estimate items for a delivery spot (internal; never shown):
    the nearest active one, or None for Uyo-wide prices when the spot isn't known yet."""
    if lat is None or lng is None:
        return None
    markets = await load_markets(session)
    if not markets:
        return None
    point = GeoPoint(lat, lng)
    return min(markets, key=lambda m: (great_circle_m(m.point, point), m.slug)).slug
