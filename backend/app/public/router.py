"""Public, unauthenticated endpoints for the customer web and website: configuration,
locations, place search, fees, popular items and leads.

Customers never see markets (Phase 2.1): nothing here names or locates one.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import SessionDep
from app.catalog import maps_usage, places
from app.catalog.config_store import FeeRules, SettingsView, load_fee_rules, load_settings
from app.catalog.maps import GeoPoint, zone_for
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.customers.phones import InvalidPhone, to_e164
from app.customers.service import add_lead
from app.orders import slots
from app.orders.float_gate import same_day_ok
from app.parsing.speech import speech_from_settings
from app.public import fees
from app.public.limits import per_ip_hour
from app.runtypes import registry

log = structlog.get_logger(__name__)
router = APIRouter(tags=["public"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


class RunTypeOut(BaseModel):
    key: str
    name: str
    description: str
    available: bool
    form: dict[str, Any] | None = None


class SlotOut(BaseModel):
    key: str
    label: str
    deliver_by: str | None  # None for "now" (as soon as possible)
    date: date
    kind: Literal["now", "today", "scheduled"]


def _provider(value: str) -> Literal["osm", "google"]:
    """A mistyped setting means OpenStreetMap, never a broken config."""
    return "google" if value.strip().lower() == "google" else "osm"


class MapsConfig(BaseModel):
    provider: Literal["osm", "google"]  # the location screen
    tracking_provider: Literal["osm", "google"]  # tracking and live maps
    caps_reached: list[str]  # Google products at today's cap: use OpenStreetMap until tomorrow
    search_bias_m: int
    search_debounce_ms: int
    search_min_chars: int
    landmark_min_chars: int


class CityOut(BaseModel):
    slug: str
    name: str
    state: str
    status: Literal["live", "soon"]


def _cities(raw: Any) -> list[CityOut]:
    """`coverage.cities`, skipping a mistyped entry rather than failing the whole config."""
    out = []
    for c in raw if isinstance(raw, list) else []:
        try:
            out.append(CityOut.model_validate(c))
        except ValueError:
            continue
    return out


class PublicConfig(BaseModel):
    run_types: list[RunTypeOut]
    slots: list[SlotOut]
    next_day_cutoff: str
    same_day_enabled: bool
    now_available: bool  # "as soon as possible" can be ordered right now
    now_hours: dict[str, str]
    min_basket_kobo: int
    max_items: int
    voice_enabled: bool
    voice_max_seconds: int
    note_voice_max_seconds: int
    chat_voice_max_seconds: int
    max_upload_bytes: int
    tracking_poll_seconds: int
    chat_poll_seconds: int
    rematch_distance_m: int
    otp_resend_seconds: int
    maps: MapsConfig
    privacy_version: str
    features: dict[str, bool]
    cities: list[CityOut] = []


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
    now = datetime.now(UTC)
    float_ok = await same_day_ok(session)
    return PublicConfig(
        run_types=run_types,
        slots=[
            SlotOut(key=s.key, label=s.label, deliver_by=s.deliver_by, date=s.date, kind=s.kind)
            for s in slots.available_slots(now, views, float_ok=float_ok)
        ],
        next_day_cutoff=views.get_str("orders.next_day_cutoff"),
        same_day_enabled=views.get_bool("orders.same_day_enabled"),
        now_available=slots.now_available(now, views, float_ok=float_ok),
        now_hours=views.get("orders.now_hours"),
        min_basket_kobo=views.get_int("orders.min_basket_kobo"),
        max_items=views.get_int("orders.max_items"),
        voice_enabled=speech_from_settings(settings) is not None,  # off, or no speech provider with a key
        voice_max_seconds=views.get_int("speech.max_seconds"),
        note_voice_max_seconds=views.get_int("voice.note_max_seconds"),
        chat_voice_max_seconds=views.get_int("voice.chat_max_seconds"),
        max_upload_bytes=views.get_int("parse.max_upload_bytes"),
        tracking_poll_seconds=views.get_int("tracking.poll_seconds"),
        chat_poll_seconds=views.get_int("chat.poll_seconds"),
        rematch_distance_m=views.get_int("agents.rematch_distance_m"),
        otp_resend_seconds=views.get_int("otp.resend_seconds"),
        maps=MapsConfig(
            provider=_provider(views.get_str("maps.provider")),
            tracking_provider=_provider(views.get_str("maps.tracking_provider")),
            caps_reached=await maps_usage.caps_reached(session, views),
            search_bias_m=views.get_int("maps.search_bias_m"),
            search_debounce_ms=views.get_int("maps.search_debounce_ms"),
            search_min_chars=views.get_int("maps.search_min_chars"),
            landmark_min_chars=views.get_int("orders.landmark_min_chars"),
        ),
        privacy_version=views.get_str("privacy.policy_version"),
        cities=_cities(views.get("coverage.cities")),
        features={
            key: views.get_bool(f"features.{key}")
            for key in (
                "order_live_purchases",
                "order_chat",
                "order_live_map",
                "order_live_gps",
                "order_real_agents",
                "order_agent_approvals",
            )
        },
    )


class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class LocationOut(BaseModel):
    in_zone: bool
    place: str | None  # the nearest named area, road or landmark, for "Delivering to …"


@router.post("/v1/locations/resolve", response_model=LocationOut)
async def resolve_location(body: LocationIn, session: SessionDep) -> LocationOut:
    point = GeoPoint(body.lat, body.lng)
    in_zone = await zone_for(session, point) is not None
    hit = await places.reverse(session, point) if in_zone else None
    return LocationOut(in_zone=in_zone, place=hit.name if hit else None)


# ---- place search (our own index; LocationIQ only when enabled and ours has nothing) ----


class PlaceOut(BaseModel):
    name: str
    kind: str
    lat: float
    lng: float
    distance_m: int | None


def _place_out(hit: places.PlaceHit) -> PlaceOut:
    return PlaceOut(name=hit.name, kind=hit.kind, lat=hit.point.lat, lng=hit.point.lng, distance_m=hit.distance_m)


@router.get("/v1/places/search", response_model=list[PlaceOut])
async def search_places(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> list[PlaceOut]:
    await per_ip_hour(session, request, "places", "public.max_place_searches_per_ip_hour")
    near = GeoPoint(lat, lng) if lat is not None and lng is not None else None
    hits = await places.search(session, q, near)
    if not hits:
        geocoder = places.geocoder_from_settings(settings)
        if geocoder is not None:
            hits = await geocoder.search(q, near)
    await session.commit()  # the rate-limit counter
    return [_place_out(h) for h in hits]


@router.get("/v1/places/reverse", response_model=PlaceOut | None)
async def reverse_place(
    session: SessionDep,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
) -> PlaceOut | None:
    hit = await places.reverse(session, GeoPoint(lat, lng))
    return _place_out(hit) if hit else None


# ---- website: fees and popular items ----


class FeeBandOut(BaseModel):
    label: str
    amount_kobo: int


class FeeExampleOut(BaseModel):
    items: int
    distance_m: int
    vehicle: str
    basket_kobo: int
    shopping_fee_kobo: int
    delivery_fee_kobo: int
    service_fee_kobo: int
    total_kobo: int


class FeesOut(BaseModel):
    shopping: list[FeeBandOut]
    delivery: dict[str, list[FeeBandOut]]  # vehicle -> bands
    example: FeeExampleOut
    prelaunch_notice: bool


@router.get("/v1/public/fees", response_model=FeesOut)
async def public_fees(session: SessionDep) -> FeesOut:
    """The seeded fee bands, so the website's pricing page never drifts from the quote."""
    views = await load_settings(session)
    rules = await load_fee_rules(session, await _default_zone(session), datetime.now(UTC))
    return fees_out(views, rules)


