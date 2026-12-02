"""Public, unauthenticated endpoints for the customer web: configuration, locations, leads."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, StraightLineMaps, load_markets, zone_for
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.customers.phones import InvalidPhone, to_e164
from app.customers.service import add_lead
from app.orders import slots
from app.public.limits import per_ip_hour
from app.runtypes import registry

router = APIRouter(tags=["public"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


class RunTypeOut(BaseModel):
    key: str
    name: str
    description: str
    available: bool
    form: dict[str, Any] | None = None


class MarketOut(BaseModel):
    slug: str
    name: str
    lat: float
    lng: float


class SlotOut(BaseModel):
    key: str
    label: str
    deliver_by: str
    date: date


class PublicConfig(BaseModel):
    run_types: list[RunTypeOut]
    markets: list[MarketOut]
    slots: list[SlotOut]
    next_day_cutoff: str
    same_day_enabled: bool
    min_basket_kobo: int
    max_items: int
    voice_enabled: bool
    voice_max_seconds: int
    otp_resend_seconds: int
    privacy_version: str
    features: dict[str, bool]


@router.get("/v1/public/config", response_model=PublicConfig)
async def public_config(session: SessionDep, settings: SettingsDep) -> PublicConfig:
    views = await load_settings(session)
    enabled = registry.enabled(views)
    run_types = [
        RunTypeOut(
            key=t.key, name=t.copy.name, description=t.copy.description, available=True, form=t.web_form().model_dump()
        )
        for t in enabled
    ]
    keys = {t.key for t in enabled}
    for soon in views.get("run_types.coming_soon"):
        if soon["key"] not in keys:
            run_types.append(
                RunTypeOut(key=soon["key"], name=soon["name"], description=soon["description"], available=False)
            )
    markets = await load_markets(session)
    now = datetime.now(UTC)
    return PublicConfig(
        run_types=run_types,
        markets=[MarketOut(slug=m.slug, name=m.name, lat=m.point.lat, lng=m.point.lng) for m in markets],
        slots=[
            SlotOut(key=s.key, label=s.label, deliver_by=s.deliver_by, date=s.date)
            for s in slots.available_slots(now, views)
        ],
        next_day_cutoff=views.get_str("orders.next_day_cutoff"),
        same_day_enabled=views.get_bool("orders.same_day_enabled"),
        min_basket_kobo=views.get_int("orders.min_basket_kobo"),
        max_items=views.get_int("orders.max_items"),
        voice_enabled=settings.speech_provider != "off",
        voice_max_seconds=views.get_int("speech.max_seconds"),
        otp_resend_seconds=views.get_int("otp.resend_seconds"),
        privacy_version=views.get_str("privacy.policy_version"),
        features={
            key: views.get_bool(f"features.{key}") for key in ("order_live_purchases", "order_chat", "order_live_map")
        },
    )


class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class MarketDistance(BaseModel):
    slug: str
    name: str
    distance_m: int


class LocationOut(BaseModel):
    in_zone: bool
    markets: list[MarketDistance]
    nearest: str | None


@router.post("/v1/locations/resolve", response_model=LocationOut)
async def resolve_location(body: LocationIn, session: SessionDep) -> LocationOut:
    point = GeoPoint(body.lat, body.lng)
    in_zone = await zone_for(session, point) is not None
    maps = StraightLineMaps.from_settings(await load_settings(session))
    markets = sorted(
        (
            MarketDistance(slug=m.slug, name=m.name, distance_m=maps.distance_m(m.point, point))
            for m in await load_markets(session)
        ),
        key=lambda m: (m.distance_m, m.slug),
    )
    return LocationOut(
        in_zone=in_zone, markets=markets if in_zone else [], nearest=markets[0].slug if in_zone and markets else None
    )


class LeadIn(LocationIn):
    landmark: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    consent: bool = False


@router.post("/v1/leads", status_code=201)
async def create_lead(body: LeadIn, request: Request, session: SessionDep) -> dict[str, bool]:
    await per_ip_hour(session, request, "lead", "public.max_quotes_per_ip_hour")
    phone = None
    if body.phone:
        try:
            phone = to_e164(body.phone)
        except InvalidPhone:
            raise ProblemError(422, "Invalid phone number", "Use a Nigerian mobile number.", field="phone") from None
    if phone and not body.consent:
        raise ProblemError(422, "Consent needed", "Tick the box so we may text you when we reach you.", field="consent")
    await add_lead(
        session,
        lat=body.lat,
        lng=body.lng,
        landmark=body.landmark,
        source="web",
        phone_e164=phone,
        consent=body.consent,
    )
    await session.commit()
    return {"saved": True}
