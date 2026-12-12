"""The agent app API under /v1/agent (Phase 4A): sign-in, joining (five steps), the agent's
own status. Order work lives in `orders_router`, offers in `app.dispatch.router`.

Nothing here returns a NIN, a full bank account number or a full phone number.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Header, Request, Response
from pydantic import BaseModel, Field

from app.agents import auth, kyc
from app.agents.models import Agent, AgentKyc
from app.auth.deps import SessionDep, SettingsDep
from app.catalog.config_store import load_settings
from app.core.config import Settings
from app.core.errors import ProblemError
from app.core.http import client_ip
from app.customers.otp import OtpError, OtpService, otp_key
from app.customers.sms import SmsOtpProvider
from app.dispatch import offers, presence
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.media.store import MediaKind
from app.media.upload import upload_body
from app.notify import service as notices
from app.orders.models import OrderStatus
from app.orders.router import _verify, sms_sender
from app.payments.provider import get_gateway

router = APIRouter(prefix="/v1/agent", tags=["agent"])

REFRESH_COOKIE = "runns_agent_refresh"
KYC_MEDIA = {"selfie": MediaKind.kyc_selfie, "document": MediaKind.kyc_document}


def _set_cookie(response: Response, token: str, settings: Settings, days: int) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=days * 86_400,
        httponly=True,
        secure=settings.cookies_secure,
        samesite="strict",
        path=settings.agent_refresh_cookie_path,
    )


def _require_xhr(x_requested_with: str | None) -> None:
    if not x_requested_with:
        raise ProblemError(403, "Forbidden", "Missing X-Requested-With header.")


def _kyc_problem(exc: kyc.KycError) -> ProblemError:
    status = 409 if exc.code in ("not_editable", "nin_in_use", "incomplete") else 422
    return ProblemError(status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


# ---- me ----


class StepState(BaseModel):
    move: bool
    id: bool
    bank: bool
    guarantor: bool


class AgentMe(BaseModel):
    id: uuid.UUID
    status: Literal["applicant", "in_review", "active", "rejected", "suspended"]
    first_name: str | None
    last_name: str | None
    display_name: str
    phone_last4: str | None
    transport_mode: str | None
    tier: str
    online: bool
    step: int
    steps_done: StepState
    reject_reason: str | None
    bank_fix_reason: str | None
    bank_name: str | None
    account_last4: str | None
    account_name: str | None
    bank_name_matches: bool | None
    guarantor_confirmed: bool
    nin_last4: str | None
    submitted_at: datetime | None = None
    support_phone: str | None = None  # support.phone_display; None when not set


async def _me(session: SessionDep, agent: Agent) -> AgentMe:
    row = await session.get(AgentKyc, agent.id)
    views = await load_settings(session)
    gaps = kyc.missing(agent, row) if row else ["move", "id", "bank", "guarantor"]
    matches = None
    if row is not None and row.name_match_bp is not None:
        matches = row.name_match_bp >= views.get_int("kyc.name_match_min_bp")
    support = views.get_str("support.phone_display").strip() or None
    return AgentMe(
        support_phone=support,
        submitted_at=row.submitted_at if row else None,
        id=agent.id,
        status=agent.status,
        first_name=agent.first_name,
        last_name=agent.last_name,
        display_name=agent.display_name,
        phone_last4=agent.phone_e164[-4:] if agent.phone_e164 else None,
        transport_mode=None if agent.transport_mode == auth.UNSET_TRANSPORT else agent.transport_mode,
        tier=agent.tier,
        online=agent.online,
        step=row.step if row else 2,
        steps_done=StepState(
            move="move" not in gaps, id="id" not in gaps, bank="bank" not in gaps, guarantor="guarantor" not in gaps
        ),
        reject_reason=agent.reject_reason if agent.status == "rejected" else None,
        bank_fix_reason=row.bank_fix_requested if row else None,
        bank_name=row.bank_name if row else None,
        account_last4=row.account_last4 if row else None,
        account_name=row.resolved_name if row else None,
        bank_name_matches=matches,
        guarantor_confirmed=bool(row and row.guarantor_confirmed_at),
        nin_last4=row.nin_last4 if row else None,
    )


@router.get("/me", response_model=AgentMe)
async def me(agent: auth.AnyAgent, session: SessionDep) -> AgentMe:
    return await _me(session, agent)


# ---- sign-in ----


class CodeIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20)


class CodeOut(BaseModel):
    expires_at: datetime
    resend_after_seconds: int
    phone_last4: str


@router.post("/auth/otp", response_model=CodeOut)
async def send_code(body: CodeIn, request: Request, session: SessionDep, settings: SettingsDep) -> CodeOut:
    svc = OtpService(session, SmsOtpProvider(sms_sender(settings)), otp_key(settings), await load_settings(session))
    try:
        sent = await svc.send(body.phone, "agent_login", client_ip(request))
    except OtpError as exc:
        if exc.code == "rate_limited":
            await session.commit()
        else:
            await session.rollback()
        status = {"invalid_phone": 422, "resend_too_soon": 429, "rate_limited": 429, "send_failed": 503}[exc.code]
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        raise ProblemError(
            status, "Code not sent", str(exc), headers=headers, code=exc.code,
            retry_after_seconds=exc.retry_after_seconds,
        ) from None  # fmt: skip
    await session.commit()
    return CodeOut(
        expires_at=sent.expires_at, resend_after_seconds=sent.resend_after_seconds, phone_last4=sent.phone_e164[-4:]
    )


class VerifyIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20)
    code: str = Field(min_length=4, max_length=8)
    consent: bool = False  # the privacy notice, needed the first time


class SessionOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    created: bool
    agent: AgentMe


@router.post("/auth/verify", response_model=SessionOut)
async def verify_code(body: VerifyIn, response: Response, session: SessionDep, settings: SettingsDep) -> SessionOut:
    phone = await _verify(session, settings, body.phone, "agent_login", body.code)
    tokens, created = await auth.sign_in(session, phone, consent=body.consent, settings=settings)
    out = await _me(session, tokens.agent)
    await session.commit()
    views = await load_settings(session)
    _set_cookie(response, tokens.refresh_token, settings, views.get_int("agents.session_days"))
    return SessionOut(
        access_token=tokens.access_token, expires_in=settings.access_token_ttl_seconds, created=created, agent=out
    )


@router.post("/auth/refresh", response_model=SessionOut)
async def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    runns_agent_refresh: Annotated[str | None, Cookie()] = None,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> SessionOut:
    _require_xhr(x_requested_with)
    if not runns_agent_refresh:
        raise ProblemError(401, "Unauthorized", "Sign in to continue.")
    tokens = await auth.refresh(session, runns_agent_refresh, settings)
    views = await load_settings(session)
    _set_cookie(response, tokens.refresh_token, settings, views.get_int("agents.session_days"))
    return SessionOut(
        access_token=tokens.access_token,
        expires_in=settings.access_token_ttl_seconds,
        created=False,
        agent=await _me(session, tokens.agent),
    )


@router.post("/auth/logout", status_code=204)
async def logout(
    agent: auth.AnyAgent,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> None:
    _require_xhr(x_requested_with)
    await auth.sign_out(session, agent)
    await session.commit()
    response.delete_cookie(
        REFRESH_COOKIE, path=settings.agent_refresh_cookie_path, secure=settings.cookies_secure,
        httponly=True, samesite="strict",
    )  # fmt: skip


# ---- joining ----


class MoveIn(BaseModel):
    transport_mode: Literal["walker", "bicycle", "motorbike"]
    first_name: str = Field(min_length=2, max_length=60)
    last_name: str = Field(min_length=2, max_length=60)


@router.put("/onboarding/move", response_model=AgentMe)
async def save_move(body: MoveIn, agent: auth.Applicant, session: SessionDep) -> AgentMe:
    try:
        await kyc.save_move(
            session, agent, transport=body.transport_mode, first_name=body.first_name, last_name=body.last_name
        )
    except kyc.KycError as exc:
        raise _kyc_problem(exc) from None
    out = await _me(session, agent)
    await session.commit()
    return out


class MediaOut(BaseModel):
    media_id: uuid.UUID


@router.post("/onboarding/media/{what}", response_model=MediaOut, status_code=201)
async def upload_kyc_media(
    what: Literal["selfie", "document"], request: Request, agent: auth.Applicant, session: SessionDep
) -> MediaOut:
    """A camera capture for step 3, as the raw image body. Private; never shown to customers."""
    if agent.status not in kyc.EDITABLE:
        raise ProblemError(409, "Not editable", "Your details are being reviewed.", code="not_editable")
    record = await upload_body(request, session, KYC_MEDIA[what])
    await session.commit()
    return MediaOut(media_id=record.id)


class IdIn(BaseModel):
    nin: str = Field(min_length=11, max_length=20)
    nin_name: str = Field(min_length=3, max_length=160)
    selfie_media_id: uuid.UUID
    document_media_id: uuid.UUID | None = None


async def _fresh_media(session: SessionDep, media_id: uuid.UUID | None, kind: MediaKind) -> MediaRecord | None:
    if media_id is None:
        return None
    record = await session.get(MediaRecord, media_id)
    if record is None or record.kind != kind.value or record.created_at < datetime.now(UTC) - timedelta(hours=1):
        raise ProblemError(422, "Photo needed", "Take the photo again.", code="media_invalid")
    return record


@router.put("/onboarding/id", response_model=AgentMe)
async def save_id(body: IdIn, agent: auth.Applicant, session: SessionDep) -> AgentMe:
    selfie = await _fresh_media(session, body.selfie_media_id, MediaKind.kyc_selfie)
    document = await _fresh_media(session, body.document_media_id, MediaKind.kyc_document)
    assert selfie is not None
    try:
        await kyc.save_id(
            session, agent, kyc.ManualKyc(), nin=body.nin, nin_name=body.nin_name, selfie=selfie, id_document=document
        )
    except kyc.KycError as exc:
        raise _kyc_problem(exc) from None
    out = await _me(session, agent)
    await session.commit()
    return out


class BankIn(BaseModel):
    bank_code: str = Field(min_length=2, max_length=16)
    bank_name: str = Field(min_length=2, max_length=80)
    account_number: str = Field(min_length=10, max_length=10)


class BankCheckOut(BaseModel):
    account_name: str
    account_last4: str
    matches: bool
    agent: AgentMe


@router.put("/onboarding/bank", response_model=BankCheckOut)
async def save_bank(body: BankIn, agent: auth.Applicant, session: SessionDep) -> BankCheckOut:
    gateway = get_gateway()
    if gateway is None:
        raise ProblemError(503, "Can't check accounts now", "Please try again later.", code="payments_off")
    try:
        check = await kyc.save_bank(
            session, agent, gateway, bank_code=body.bank_code, bank_name=body.bank_name,
            account_number=body.account_number,
        )  # fmt: skip
    except kyc.KycError as exc:
        raise _kyc_problem(exc) from None
    out = await _me(session, agent)
    await session.commit()
    return BankCheckOut(
        account_name=check.account_name, account_last4=check.account_last4, matches=check.matches, agent=out
    )


class GuarantorIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    phone: str = Field(min_length=7, max_length=20)
    relationship: str = Field(min_length=2, max_length=60)


@router.put("/onboarding/guarantor", response_model=AgentMe)
async def save_guarantor(body: GuarantorIn, agent: auth.Applicant, session: SessionDep) -> AgentMe:
    try:
        await kyc.save_guarantor(session, agent, name=body.name, phone=body.phone, relationship=body.relationship)
    except kyc.KycError as exc:
        raise _kyc_problem(exc) from None
    out = await _me(session, agent)
    await session.commit()
    return out


@router.post("/onboarding/submit", response_model=AgentMe)
async def submit(agent: auth.Applicant, session: SessionDep) -> AgentMe:
    try:
        await kyc.submit(session, agent)
    except kyc.KycError as exc:
        raise _kyc_problem(exc) from None
    out = await _me(session, agent)
    await session.commit()
    return out


# ---- online, location, push, offers (active agents) ----


class FixIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float = Field(ge=0, le=100_000)


class OnlineIn(BaseModel):
    online: bool
    fix: FixIn | None = None


class PresenceOut(BaseModel):
    online: bool
    next_seconds: int  # when to send the next fix


TRIP_STILL_M = 20  # moved less than this since the last fix: standing still


async def _next_seconds(session: SessionDep, agent: Agent, moved_m: float | None = None) -> int:
    """How soon to send the next fix. Trip mode (delivering, 4B §3.6): every `trip.moving_seconds`
    while moving, `trip.still_seconds` when still."""
    views = await load_settings(session)
    order = await presence.current_order(session, agent.id)
    if order is not None and order.status in (OrderStatus.out_for_delivery, OrderStatus.arrived):
        still = moved_m is not None and moved_m < TRIP_STILL_M
        return views.get_int("trip.still_seconds" if still else "trip.moving_seconds")
    on_order = order is not None
    return views.get_int("agents.location_seconds_on_order" if on_order else "agents.location_seconds")


def _presence_problem(exc: presence.PresenceError) -> ProblemError:
    return ProblemError(422, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


@router.post("/online", response_model=PresenceOut)
async def go_online(body: OnlineIn, agent: auth.ActiveAgent, session: SessionDep) -> PresenceOut:
    fix = body.fix
    try:
        await presence.set_online(
            session, agent, body.online,
            lat=fix.lat if fix else None, lng=fix.lng if fix else None, accuracy_m=fix.accuracy_m if fix else None,
        )  # fmt: skip
    except presence.PresenceError as exc:
        raise _presence_problem(exc) from None
    out = PresenceOut(online=agent.online, next_seconds=await _next_seconds(session, agent))
    await session.commit()
    return out


@router.post("/presence", response_model=PresenceOut)
async def report_presence(body: FixIn, agent: auth.ActiveAgent, session: SessionDep) -> PresenceOut:
    from app.catalog.maps import GeoPoint, great_circle_m
    from app.dispatch.riders import position

    before = await position(session, agent.id)
    try:
        await presence.report(session, agent, lat=body.lat, lng=body.lng, accuracy_m=body.accuracy_m)
    except presence.PresenceError as exc:
        raise _presence_problem(exc) from None
    moved = great_circle_m(before[0], GeoPoint(body.lat, body.lng)) if before else None
    out = PresenceOut(online=agent.online, next_seconds=await _next_seconds(session, agent, moved))
    await session.commit()
    return out


class PushKeyOut(BaseModel):
    enabled: bool
    public_key: str | None


@router.get("/push-key", response_model=PushKeyOut)
async def push_key(agent: auth.AnyAgent, settings: SettingsDep) -> PushKeyOut:
    return PushKeyOut(enabled=settings.push_enabled, public_key=settings.vapid_public_key)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000, pattern=r"^https://")
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


@router.post("/push-subscriptions", status_code=204)
async def add_push(body: PushSubscriptionIn, agent: auth.ActiveAgent, session: SessionDep) -> None:
    await notices.subscribe(session, "agent", agent.id, endpoint=body.endpoint, p256dh=body.p256dh, auth=body.auth)
    await session.commit()


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=1000)


@router.delete("/push-subscriptions", status_code=204)
async def remove_push(body: EndpointIn, agent: auth.ActiveAgent, session: SessionDep) -> None:
    await notices.unsubscribe(session, "agent", agent.id, body.endpoint)
    await session.commit()


class OfferOut(BaseModel):
    id: uuid.UUID
    code: str
    earn_kobo: int
    item_count: int
    budget_kobo: int
    area: str  # the delivery area: "Deliver to" / "Customer in" on the offer screen
    near: str  # job alerts only: "Itam market", or the place the customer named
    distance_m: int | None
    vehicle: str
    note: str | None
    note_voice_url: str | None
    deliver: Literal["now", "today", "scheduled"]
    slot_key: str | None
    expires_at: datetime
    seconds_left: int
    # shop_deliver; shop ("Shopping only · a rider delivers"); deliver ("Delivery only · items already bought")
    kind: Literal["shop_deliver", "shop", "deliver"] = "shop_deliver"
    buy_from: str | None = None  # "Customer wants it from {label}" (4B §3.17)


@router.get("/offers/current", response_model=OfferOut, responses={204: {"description": "No open offer"}})
async def current_offer(agent: auth.ActiveAgent, session: SessionDep) -> OfferOut | Response:
    view = await offers.current(session, agent)
    if view is None:
        return Response(status_code=204)
    voice = None
    if view.note_media_id is not None:
        record = await session.get(MediaRecord, view.note_media_id)
        voice = signed_url(record) if record else None
    key = view.slot_key
    deliver: Literal["now", "today", "scheduled"] = (
        "now" if key in (None, "now") else ("today" if key and key.startswith("today-") else "scheduled")
    )
    return OfferOut(
        id=view.id, code=view.code, earn_kobo=view.earn_kobo, item_count=view.item_count,
        budget_kobo=view.budget_kobo, area=view.area, near=view.near, distance_m=view.distance_m, vehicle=view.vehicle,
        note=view.note, note_voice_url=voice, deliver=deliver, slot_key=key, expires_at=view.expires_at,
        seconds_left=view.seconds_left, kind=view.kind, buy_from=view.buy_from,
    )  # fmt: skip


def _offer_problem(exc: offers.OfferError) -> ProblemError:
    status = {"not_found": 404, "location_needed": 422}.get(exc.code, 409)
    return ProblemError(status, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code)


class AcceptIn(BaseModel):
    fix: FixIn | None = None  # needed when the last location is older than agents.location_fresh_seconds


class AcceptedOut(BaseModel):
    order_id: uuid.UUID
    code: str


@router.post("/offers/{offer_id}/accept", response_model=AcceptedOut)
async def accept_offer(
    offer_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep, body: AcceptIn | None = None
) -> AcceptedOut:
    try:
        if body is not None and body.fix is not None:
            fix = body.fix
            await presence.report(session, agent, lat=fix.lat, lng=fix.lng, accuracy_m=fix.accuracy_m)
        order = await offers.accept(session, agent, offer_id)
    except presence.PresenceError as exc:
        await session.rollback()
        raise _presence_problem(exc) from None
    except offers.OfferError as exc:
        await session.rollback()
        raise _offer_problem(exc) from None
    out = AcceptedOut(order_id=order.id, code=order.code)
    await session.commit()
    return out


@router.post("/offers/{offer_id}/decline", status_code=204)
async def decline_offer(offer_id: uuid.UUID, agent: auth.ActiveAgent, session: SessionDep) -> None:
    try:
        await offers.decline(session, agent, offer_id)
    except offers.OfferError as exc:
        raise _offer_problem(exc) from None
    await session.commit()
