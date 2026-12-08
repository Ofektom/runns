"""Admin Places (spec phase-3 §3.12): add, edit, hide and unhide the public places that feed
address search, the name under the pin and the tracking street line.

Public places only: streets, estates, churches, schools, junctions. Nothing here reads
orders, so a customer's home can never become a place.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import orjson
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint
from app.catalog.models import Place
from app.catalog.osm import line_length_m, line_middle
from app.catalog.places import shape_wkt
from app.catalog.registry import point_wkt

Kind = Literal["road", "area", "landmark"]


class PlaceError(Exception):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code, self.status = code, status


@dataclass(frozen=True)
class ShapePoint:
    lat: float
    lng: float
    accuracy_m: float | None = None  # set when the point came from the phone's GPS


@dataclass(frozen=True)
class Duplicate:
    id: uuid.UUID
    name: str
    kind: str
    source: str
    hidden: bool
    distance_m: int


def check_shape(kind: Kind, points: Sequence[ShapePoint], settings: SettingsView) -> list[GeoPoint]:
    """Areas and landmarks are one pin; a road is 2 to `places.max_points` points in order.
    A GPS point less accurate than `places.max_gps_accuracy_m` is refused."""
    worst = settings.get_int("places.max_gps_accuracy_m")
    for p in points:
        if p.accuracy_m is not None and p.accuracy_m > worst:
            raise PlaceError("gps_inaccurate", f"That GPS point is only accurate to {round(p.accuracy_m)} m.")
    if kind == "road":
        most = settings.get_int("places.max_points")
        if not 2 <= len(points) <= most:
            raise PlaceError("bad_shape", f"A road needs 2 to {most} points.")
    elif len(points) != 1:
        raise PlaceError("bad_shape", "An area or landmark is one pin.")
    return [GeoPoint(p.lat, p.lng) for p in points]


_DUPLICATES = text(
    """
    SELECT id, name, kind, source, hidden,
           ST_Distance(geom::geography, ST_GeomFromText(:wkt, 4326)::geography) AS dist
    FROM places
    WHERE similarity(lower(name), lower(:name)) >= :similarity
      AND ST_DWithin(geom::geography, ST_GeomFromText(:wkt, 4326)::geography, :distance)
      AND (CAST(:exclude AS uuid) IS NULL OR id <> CAST(:exclude AS uuid))
    ORDER BY dist
    LIMIT 5
    """
)


async def duplicates(
    session: AsyncSession,
    name: str,
    points: Sequence[GeoPoint],
    settings: SettingsView,
    *,
    exclude: uuid.UUID | None = None,
) -> list[Duplicate]:
    """Places with a similar name near the new shape: "A similar place is N m away"."""
    rows = await session.execute(
        _DUPLICATES,
        {
            "name": name,
            "wkt": shape_wkt(points).desc,
            "similarity": float(settings.get("places.duplicate_similarity")),
            "distance": settings.get_int("places.duplicate_distance_m"),
            "exclude": str(exclude) if exclude else None,
        },
    )
    return [Duplicate(r.id, r.name, r.kind, r.source, r.hidden, round(r.dist)) for r in rows]


async def geojson(session: AsyncSession, place: Place) -> dict[str, Any]:
    raw = (await session.execute(select(func.ST_AsGeoJSON(Place.geom)).where(Place.id == place.id))).scalar_one()
    parsed: dict[str, Any] = orjson.loads(raw)
    return parsed


def _apply_shape(place: Place, kind: Kind, points: list[GeoPoint]) -> None:
    place.kind = kind
    place.geom = shape_wkt(points)
    place.point = point_wkt(line_middle(points))


async def add(
    session: AsyncSession,
    *,
    name: str,
    kind: Kind,
    points: Sequence[ShapePoint],
    settings: SettingsView,
    by: str,
    confirm_duplicate: bool = False,
    hide_place_id: uuid.UUID | None = None,
) -> tuple[Place, Place | None]:
    """Add a place. A similar place nearby is refused (409 `possible_duplicate`) unless the
    admin says it's a different place, or chooses to hide that one and save theirs."""
    shape = check_shape(kind, points, settings)
    name = " ".join(name.split())
    hidden_other: Place | None = None
    if hide_place_id is not None:
        hidden_other = await hide(session, hide_place_id, reason=f"Replaced by '{name}'", by=by)
    elif not confirm_duplicate and await duplicates(session, name, shape, settings):
        raise PlaceError("possible_duplicate", "A similar place is close by.", status=409)
    place = Place(name=name[:160], source="admin", admin_locked=True, updated_by=by)
    _apply_shape(place, kind, shape)
    session.add(place)
    await session.flush()
    return place, hidden_other


async def edit(
    session: AsyncSession,
    place_id: uuid.UUID,
    *,
    name: str | None,
    kind: Kind | None,
    points: Sequence[ShapePoint] | None,
    settings: SettingsView,
    by: str,
) -> Place:
    """Edit an admin-added place. OpenStreetMap places can only be hidden. Changing to or
    from a road needs the shape entered again."""
    place = await _get(session, place_id)
    if place.source != "admin":
        raise PlaceError("osm_place", "OpenStreetMap places can be hidden, not edited.", status=403)
    new_kind: Kind = kind or place.kind  # type: ignore[assignment]
    if new_kind != place.kind and "road" in (new_kind, place.kind) and points is None:
        raise PlaceError("shape_needed", "Changing to or from a road needs the shape entered again.")
    if points is not None:
        _apply_shape(place, new_kind, check_shape(new_kind, points, settings))
    else:
        place.kind = new_kind
    if name is not None:
        place.name = " ".join(name.split())[:160]
    place.admin_locked = True
    place.updated_at, place.updated_by = datetime.now(UTC), by
    await session.flush()
    return place


async def hide(session: AsyncSession, place_id: uuid.UUID, *, reason: str | None, by: str) -> Place:
    place = await _get(session, place_id)
    place.hidden, place.is_active, place.hidden_reason = True, False, reason
    place.updated_at, place.updated_by = datetime.now(UTC), by
    await session.flush()
    return place


async def unhide(session: AsyncSession, place_id: uuid.UUID, *, by: str) -> Place:
    place = await _get(session, place_id)
    place.hidden, place.is_active, place.hidden_reason = False, True, None
    place.updated_at, place.updated_by = datetime.now(UTC), by
    await session.flush()
    return place


async def _get(session: AsyncSession, place_id: uuid.UUID) -> Place:
    place = await session.get(Place, place_id, with_for_update=True)
    if place is None:
        raise PlaceError("not_found", "Place not found.", status=404)
    return place


def length_m(points: Sequence[GeoPoint]) -> int:
    return line_length_m(points)