def fees_out(views: SettingsView, rules: FeeRules) -> FeesOut:
    return FeesOut(
        shopping=[
            FeeBandOut(label=fees.items_label(b), amount_kobo=b.amount_kobo) for b in rules.bands("shopping_fee").bands
        ],
        delivery={
            vehicle: [
                FeeBandOut(label=fees.metres_label(b), amount_kobo=b.amount_kobo)
                for b in rules.bands(f"delivery_fee.{vehicle}").bands
            ]
            for vehicle in fees.VEHICLES
            if rules.has(f"delivery_fee.{vehicle}")
        },
        example=FeeExampleOut(**fees.example(views, rules)),
        prelaunch_notice=views.get_bool("site.fees_may_change"),
    )


async def _default_zone(session: AsyncSession) -> Any:
    from sqlalchemy import select

    from app.catalog.models import Zone

    return (await session.execute(select(Zone.id).where(Zone.is_active).order_by(Zone.slug).limit(1))).scalar()


class PopularOut(BaseModel):
    name: str
    item_id: str


_POPULAR = text(
    """
    SELECT i.id, i.name, count(*) AS n
    FROM price_observations o
    JOIN price_index_items i ON i.id = o.item_id AND i.is_active
    JOIN markets m ON m.id = o.market_id AND m.status = 'active'
    WHERE o.observed_at >= now() - make_interval(days => :days)
      AND (CAST(:lat AS float8) IS NULL OR ST_DWithin(m.point::geography,
           ST_SetSRID(ST_MakePoint(CAST(:lng AS float8), CAST(:lat AS float8)), 4326)::geography, :radius))
    GROUP BY i.id, i.name
    ORDER BY n DESC, i.name
    LIMIT :limit
    """
)


