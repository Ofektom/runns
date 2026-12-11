"""The markets registry: candidates in, admin verification out (internal only).

Customers never see markets. Candidates come from OpenStreetMap (`make import-markets`),
from agents who stay a while somewhere that is not a known market (`find_dwell`), or from
an admin. Each starts `pending`; only an admin's verify makes it `active`, and the admin
types the name and sets the point, so no Google data is ever kept beyond a place_id.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.google_places import PlaceIdLookup, place_id_for_candidate
from app.catalog.maps import GeoPoint, MarketInfo, great_circle_m
from app.catalog.models import UNNAMED_SPOT, Market, community_of, market_display_name
from app.catalog.osm import OsmFeature


class RegistryError(ValueError):
    pass


def point_wkt(p: GeoPoint) -> WKTElement:
    return WKTElement(f"POINT({p.lng} {p.lat})", srid=4326)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:48] or "market"


async def _unique_slug(session: AsyncSession, base: str) -> str:
    slug, n = base, 1
    while (await session.execute(select(Market.id).where(Market.slug == slug))).first() is not None:
        n += 1
        slug = f"{base}-{n}"
    return slug


_NEAR_ANY = text(
    """
    SELECT 1 FROM markets
    WHERE point IS NOT NULL
      AND ST_DWithin(point::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    LIMIT 1
    """
)


async def _near_existing(session: AsyncSession, p: GeoPoint, radius_m: int) -> bool:
    row = await session.execute(_NEAR_ANY, {"lat": p.lat, "lng": p.lng, "radius": radius_m})
    return row.first() is not None


@dataclass
class ImportReport:
    added: int = 0
    skipped_known: int = 0
    skipped_near: int = 0
    notes: list[str] = field(default_factory=list)


async def import_osm_markets(session: AsyncSession, features: Sequence[OsmFeature], radius_m: int) -> ImportReport:
    """Add OpenStreetMap marketplaces as `pending` candidates. Idempotent by OSM id."""
    report = ImportReport()
    for f in features:
        known = await session.execute(select(Market.id).where(Market.source == "osm", Market.external_ref == f.ref))
        if known.first() is not None:
            report.skipped_known += 1
            continue
        if await _near_existing(session, f.point, radius_m):
            report.skipped_near += 1
            continue
        name = f.name or "Unnamed market"
        session.add(
            Market(
                slug=await _unique_slug(session, slugify(f"{name}-osm")),
                name=name,
                point=point_wkt(f.point),
                radius_m=radius_m,
                source="osm",
                external_ref=f.ref,
                status="pending",
                is_active=False,
            )
        )
        await session.flush()
        report.added += 1
    return report


async def add_candidate(
    session: AsyncSession, p: GeoPoint, *, source: str, settings: SettingsView, note: str | None = None
) -> Market | None:
    """A `pending` market at `p`, unless any market (any status) already covers that spot."""
    radius = settings.get_int("markets.default_radius_m")
    if await _near_existing(session, p, radius):
        return None
    market = Market(
        slug=await _unique_slug(session, f"{source}-spot-{uuid.uuid4().hex[:6]}"),
        name=UNNAMED_SPOT,
        point=point_wkt(p),
        radius_m=radius,
        source=source,
        status="pending",
        is_active=False,
        notes=note,
    )
    session.add(market)
    await session.flush()
    return market


async def verify(
    session: AsyncSession,
    market_id: uuid.UUID,
    *,
    community: str,
    proper_name: str | None = None,
    point: GeoPoint,
    radius_m: int,
    admin: str,
) -> Market:
    """Verify (or edit) a market. It is named by its community ("Itam" -> "Itam market"), or
    by its proper name when it has one ("Akpan Andem")."""
    market = await session.get(Market, market_id, with_for_update=True)
    if market is None:
        raise RegistryError("market not found")
    community = community_of(community)
    if len(community) < 2:
        raise RegistryError("a verified market needs its community")
    if not 30 <= radius_m <= 2_000:
        raise RegistryError("radius must be between 30 m and 2 km")
    market.community = community
    market.proper_name = " ".join((proper_name or "").split()) or None
    market.name = market_display_name(market.community, market.proper_name)
    market.point = point_wkt(point)
    market.radius_m = radius_m
    market.status = "active"
    market.is_active = True
    market.verified_by = admin
    market.verified_at = datetime.now(UTC)
    await session.flush()
    return market


async def reject(session: AsyncSession, market_id: uuid.UUID, *, admin: str) -> Market:
    market = await session.get(Market, market_id, with_for_update=True)
    if market is None:
        raise RegistryError("market not found")
    market.status = "rejected"
    market.is_active = False
    market.verified_by = admin
    market.verified_at = datetime.now(UTC)
    await session.flush()
    return market


async def count_by_status(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(Market.status, func.count()).group_by(Market.status))
    return {status: int(n) for status, n in rows.all()}


# ---- agent dwell: a spot an agent shops at that is not a known market ----


@dataclass(frozen=True)
class PositionSample:
    at: datetime
    point: GeoPoint
    accuracy_m: int | None


def _centroid(points: Sequence[GeoPoint]) -> GeoPoint:
    return GeoPoint(sum(p.lat for p in points) / len(points), sum(p.lng for p in points) / len(points))


def inside_any(p: GeoPoint, markets: Sequence[MarketInfo]) -> bool:
    return any(great_circle_m(p, m.point) <= m.radius_m for m in markets)


def find_dwell(
    samples: Sequence[PositionSample], markets: Sequence[MarketInfo], settings: SettingsView
) -> GeoPoint | None:
    """The centre of the first stay of at least `markets.dwell_minutes` within
    `markets.dwell_radius_m`, outside every active market, using only fixes no worse than
    `fraud.max_accuracy_m`. None if there is no such stay."""
    min_seconds = settings.get_int("markets.dwell_minutes") * 60
    radius = settings.get_int("markets.dwell_radius_m")
    max_accuracy = settings.get_int("fraud.max_accuracy_m")
    good = sorted((s for s in samples if s.accuracy_m is not None and s.accuracy_m <= max_accuracy), key=lambda s: s.at)
    start = 0
    for end in range(len(good)):
        window = good[start : end + 1]
        centre = _centroid([s.point for s in window])
        while window and any(great_circle_m(s.point, centre) > radius for s in window):
            start += 1
            window = good[start : end + 1]
            centre = _centroid([s.point for s in window]) if window else centre
        long_enough = len(window) >= 2 and (window[-1].at - window[0].at).total_seconds() >= min_seconds
        if long_enough and not inside_any(centre, markets):
            return centre
    return None


async def record_agent_dwell(
    session: AsyncSession,
    samples: Sequence[PositionSample],
    *,
    agent_ref: str,
    markets: Sequence[MarketInfo],
    settings: SettingsView,
    lookup: PlaceIdLookup | None = None,
) -> Market | None:
    """Turn a long stay outside every active market into a `pending` candidate (source `agent`).

    Phase 4 calls this with an agent's position batches while an order is in `shopping`.
    """
    centre = find_dwell(samples, markets, settings)
    if centre is None:
        return None
    market = await add_candidate(session, centre, source="agent", settings=settings, note=f"dwell by {agent_ref}")
    if market is None:
        return None
    place_id = await place_id_for_candidate(session, lookup, centre, agent_ref=agent_ref, config=settings)
    if place_id:
        clash = await session.execute(
            select(Market.id).where(Market.source == "agent", Market.external_ref == place_id)
        )
        if clash.first() is None:
            market.external_ref = place_id
            await session.flush()
    return market
