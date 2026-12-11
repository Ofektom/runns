"""Admin: the markets registry (verify or reject candidates, add a market) and fraud flags."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.catalog import registry
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint
from app.catalog.models import Market
from app.core.errors import ProblemError
from app.orders.models import Order, OrderFlag

router = APIRouter(prefix="/v1/admin", tags=["admin-markets"])

OpsDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops))]


class MarketOut(BaseModel):
    id: uuid.UUID
    name: str  # display name: proper name, else "{community} market"
    community: str
    proper_name: str | None
    status: str
    source: str
    has_place_id: bool
    lat: float | None
    lng: float | None
    radius_m: int
    notes: str | None
    verified_by: str | None
    created_at: datetime


class MarketPage(BaseModel):
    items: list[MarketOut]
    counts: dict[str, int]


class VerifyIn(BaseModel):
    community: str = Field(min_length=2, max_length=120, description='Where the market is, e.g. "Itam"')
    proper_name: str | None = Field(
        default=None, max_length=120, description='Only when it has a name of its own, e.g. "Akpan Andem"'
    )
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_m: int = Field(ge=30, le=2_000)


def _market_out(m: Market, lat: float | None, lng: float | None) -> MarketOut:
    return MarketOut(
        id=m.id,
        name=m.name,
        community=m.community,
        proper_name=m.proper_name,
        status=m.status,
        source=m.source,
        has_place_id=m.source in ("google", "agent") and bool(m.external_ref),
        lat=lat,
        lng=lng,
        radius_m=m.radius_m,
        notes=m.notes,
        verified_by=m.verified_by,
        created_at=m.created_at,
    )


@router.get("/markets", response_model=MarketPage)
async def list_markets(
    _: OpsDep,
    session: SessionDep,
    status: Literal["pending", "active", "rejected"] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> MarketPage:
    rows = (
        await session.execute(
            select(Market, func.ST_Y(Market.point), func.ST_X(Market.point))
            .where(Market.status == status)
            .order_by(Market.created_at.desc())
            .limit(limit)
        )
    ).all()
    items = [_market_out(m, lat, lng) for m, lat, lng in rows]
    return MarketPage(items=items, counts=await registry.count_by_status(session))


@router.post("/markets", response_model=MarketOut, status_code=201)
async def add_market(body: VerifyIn, admin: OpsDep, session: SessionDep, meta: MetaDep) -> MarketOut:
    """An admin adds a market they know: active straight away."""
    settings = await load_settings(session)
    point = GeoPoint(body.lat, body.lng)
    market = await registry.add_candidate(session, point, source="admin", settings=settings)
    if market is None:
        raise ProblemError(409, "Already known", "A market already covers that spot. Verify that one instead.")
    market = await registry.verify(
        session,
        market.id,
        community=body.community,
        proper_name=body.proper_name,
        point=point,
        radius_m=body.radius_m,
        admin=str(admin.id),
    )
    audit.record(
        session,
        "market.added",
        actor_admin_id=admin.id,
        entity_type="market",
        entity_id=market.id,
        after=body.model_dump(),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return _market_out(market, body.lat, body.lng)


@router.post("/markets/{market_id}/verify", response_model=MarketOut)
async def verify_market(
    market_id: uuid.UUID, body: VerifyIn, admin: OpsDep, session: SessionDep, meta: MetaDep
) -> MarketOut:
    try:
        market = await registry.verify(
            session,
            market_id,
            community=body.community,
            proper_name=body.proper_name,
            point=GeoPoint(body.lat, body.lng),
            radius_m=body.radius_m,
            admin=str(admin.id),
        )
    except registry.RegistryError as exc:
        raise ProblemError(404 if "not found" in str(exc) else 422, "Cannot verify", str(exc)) from exc
    audit.record(
        session,
        "market.verified",
        actor_admin_id=admin.id,
        entity_type="market",
        entity_id=market.id,
        after=body.model_dump(),
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return _market_out(market, body.lat, body.lng)


@router.post("/markets/{market_id}/reject", response_model=MarketOut)
async def reject_market(market_id: uuid.UUID, admin: OpsDep, session: SessionDep, meta: MetaDep) -> MarketOut:
    try:
        market = await registry.reject(session, market_id, admin=str(admin.id))
    except registry.RegistryError as exc:
        raise ProblemError(404, "Not found", str(exc)) from exc
    audit.record(
        session,
        "market.rejected",
        actor_admin_id=admin.id,
        entity_type="market",
        entity_id=market.id,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return _market_out(market, None, None)


# ---- fraud flags ----


class FlagOut(BaseModel):
    id: uuid.UUID
    order_code: str
    kind: str
    evidence: dict[str, Any]
    status: str
    created_at: datetime


class FlagReview(BaseModel):
    decision: Literal["cleared", "confirmed"]


@router.get("/order-flags", response_model=list[FlagOut])
async def list_flags(
    _: OpsDep, session: SessionDep, status: Literal["open", "cleared", "confirmed"] = "open"
) -> list[FlagOut]:
    rows = (
        await session.execute(
            select(OrderFlag, Order.code)
            .join(Order, Order.id == OrderFlag.order_id)
            .where(OrderFlag.status == status)
            .order_by(OrderFlag.created_at.desc())
            .limit(200)
        )
    ).all()
    return [
        FlagOut(id=f.id, order_code=code, kind=f.kind, evidence=f.evidence, status=f.status, created_at=f.created_at)
        for f, code in rows
    ]


@router.post("/order-flags/{flag_id}/review", response_model=FlagOut)
async def review_flag(
    flag_id: uuid.UUID, body: FlagReview, admin: OpsDep, session: SessionDep, meta: MetaDep
) -> FlagOut:
    flag = await session.get(OrderFlag, flag_id, with_for_update=True)
    if flag is None:
        raise ProblemError(404, "Not found", "No such flag.")
    flag.status = body.decision
    flag.reviewed_by = str(admin.id)
    flag.reviewed_at = datetime.now(UTC)
    audit.record(
        session,
        "order_flag.reviewed",
        actor_admin_id=admin.id,
        entity_type="order_flag",
        entity_id=flag.id,
        after={"decision": body.decision},
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    code = (await session.execute(select(Order.code).where(Order.id == flag.order_id))).scalar_one()
    await session.commit()
    return FlagOut(
        id=flag.id,
        order_code=code,
        kind=flag.kind,
        evidence=flag.evidence,
        status=flag.status,
        created_at=flag.created_at,
    )


class MapsTodayOut(BaseModel):
    provider: str
    tracking_provider: str
    usage: dict[str, int]
    caps: dict[str, int]
    errors: dict[str, int]


@router.get("/maps/today", response_model=MapsTodayOut)
async def maps_today(_: OpsDep, session: SessionDep) -> MapsTodayOut:
    """Today's Google calls against the caps, and fallbacks to OpenStreetMap (admin Overview)."""
    from app.catalog import maps_usage

    views = await load_settings(session)
    usage, errors = await maps_usage.today(session)
    return MapsTodayOut(
        provider=views.get_str("maps.provider"),
        tracking_provider=views.get_str("maps.tracking_provider"),
        usage=usage,
        caps={k: int(v) for k, v in views.get("maps.daily_caps").items()},
        errors=errors,
    )
