"""Customer search and reverse lookup over our own `places` table (never markets).

OpenStreetMap names are imported once (`make import-places`); admins add landmarks. With so
few street names mapped in Uyo, dragging the pin plus a landmark stays the main way to set
a delivery spot; search only moves the map. LocationIQ is an optional fallback for search
(`GEOCODER_PROVIDER=locationiq`), asked only when our table has no hit.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

import httpx
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.maps import GeoPoint
from app.catalog.models import Place
from app.catalog.osm import OsmFeature, place_kind
from app.catalog.registry import point_wkt
from app.core.config import Settings

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class PlaceHit:
    name: str
    kind: str
    point: GeoPoint
    distance_m: int | None = None


@dataclass
class PlacesImportReport:
    added: int = 0
    unchanged: int = 0
    notes: list[str] = field(default_factory=list)


async def import_osm_places(session: AsyncSession, features: Sequence[OsmFeature]) -> PlacesImportReport:
    report = PlacesImportReport()
    for f in features:
        if not f.name:
            continue
        known = await session.execute(select(Place.id).where(Place.source == "osm", Place.external_ref == f.ref))
        if known.first() is not None:
            report.unchanged += 1
            continue
        wkt = point_wkt(f.point)
        session.add(
            Place(
                name=f.name[:160],
                kind=place_kind(f.tags),
                point=wkt,
                geom=wkt,
                source="osm",
                external_ref=f.ref,
                osm_id=f.ref,
            )
        )
        report.added += 1
    await session.flush()
    return report


# One row per distinct name: the closest occurrence (a road is many OSM ways).
_SEARCH = text(
    """
    SELECT DISTINCT ON (lower(name)) name, kind, ST_Y(point) AS lat, ST_X(point) AS lng,
           similarity(lower(name), CAST(:q AS text)) AS score,
           CASE WHEN CAST(:lat AS float8) IS NULL THEN NULL ELSE
             ST_Distance(point::geography,
               ST_SetSRID(ST_MakePoint(CAST(:lng AS float8), CAST(:lat AS float8)), 4326)::geography) END AS dist
    FROM places
    WHERE is_active AND (lower(name) % CAST(:q AS text) OR lower(name) LIKE '%' || CAST(:q AS text) || '%')
    ORDER BY lower(name), dist NULLS LAST
    """
)

_REVERSE = text(
    """
    SELECT name, kind, ST_Y(point) AS lat, ST_X(point) AS lng,
           ST_Distance(point::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography) AS dist
    FROM places
    WHERE is_active AND kind IN ('area', 'landmark', 'road')
      AND ST_DWithin(point::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    ORDER BY CASE kind WHEN 'area' THEN 0 WHEN 'landmark' THEN 1 ELSE 2 END, dist
    LIMIT 1
    """
)


async def search(session: AsyncSession, q: str, near: GeoPoint | None, *, limit: int = 8) -> list[PlaceHit]:
    q = " ".join(q.lower().split())[:80]
    if len(q) < 2:
        return []
    params = {"q": q, "lat": near.lat if near else None, "lng": near.lng if near else None}
    rows = (await session.execute(_SEARCH, params)).all()
    ranked = sorted(rows, key=lambda r: (-float(r.score), float(r.dist) if r.dist is not None else 0.0))
    return [
        PlaceHit(r.name, r.kind, GeoPoint(float(r.lat), float(r.lng)), round(r.dist) if r.dist is not None else None)
        for r in ranked[:limit]
    ]


async def reverse(session: AsyncSession, p: GeoPoint, *, radius_m: int = 800) -> PlaceHit | None:
    row = (await session.execute(_REVERSE, {"lat": p.lat, "lng": p.lng, "radius": radius_m})).first()
    if row is None:
        return None
    return PlaceHit(row.name, row.kind, GeoPoint(float(row.lat), float(row.lng)), round(row.dist))


class Geocoder(Protocol):
    async def search(self, q: str, near: GeoPoint | None) -> list[PlaceHit]: ...


class LocationIqGeocoder:
    """Optional fallback. Bounded to the Nigeria country code; results are never stored."""

    def __init__(
        self, api_key: str, base_url: str, timeout: float, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._key, self._base, self._timeout, self._transport = api_key, base_url.rstrip("/"), timeout, transport

    async def search(self, q: str, near: GeoPoint | None) -> list[PlaceHit]:
        params: dict[str, str | int] = {"key": self._key, "q": q, "format": "json", "countrycodes": "ng", "limit": 5}
        if near is not None:
            # A ~20 km box around the customer, preferred but not exclusive.
            d = 0.18
            params["viewbox"] = f"{near.lng - d},{near.lat + d},{near.lng + d},{near.lat - d}"
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            response = await client.get(f"{self._base}/search", params=params)
        if response.status_code != 200:
            log.warning("geocoder_failed", status=response.status_code)
            return []
        hits = []
        for r in response.json():
            name = str(r.get("display_name", "")).split(",")[0].strip()
            if name:
                hits.append(PlaceHit(name, "area", GeoPoint(float(r["lat"]), float(r["lon"]))))
        return hits


def geocoder_from_settings(settings: Settings) -> Geocoder | None:
    if settings.geocoder_provider == "locationiq" and settings.locationiq_api_key is not None:
        return LocationIqGeocoder(
            settings.locationiq_api_key.get_secret_value(), settings.locationiq_base_url, settings.maps_timeout_seconds
        )
    return None
