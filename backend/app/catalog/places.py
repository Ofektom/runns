"""Customer search and reverse lookup over our own `places` table (never markets).

OpenStreetMap names are imported once (`make import-places`); admins add landmarks. With so
few street names mapped in Uyo, dragging the pin plus a landmark stays the main way to set
a delivery spot; search only moves the map. LocationIQ is an optional fallback for search
(`GEOCODER_PROVIDER=locationiq`), asked only when our table has no hit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

import httpx
import structlog
from geoalchemy2 import WKTElement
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
    updated: int = 0
    unchanged: int = 0
    notes: list[str] = field(default_factory=list)


def shape_wkt(points: Sequence[GeoPoint]) -> WKTElement:
    """One point, or a LineString through the points in the order given."""
    if len(points) == 1:
        return point_wkt(points[0])
    coords = ", ".join(f"{p.lng} {p.lat}" for p in points)
    return WKTElement(f"LINESTRING({coords})", srid=4326)


async def import_osm_places(session: AsyncSession, features: Sequence[OsmFeature]) -> PlacesImportReport:
    """Add new OpenStreetMap places and refresh known ones, matched on `osm_id`. A re-import
    never un-hides a place and never touches one an admin has edited (`admin_locked`)."""
    report = PlacesImportReport()
    for f in features:
        if not f.name:
            continue
        shape = shape_wkt(f.line) if f.line else point_wkt(f.point)
        known = (
            await session.execute(
                select(Place).where(Place.source == "osm", (Place.osm_id == f.ref) | (Place.external_ref == f.ref))
            )
        ).scalar_one_or_none()
        if known is None:
            session.add(
                Place(
                    name=f.name[:160],
                    kind=place_kind(f.tags),
                    point=point_wkt(f.point),
                    geom=shape,
                    source="osm",
                    external_ref=f.ref,
                    osm_id=f.ref,
                )
            )
            report.added += 1
            continue
        if known.admin_locked:
            report.unchanged += 1
            continue
        known.name, known.kind, known.osm_id = f.name[:160], place_kind(f.tags), f.ref
        known.point, known.geom = point_wkt(f.point), shape
        known.updated_at, known.updated_by = datetime.now(UTC), "import"
        report.updated += 1
    await session.flush()
    return report


# One row per distinct name: the closest occurrence (a road is many OSM ways).
_SEARCH = text(
    """
    SELECT DISTINCT ON (lower(name)) name, kind, ST_Y(point) AS lat, ST_X(point) AS lng,
           similarity(lower(name), CAST(:q AS text)) AS score,
           CASE WHEN CAST(:lat AS float8) IS NULL THEN NULL ELSE
             ST_Distance(geom::geography,
               ST_SetSRID(ST_MakePoint(CAST(:lng AS float8), CAST(:lat AS float8)), 4326)::geography) END AS dist
    FROM places
    WHERE NOT hidden AND (lower(name) % CAST(:q AS text) OR lower(name) LIKE '%' || CAST(:q AS text) || '%'
                          OR lower(name) ~ ANY(CAST(:words AS text[])))
    ORDER BY lower(name), dist NULLS LAST
    """
)

# Active markets by display name, community or proper name ("Itam" finds "Itam market"), so
# "Buy from a specific place?" and admin search find them (founder, 11 Dec 2026).
_SEARCH_MARKETS = text(
    """
    SELECT name, 'market' AS kind, ST_Y(point) AS lat, ST_X(point) AS lng,
           GREATEST(similarity(lower(name), CAST(:q AS text)), similarity(lower(community), CAST(:q AS text)),
                    similarity(lower(COALESCE(proper_name, '')), CAST(:q AS text))) AS score,
           CASE WHEN CAST(:lat AS float8) IS NULL THEN NULL ELSE
             ST_Distance(point::geography,
               ST_SetSRID(ST_MakePoint(CAST(:lng AS float8), CAST(:lat AS float8)), 4326)::geography) END AS dist
    FROM markets
    WHERE status = 'active' AND point IS NOT NULL
      AND (lower(name) % CAST(:q AS text) OR lower(name) LIKE '%' || CAST(:q AS text) || '%'
           OR lower(community) LIKE '%' || CAST(:q AS text) || '%'
           OR lower(COALESCE(proper_name, '')) LIKE '%' || CAST(:q AS text) || '%'
           OR lower(name) ~ ANY(CAST(:words AS text[])))
    """
)

_REVERSE = text(
    """
    SELECT name, kind, ST_Y(point) AS lat, ST_X(point) AS lng,
           ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography) AS dist
    FROM places
    WHERE NOT hidden AND kind IN ('area', 'landmark', 'road')
      AND ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    ORDER BY CASE kind WHEN 'area' THEN 0 WHEN 'landmark' THEN 1 ELSE 2 END, dist
    LIMIT 1
    """
)


# Words that describe a kind of place, not which one: they never decide the ranking (4B 0.16:
# "Ifa small junction" picked "Shelter junction keke bus stop" over "Ifa Atai Street").
COMMON_WORDS = frozenset(
    {
        "junction",
        "junc",
        "jn",
        "jnct",
        "bus",
        "stop",
        "busstop",
        "park",
        "keke",
        "street",
        "st",
        "road",
        "rd",
        "close",
        "avenue",
        "ave",
        "lane",
        "way",
        "estate",
        "area",
        "by",
        "the",
        "and",
        "of",
        "at",
        "in",
        "small",
        "big",
        "new",
        "old",
        "near",
        "opposite",
        "opp",
        "beside",
        "behind",
        "off",
        "along",
    }
)


def distinctive_words(q: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", q) if len(w) >= 2 and w not in COMMON_WORDS]


async def search(session: AsyncSession, q: str, near: GeoPoint | None, *, limit: int = 8) -> list[PlaceHit]:
    q = " ".join(q.lower().split())[:80]
    if len(q) < 2:
        return []
    words = distinctive_words(q)
    params = {
        "q": q,
        "lat": near.lat if near else None,
        "lng": near.lng if near else None,
        "words": [rf"\m{w}" for w in words],  # Postgres: at the start of a word
    }
    rows = [*(await session.execute(_SEARCH, params)).all(), *(await session.execute(_SEARCH_MARKETS, params)).all()]

    def matched(name: str) -> int:
        return sum(1 for w in words if re.search(rf"\b{w}", name.lower()))

    # Names carrying more of the query's distinctive words first; then similarity, then distance.
    ranked = sorted(
        rows,
        key=lambda r: (-matched(r.name), -float(r.score), float(r.dist) if r.dist is not None else 0.0),
    )
    unique, seen = [], set()  # a market may be in places too: one row per name
    for r in ranked:
        if r.name.lower() not in seen:
            seen.add(r.name.lower())
            unique.append(r)
    return [
        PlaceHit(r.name, r.kind, GeoPoint(float(r.lat), float(r.lng)), round(r.dist) if r.dist is not None else None)
        for r in unique[:limit]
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
