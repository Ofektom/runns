"""Load zones and market geofences from a GeoJSON FeatureCollection (`make import-geo FILE=...`).

Each feature needs `properties.kind` ("zone" or "market"), `properties.slug` and
`properties.name`. Zones take Polygon or MultiPolygon; markets take a Polygon. Rows are
upserted by slug, so importing the same file twice changes nothing, and the
placeholder note is cleared once a real boundary is loaded.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Market, Zone, community_of, market_display_name


class GeoImportError(ValueError):
    pass


@dataclass
class GeoImportReport:
    zones_added: int = 0
    zones_updated: int = 0
    markets_added: int = 0
    markets_updated: int = 0
    unchanged: int = 0
    notes: list[str] = field(default_factory=list)


def _features(doc: dict[str, Any]) -> list[dict[str, Any]]:
    if doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise GeoImportError("expected a GeoJSON FeatureCollection")
    features: list[dict[str, Any]] = doc["features"]
    seen: set[tuple[str, str]] = set()
    for i, f in enumerate(features):
        props = f.get("properties") or {}
        kind, slug, name = props.get("kind"), props.get("slug"), props.get("name")
        geom_type = (f.get("geometry") or {}).get("type")
        if kind not in ("zone", "market"):
            raise GeoImportError(f"feature {i}: properties.kind must be 'zone' or 'market'")
        if not slug or not name:
            raise GeoImportError(f"feature {i}: properties.slug and properties.name are required")
        allowed = ("Polygon", "MultiPolygon") if kind == "zone" else ("Polygon",)
        if geom_type not in allowed:
            raise GeoImportError(f"feature {i} ({slug}): a {kind} needs {' or '.join(allowed)}, got {geom_type}")
        if (kind, slug) in seen:
            raise GeoImportError(f"feature {i}: duplicate {kind} slug {slug}")
        seen.add((kind, slug))
    return features


async def import_geojson(session: AsyncSession, doc: dict[str, Any]) -> GeoImportReport:
    features = _features(doc)
    report = GeoImportReport()
    for f in features:
        props, geometry = f["properties"], json.dumps(f["geometry"])
        geom = func.ST_SetSRID(func.ST_GeomFromGeoJSON(geometry), 4326)
        if props["kind"] == "zone":
            geom = func.ST_Multi(geom)
            model: type[Zone] | type[Market] = Zone
            column = Zone.area
        else:
            model = Market
            column = Market.geofence
        valid = (await session.execute(select(func.ST_IsValid(geom)))).scalar_one()
        if not valid:
            raise GeoImportError(f"{props['kind']} {props['slug']}: the polygon is not valid (self-intersecting?)")
        found = (await session.execute(select(model).where(model.slug == props["slug"]))).scalar_one_or_none()
        row = cast("Zone | Market | None", found)
        if row is None:
            extra: dict[str, Any] = {}
            if model is Market:
                # A surveyed boundary loaded by an operator counts as verified.
                extra = {
                    "point": func.ST_Centroid(geom),
                    "source": "admin",
                    "status": "active",
                    "is_active": True,
                    "verified_by": "import-geo",
                    "verified_at": func.now(),
                }
            session.add(model(slug=props["slug"], name=props["name"], **{column.key: geom}, **extra))
            if props["kind"] == "zone":
                report.zones_added += 1
            else:
                report.markets_added += 1
            continue
        same = (await session.execute(select(func.ST_Equals(column, geom)).where(model.id == row.id))).scalar_one()
        # A market stores its display name ("Itam Market" in the file is "Itam market").
        wanted = (
            market_display_name(community_of(props["name"]), row.proper_name)
            if isinstance(row, Market)
            else props["name"]
        )
        if same and row.name == wanted and row.notes is None:
            report.unchanged += 1
            continue
        setattr(row, column.key, geom)
        if isinstance(row, Market):
            row.point = func.ST_Centroid(geom)
        row.name = props["name"]
        row.notes = None
        if props["kind"] == "zone":
            report.zones_updated += 1
        else:
            report.markets_updated += 1
    await session.commit()
    return report