@router.get("/v1/public/popular", response_model=list[PopularOut])
async def popular_items(
    session: SessionDep,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> list[PopularOut]:
    """Items bought most this week at markets near the spot (else across Uyo). Names only."""
    views = await load_settings(session)
    params = {
        "days": 7,
        "radius": views.get_int("popular.radius_m"),
        "limit": views.get_int("popular.count"),
        "lat": lat if lng is not None else None,
        "lng": lng if lat is not None else None,
    }
    rows = (await session.execute(_POPULAR, params)).all()
    if not rows and params["lat"] is not None:
        rows = (await session.execute(_POPULAR, {**params, "lat": None, "lng": None})).all()
    return [PopularOut(name=r.name, item_id=str(r.id)) for r in rows]


class LeadIn(LocationIn):
    landmark: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=32)
    consent: bool = False
    reason: Literal["out_of_zone", "no_agent"] = "out_of_zone"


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
        reason=body.reason,
    )
    await session.commit()
    return {"saved": True}


class MapsTelemetryIn(BaseModel):
    kind: Literal["usage", "error"]
    sku: Literal["dynamic_maps", "geocoding", "autocomplete", "place_details"] | None = None
    count: int = Field(default=1, ge=1, le=50)
    reason: str | None = Field(default=None, max_length=40)
    screen: str | None = Field(default=None, max_length=40)


@router.post("/v1/telemetry/maps", status_code=204)
async def maps_telemetry(body: MapsTelemetryIn, request: Request, session: SessionDep) -> None:
    """Google calls made by the browser (for the daily caps) and fallbacks to OpenStreetMap.
    Counts only: no personal data, no coordinates."""
    await per_ip_hour(session, request, "maps-telemetry", "telemetry.max_per_ip_hour")
    if body.kind == "usage" and body.sku:
        await maps_usage.record_usage(session, body.sku, body.count)
    elif body.kind == "error":
        reason = "".join(c for c in (body.reason or "unknown") if c.isalnum() or c in "_-") or "unknown"
        await maps_usage.record_error(session, reason)
        log.warning("map_provider_error", screen=body.screen, reason=reason)
    await session.commit()


class BankOut(BaseModel):
    name: str
    code: str


_banks_cache: tuple[list[BankOut], float] | None = None
BANKS_CACHE_SECONDS = 24 * 3600


@router.get("/v1/public/banks", response_model=list[BankOut])
async def banks() -> list[BankOut]:
    """Nigerian banks for the refund-account form (Paystack List Banks, cached for a day)."""
    import time

    from app.payments.gateway import GatewayError
    from app.payments.provider import get_gateway

    global _banks_cache
    now = time.monotonic()
    if _banks_cache is not None and now - _banks_cache[1] < BANKS_CACHE_SECONDS:
        return _banks_cache[0]
    gateway = get_gateway()
    if gateway is None:
        raise ProblemError(503, "Payments are not enabled")
    try:
        found = sorted(await gateway.banks(), key=lambda b: b.name.lower())
    except GatewayError:
        raise ProblemError(503, "Banks unavailable", "Try again in a minute.") from None
    out = [BankOut(name=b.name, code=b.code) for b in found]
    _banks_cache = (out, now)
    return out
