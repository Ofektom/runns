"""Admin: places for address search, the pin label and the street line (spec phase-3 §3.12).

Every admin role views; owner and ops add, edit and hide. Every change writes `audit_log`
with before and after, the shape as GeoJSON.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

import orjson
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.catalog import place_editor as editor
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint
from app.catalog.models import Place
from app.core.errors import ProblemError

router = APIRouter(prefix="/v1/admin", tags=["admin-places"])

ViewDep = Annotated[AdminUser, Depends(require_roles(*AdminRole))]
EditDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops))]

Kind = Literal["road", "area", "landmark"]
Filter = Literal["all", "road", "area", "landmark", "admin", "hidden"]


class PointIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=10_000)


class PlaceIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    kind: Kind
    points: list[PointIn] = Field(min_length=1, max_length=200)
    confirm_duplicate: bool = False
    hide_place_id: uuid.UUID | None = None


class PlacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    kind: Kind | None = None
    points: list[PointIn] | None = Field(default=None, min_length=1, max_length=200)


class HideIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class DuplicateCheckIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    points: list[PointIn] = Field(min_length=1, max_length=200)
    exclude_id: uuid.UUID | None = None


class DuplicateOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    source: str
    hidden: bool
    distance_m: int


class AdminPlaceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    source: str
    hidden: bool
    hidden_reason: str | None
    admin_locked: bool
    lat: float
    lng: float
    geometry: dict[str, Any]
    updated_at: datetime
    updated_by: str | None


class PlacePage(BaseModel):
    items: list[AdminPlaceOut]
    counts: dict[str, int]


def _points(points: list[PointIn]) -> list[editor.ShapePoint]:
    return [editor.ShapePoint(p.lat, p.lng, p.accuracy_m) for p in points]


def _problem(exc: editor.PlaceError) -> ProblemError:
    return ProblemError(exc.status, "Can't save the place", str(exc), code=exc.code)


async def _out(session: AsyncSession, place: Place) -> AdminPlaceOut:
    row = (
        await session.execute(
            select(func.ST_Y(Place.point), func.ST_X(Place.point), func.ST_AsGeoJSON(Place.geom)).where(
                Place.id == place.id
            )
        )
    ).one()
    return AdminPlaceOut(
        id=place.id,
        name=place.name,
        kind=place.kind,
        source=place.source,
        hidden=place.hidden,
        hidden_reason=place.hidden_reason,
        admin_locked=place.admin_locked,
        lat=float(row[0]),
        lng=float(row[1]),
        geometry=orjson.loads(row[2]),
        updated_at=place.updated_at,
        updated_by=place.updated_by,
    )


def _snapshot(out: AdminPlaceOut) -> dict[str, Any]:
    return {"name": out.name, "kind": out.kind, "hidden": out.hidden, "geometry": out.geometry}


async def _counts(session: AsyncSession) -> dict[str, int]:
    rows = (
        await session.execute(
            select(
                func.count().filter(Place.hidden.is_(False)),
                func.count().filter(Place.kind == "road", Place.hidden.is_(False)),
                func.count().filter(Place.kind == "area", Place.hidden.is_(False)),
                func.count().filter(Place.kind == "landmark", Place.hidden.is_(False)),
                func.count().filter(Place.source == "admin"),
                func.count().filter(Place.hidden.is_(True)),
            )
        )
    ).one()
    return dict(zip(("all", "road", "area", "landmark", "admin", "hidden"), (int(n) for n in rows), strict=True))


@router.get("/places", response_model=PlacePage)
async def list_places(
    _: ViewDep,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=80)] = None,
    show: Filter = "all",
    limit: Annotated[int, Query(ge=1, le=2_000)] = 500,
) -> PlacePage:
    """Places for the list and the map. Hidden places only under the Hidden filter."""
    stmt = select(Place)
    if show == "hidden":
        stmt = stmt.where(Place.hidden.is_(True))
    elif show == "admin":
        stmt = stmt.where(Place.source == "admin")
    else:
        stmt = stmt.where(Place.hidden.is_(False))
        if show != "all":
            stmt = stmt.where(Place.kind == show)
    term = " ".join((q or "").lower().split())
    if term:
        stmt = stmt.where(func.lower(Place.name).op("%")(term) | func.lower(Place.name).contains(term))
        stmt = stmt.order_by(func.similarity(func.lower(Place.name), term).desc())
    else:
        stmt = stmt.order_by(Place.updated_at.desc())
    places = (await session.execute(stmt.limit(limit))).scalars().all()
    return PlacePage(items=[await _out(session, p) for p in places], counts=await _counts(session))


@router.post("/places/check-duplicate", response_model=list[DuplicateOut])
async def check_duplicate(body: DuplicateCheckIn, _: EditDep, session: SessionDep) -> list[DuplicateOut]:
    """The live warning while the form is open: similar names near this shape."""
    found = await editor.duplicates(
        session,
        body.name,
        [GeoPoint(p.lat, p.lng) for p in body.points],
        await load_settings(session),
        exclude=body.exclude_id,
    )
    return [DuplicateOut(**d.__dict__) for d in found]


@router.post("/places", response_model=AdminPlaceOut, status_code=201)
async def add_place(body: PlaceIn, admin: EditDep, session: SessionDep, meta: MetaDep) -> AdminPlaceOut:
    settings = await load_settings(session)
    try:
        place, hidden_other = await editor.add(
            session,
            name=body.name,
            kind=body.kind,
            points=_points(body.points),
            settings=settings,
            by=str(admin.id),
            confirm_duplicate=body.confirm_duplicate,
            hide_place_id=body.hide_place_id,
        )
    except editor.PlaceError as exc:
        if exc.code == "possible_duplicate":
            found = await editor.duplicates(session, body.name, [GeoPoint(p.lat, p.lng) for p in body.points], settings)
            raise ProblemError(
                409,
                "A similar place is close by",
                f"'{found[0].name}' is {found[0].distance_m} m away." if found else str(exc),
                code="possible_duplicate",
                matches=[DuplicateOut(**d.__dict__).model_dump(mode="json") for d in found],
            ) from None
        raise _problem(exc) from None
    out = await _out(session, place)
    if hidden_other is not None:
        audit.record(
            session,
            "place.hidden",
            actor_admin_id=admin.id,
            entity_type="place",
            entity_id=hidden_other.id,
            before={"hidden": False},
            after={"hidden": True, "reason": hidden_other.hidden_reason},
            ip=meta.ip,
            user_agent=meta.user_agent,
        )
    audit.record(
        session,
        "place.added",
        actor_admin_id=admin.id,
        entity_type="place",
        entity_id=place.id,
        after=_snapshot(out),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return out


@router.patch("/places/{place_id}", response_model=AdminPlaceOut)
async def edit_place(
    place_id: uuid.UUID, body: PlacePatch, admin: EditDep, session: SessionDep, meta: MetaDep
) -> AdminPlaceOut:
    existing = await session.get(Place, place_id)
    if existing is None:
        raise ProblemError(404, "Place not found")
    before = _snapshot(await _out(session, existing))
    try:
        place = await editor.edit(
            session,
            place_id,
            name=body.name,
            kind=body.kind,
            points=_points(body.points) if body.points is not None else None,
            settings=await load_settings(session),
            by=str(admin.id),
        )
    except editor.PlaceError as exc:
        raise _problem(exc) from None
    out = await _out(session, place)
    audit.record(
        session,
        "place.edited",
        actor_admin_id=admin.id,
        entity_type="place",
        entity_id=place.id,
        before=before,
        after=_snapshot(out),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return out


async def _set_hidden(
    session: AsyncSession, admin: AdminUser, meta: Any, place_id: uuid.UUID, *, hidden: bool, reason: str | None
) -> AdminPlaceOut:
    try:
        if hidden:
            place = await editor.hide(session, place_id, reason=reason, by=str(admin.id))
        else:
            place = await editor.unhide(session, place_id, by=str(admin.id))
    except editor.PlaceError as exc:
        raise _problem(exc) from None
    out = await _out(session, place)
    audit.record(
        session,
        "place.hidden" if hidden else "place.unhidden",
        actor_admin_id=admin.id,
        entity_type="place",
        entity_id=place.id,
        before={"hidden": not hidden},
        after={"hidden": hidden, "reason": reason},
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return out


@router.post("/places/{place_id}/hide", response_model=AdminPlaceOut)
async def hide_place(
    place_id: uuid.UUID, admin: EditDep, session: SessionDep, meta: MetaDep, body: HideIn | None = None
) -> AdminPlaceOut:
    return await _set_hidden(session, admin, meta, place_id, hidden=True, reason=body.reason if body else None)


@router.post("/places/{place_id}/unhide", response_model=AdminPlaceOut)
async def unhide_place(place_id: uuid.UUID, admin: EditDep, session: SessionDep, meta: MetaDep) -> AdminPlaceOut:
    return await _set_hidden(session, admin, meta, place_id, hidden=False, reason=None)
