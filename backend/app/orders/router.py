"""Customer web ordering API. No accounts: a draft is held by an HttpOnly cookie
(`runns_draft`), a confirmed order by its link token (also kept in `runns_orders`, at
most 5). Only SHA-256 hashes of tokens are stored. A phone is bound to the order only
after its SMS code is verified.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Cookie, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, NoActiveMarket
from app.chat import service as chat_service
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.core.http import client_ip
from app.customers.models import Customer
from app.customers.otp import OtpError, OtpService, otp_key
from app.customers.service import record_consent, sync_places, upsert_customer
from app.customers.sms import (
    OtpPurpose,
    SmsOtpProvider,
    SmsSender,
    get_sms,
    use_sms,  # noqa: F401  (tests swap the sender through the router)
)
from app.orders import cancel as cancellation
from app.orders.agents import AgentCard
from app.orders.models import Order, OrderAccessToken, OrderItem, OrderStatus
from app.orders.service import OrderError, OrderService, QuoteResult
from app.orders.state_machine import Actor
from app.orders.tokens import new_token
from app.orders.tracking import status_label
from app.public.limits import per_ip_hour

log = structlog.get_logger(__name__)

router = APIRouter(tags=["orders"])

DRAFT_COOKIE = "runns_draft"
ORDERS_COOKIE = "runns_orders"
MAX_ORDER_TOKENS = 5
COOKIE_DAYS = 30
SettingsDep = Annotated[Settings, Depends(get_settings)]
ANON = Actor("customer")

# OrderError codes -> HTTP status
_STATUS = {
    "not_found": 404,
    "run_type_unavailable": 422,
    "invalid_details": 422,
    "outside_zone": 422,
    "unknown_slot": 422,
    "unknown_option": 422,
    "unknown_agent": 422,
    "no_option": 422,
    "no_agent": 422,
    "far_agent": 409,
    "blocked": 422,
    "not_editable": 409,
    "not_quoted": 409,
    "not_cancellable": 409,
    "not_payable": 409,
}


def _problem(exc: OrderError) -> ProblemError:
    keep = ("blockers", "errors", "distance_m", "eta_minutes")
    extensions: dict[str, Any] = {k: v for k, v in exc.extra.items() if k in keep}
    if exc.extra.get("status") is not None:
        # "status" is the HTTP status in problem+json; the order's own status goes as order_status.
        extensions["order_status"] = str(exc.extra["status"])
    return ProblemError(
        _STATUS.get(exc.code, 400), exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code, **extensions
    )


def sms_sender(settings: Settings) -> SmsSender:
    """The configured SMS sender (tests swap in a fake through `use_sms`)."""
    return get_sms(settings)


def _cookie(response: Response, name: str, value: str, settings: Settings) -> None:
    response.set_cookie(
        name,
        value,
        max_age=COOKIE_DAYS * 86_400,
        httponly=True,
        secure=settings.cookies_secure,
        samesite="lax",  # links from SMS and WhatsApp must carry it
        path="/",
    )


# ---- views ----


class OptionOut(BaseModel):
    vehicle: str
    label: str
    shopping_fee_kobo: int
    delivery_fee_kobo: int
    service_fee_kobo: int
    fees_kobo: int
    total_kobo: int
    best: bool


class QuoteOut(BaseModel):
    version: int
    expires_at: datetime
    options: list[OptionOut]
    blockers: list[str]
    notes: list[str]
    distance_m: int | None


class ItemOut(BaseModel):
    name: str
    kind: str
    cap_kobo: int | None
    quantity_milli: int | None
    unit: str | None
    est_kobo: int | None


class OrderOut(BaseModel):
    code: str
    status: str
    run_type: str
    channel: str
    slot: dict[str, str | None]
    landmark: str | None
    address_text: str | None = None  # what the customer confirmed (shown under the landmark)
    vehicle: str | None
    agent_preference: dict[str, Any]
    basket_kobo: int
    total_kobo: int | None
    payment_expires_at: datetime | None
    is_sample: bool
    items: list[ItemOut]
    quote: QuoteOut | None
    eta_minutes: int | None = None  # once an agent is chosen
    agent_note: str | None = None
    has_voice_note: bool = False
    quote_token: str | None = None  # read-only quote link (/q/{token}), on a fresh quote


async def _view(svc: OrderService, order: Order, quote: QuoteResult | None = None) -> OrderOut:
    """The customer's view. Never names or locates a market (the shopping area is internal)."""
    view = await svc.public_view(order.id)
    return OrderOut(
        **{k: view[k] for k in ("code", "status", "run_type", "channel", "slot", "landmark", "vehicle", "basket_kobo")},
        agent_preference={k: v for k, v in order.agent_preference.items() if k in ("kind", "ref")},
        address_text=order.address_text,
        eta_minutes=view["eta_minutes"],
        agent_note=order.agent_note,
        has_voice_note=order.agent_note_media_id is not None,
        total_kobo=view["total_kobo"],
        payment_expires_at=order.payment_expires_at,
        is_sample=view["is_sample"],
        items=[ItemOut(**i) for i in view["items"]],
        quote=QuoteOut(**view["quote"]) if view["quote"] else None,
        quote_token=quote.quote_token if quote else None,
    )


async def _draft(svc: OrderService, token: str | None) -> Order:
    """The order still being put together. A draft cookie for an order that has moved on
    (its quote expired, or it was cancelled) is no order in progress, so the app starts a
    new one instead of trying to edit it."""
    order = await svc.by_token(token, "draft") if token else None
    if order is None or order.status not in (OrderStatus.draft, OrderStatus.quoted):
        raise ProblemError(404, "No order in progress", "Start a new order.", code="no_draft")
    return order


async def _by_order_token(svc: OrderService, token: str) -> Order:
    order = await svc.by_token(token, "order")
    if order is None:
        raise ProblemError(404, "Order not found", "This link isn't valid.", code="not_found")
    return order


# ---- drafts ----


class OrderCreate(BaseModel):
    run_type: str = Field(default="market", max_length=40)
    details: dict[str, Any]


async def _require_landmark(session: SessionDep, details: dict[str, Any]) -> None:
    """The web location screen needs a landmark so the agent finds the gate (Phase 2.2)."""
    delivery = details.get("delivery")
    if not isinstance(delivery, dict):
        return  # the run type's own validation reports a missing delivery spot
    minimum = (await load_settings(session)).get_int("orders.landmark_min_chars")
    if len(str(delivery.get("landmark") or "").strip()) < minimum:
        raise ProblemError(
            422,
            "Add a landmark",
            f"Add a landmark or directions (at least {minimum} characters) so your agent finds your gate.",
            code="invalid_details",
            errors=[{"loc": ["delivery", "landmark"], "msg": "landmark required"}],
        )


def _customer_details(details: dict[str, Any]) -> dict[str, Any]:
    """Customers never choose a market: any market they send is ignored (Phase 2.1)."""
    return {k: v for k, v in details.items() if k != "market"}


@router.post("/v1/orders", response_model=OrderOut, status_code=201)
async def create_order(
    body: OrderCreate, request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> OrderOut:
    await per_ip_hour(session, request, "quote", "public.max_quotes_per_ip_hour")
    svc = OrderService(session)
    try:
        await _require_landmark(session, body.details)
        result = await svc.create(body.run_type, _customer_details(body.details), "web", ANON)
    except OrderError as exc:
        await session.rollback()
        raise _problem(exc) from None
    except NoActiveMarket:
        await session.rollback()
        raise ProblemError(422, "Not served yet", "We can't shop for that spot yet.", code="no_service") from None
    out = await _view(svc, result.order, result)
    await session.commit()
    _cookie(response, DRAFT_COOKIE, result.draft_token or "", settings)
    return out


@router.get("/v1/orders/current", response_model=OrderOut)
async def current_order(session: SessionDep, runns_draft: Annotated[str | None, Cookie()] = None) -> OrderOut:
    svc = OrderService(session)
    return await _view(svc, await _draft(svc, runns_draft))


@router.delete("/v1/orders/current", status_code=204)
async def discard_order(
    response: Response, session: SessionDep, runns_draft: Annotated[str | None, Cookie()] = None
) -> None:
    """Start a new order: the order in progress (if any) is cancelled and the draft cookie
    removed. Always 204, so a second tap or an already-expired draft is fine."""
    svc = OrderService(session)
    order = await svc.by_token(runns_draft, "draft") if runns_draft else None
    if order is not None and order.status in (OrderStatus.draft, OrderStatus.quoted):
        await svc.cancel(order.id, Actor("customer"), reason="discarded")
        await session.commit()
    response.delete_cookie(DRAFT_COOKIE, path="/")


class OrderPatch(BaseModel):
    details: dict[str, Any] | None = None
    vehicle: str | None = Field(default=None, max_length=32)
    agent: str | None = Field(default=None, max_length=64)  # "best_match" or an agent ref
    far_ok: bool = False  # the customer agreed to a walker past the usual distance (4B §3.17)
    agent_note: str | None = Field(default=None, max_length=500)  # "" clears it
    refresh: bool = False


@router.patch("/v1/orders/current", response_model=OrderOut)
async def update_order(
    body: OrderPatch, request: Request, session: SessionDep, runns_draft: Annotated[str | None, Cookie()] = None
) -> OrderOut:
    svc = OrderService(session)
    order = await _draft(svc, runns_draft)
    result: QuoteResult | None = None
    try:
        if body.details is not None or body.refresh:
            await per_ip_hour(session, request, "quote", "public.max_quotes_per_ip_hour")
            details = _customer_details(body.details) if body.details is not None else None
            if details is not None:
                await _require_landmark(session, details)
            result = await svc.update(order.id, ANON, details=details)
        if body.vehicle is not None or body.agent is not None:
            await svc.select(order.id, ANON, vehicle=body.vehicle, agent_ref=body.agent, far_ok=body.far_ok)
            result = svc.last_quote or result
        if body.agent_note is not None:
            order.agent_note = body.agent_note.strip() or None
    except OrderError as exc:
        await session.rollback()
        raise _problem(exc) from None
    except NoActiveMarket:
        await session.rollback()
        raise ProblemError(422, "Not served yet", "We can't shop for that spot yet.", code="no_service") from None
    out = await _view(svc, order, result)
    await session.commit()
    return out


class AgentOut(BaseModel):
    """One agent as the customer sees them: no market, no phone."""

    ref: str
    first_name: str
    initials: str
    rating_tenths: int
    completed_orders: int
    distance_m: int  # agent to the delivery spot
    badge: str | None
    is_sample: bool


class MatchOut(BaseModel):
    vehicle: str
    best_match: AgentOut | None  # None: no agent near this spot yet
    agents: list[AgentOut]
    count: int
    eta_minutes: int | None
    far: bool = False  # only a walker past 5 km is free: ask "Use this agent?" before choosing


def _agent_out(c: AgentCard) -> AgentOut:
    return AgentOut(
        ref=c.ref,
        first_name=c.first_name,
        initials=c.initials,
        rating_tenths=c.rating_tenths,
        completed_orders=c.completed_orders,
        distance_m=c.distance_m,
        badge=c.badge,
        is_sample=c.is_sample,
    )


@router.get("/v1/orders/current/agents", response_model=MatchOut)
async def order_agents(
    session: SessionDep, vehicle: str | None = None, runns_draft: Annotated[str | None, Cookie()] = None
) -> MatchOut:
    """Automatic matching: only agents close enough to serve the delivery spot, best first."""
    svc = OrderService(session)
    order = await _draft(svc, runns_draft)
    try:
        match = await svc.match(order.id, vehicle)
    except OrderError as exc:
        raise _problem(exc) from None
    return MatchOut(
        vehicle=match.vehicle,
        best_match=_agent_out(match.best) if match.best else None,
        agents=[_agent_out(c) for c in match.agents],
        count=match.count,
        eta_minutes=match.eta_minutes,
        far=match.far,
    )


class NearbyOut(BaseModel):
    count: int
    nearest_m: int | None


@router.get("/v1/orders/nearby", response_model=NearbyOut)
async def agents_nearby(
    lat: Annotated[float, Query(ge=-90, le=90)], lng: Annotated[float, Query(ge=-180, le=180)], session: SessionDep
) -> NearbyOut:
    """ "6 agents near this spot · nearest 0.6 km away" for the location sheet (no market)."""
    count, nearest_m = await OrderService(session).nearby(GeoPoint(lat, lng))
    return NearbyOut(count=count, nearest_m=nearest_m)


# ---- SMS codes ----


class OtpIn(BaseModel):
    phone: str = Field(min_length=7, max_length=32)
    purpose: OtpPurpose


class OtpOut(BaseModel):
    expires_at: datetime
    resend_after_seconds: int
    phone_last4: str


@router.post("/v1/otp", response_model=OtpOut)
async def send_code(body: OtpIn, request: Request, session: SessionDep, settings: SettingsDep) -> OtpOut:
    svc = OtpService(session, SmsOtpProvider(sms_sender(settings)), otp_key(settings), await load_settings(session))
    try:
        sent = await svc.send(body.phone, body.purpose, client_ip(request))
    except OtpError as exc:
        if exc.code == "rate_limited":
            await session.commit()  # keep the counts
        else:
            await session.rollback()
        status = {"invalid_phone": 422, "resend_too_soon": 429, "rate_limited": 429, "send_failed": 503}[exc.code]
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        title = "We couldn't send a code just now" if exc.code == "send_failed" else "Code not sent"
        raise ProblemError(
            status, title, str(exc), headers=headers, code=exc.code, retry_after_seconds=exc.retry_after_seconds
        ) from None
    await session.commit()
    return OtpOut(
        expires_at=sent.expires_at, resend_after_seconds=sent.resend_after_seconds, phone_last4=sent.phone_e164[-4:]
    )


async def _verify(session: SessionDep, settings: Settings, phone: str, purpose: OtpPurpose, code: str) -> str:
    svc = OtpService(session, SmsOtpProvider(sms_sender(settings)), otp_key(settings), await load_settings(session))
    check = await svc.verify(phone, purpose, code)
    if not check.ok or check.phone_e164 is None:
        await session.commit()  # the attempt counts
        messages = {
            "invalid_phone": "Use a Nigerian mobile number.",
            "no_code": "Ask for a code first.",
            "expired": "That code has expired. Ask for a new one.",
            "too_many_attempts": "Too many wrong tries. Ask for a new code.",
            "wrong_code": "That code isn't right.",
        }
        raise ProblemError(
            422,
            "Code not accepted",
            messages[check.failure or "wrong_code"],
            code=check.failure,
            attempts_left=check.attempts_left,
        )
    return check.phone_e164


# ---- checkout ----


class SavedPlace(BaseModel):
    label: str = Field(min_length=1, max_length=40)  # Home, Office or a name the customer chose
    address_text: str | None = Field(default=None, max_length=200)  # what the customer confirmed
    place_id: str | None = Field(default=None, max_length=255)  # Google, when a suggestion was picked
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    landmark: str | None = Field(default=None, max_length=200)


class CheckoutIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    phone: str = Field(min_length=7, max_length=32)
    code: str = Field(min_length=6, max_length=6)
    consent_version: str = Field(min_length=1, max_length=40)
    vehicle: str | None = Field(default=None, max_length=32)
    saved_places: list[SavedPlace] = Field(default_factory=list, max_length=20)


class CheckoutOut(BaseModel):
    status: Literal["awaiting_payment"]
    token: str
    order: OrderOut
    saved_places: list[SavedPlace] = []


@router.post("/v1/orders/current/checkout", response_model=CheckoutOut)
async def checkout(
    body: CheckoutIn,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    runns_draft: Annotated[str | None, Cookie()] = None,
    runns_orders: Annotated[str | None, Cookie()] = None,
) -> CheckoutOut:
    svc = OrderService(session)
    order = await _draft(svc, runns_draft)
    views = await load_settings(session)
    if body.consent_version != views.get_str("privacy.policy_version"):
        raise ProblemError(422, "Please accept the current privacy notice", code="consent_outdated")
    phone = await _verify(session, settings, body.phone, "checkout", body.code)
    customer = await upsert_customer(session, phone, channel="web", name=(body.name or "").strip() or None)
    if customer.consent_version != body.consent_version:
        record_consent(customer, body.consent_version)
    try:
        result = await svc.confirm(
            order.id, Actor("customer", str(customer.id)), customer_id=customer.id, vehicle=body.vehicle
        )
    except OrderError as exc:
        await session.commit()  # keep the verified code consumed and the customer
        raise _problem(exc) from None
    if result.outcome == "refreshed" and result.refreshed is not None:
        out = await _view(svc, result.order, result.refreshed)
        await session.commit()
        raise ProblemError(
            409,
            "Prices were updated",
            "Your quote expired, so we worked out fresh prices. Check the new total.",
            code="quote_refreshed",
            order=out.model_dump(mode="json"),
        )
    if result.outcome == "unavailable":
        await session.commit()
        raise ProblemError(409, "No agent free right now", "Try another option or try again later.", code="unavailable")
    # The note for the agent opens the chat; saved places follow the customer (Phase 2.1).
    await chat_service.note_as_first_message(session, result.order)
    places = await sync_places(
        session,
        customer.id,
        [p.model_dump() for p in body.saved_places],
        limit=views.get_int("customers.max_saved_places"),
    )
    out = await _view(svc, result.order)
    await session.commit()
    token = result.order_token or ""
    tokens = [*[t for t in (runns_orders or "").split(".") if t][-(MAX_ORDER_TOKENS - 1) :], token]
    _cookie(response, ORDERS_COOKIE, ".".join(tokens), settings)
    response.delete_cookie(DRAFT_COOKIE, path="/")
    return CheckoutOut(
        status="awaiting_payment", token=token, order=out, saved_places=[SavedPlace(**p) for p in places]
    )


# ---- the order page ----


@router.get("/v1/orders/by-token/{token}", response_model=OrderOut)
async def order_by_token(token: str, session: SessionDep) -> OrderOut:
    svc = OrderService(session)
    return await _view(svc, await _by_order_token(svc, token))


class CancelPreviewOut(BaseModel):
    """What cancelling costs right now (Phase 4A Part B). kind: unpaid (nothing paid yet),
    free (full refund), fee (the payment fee is kept), help (ask Runns), none."""

    kind: Literal["unpaid", "free", "fee", "help", "none"]
    refund_kobo: int
    fee_kobo: int


@router.get("/v1/orders/by-token/{token}/cancel-preview", response_model=CancelPreviewOut)
async def cancel_preview(token: str, session: SessionDep) -> CancelPreviewOut:
    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    result = await cancellation.preview(session, order)
    return CancelPreviewOut(kind=result.kind, refund_kobo=result.refund_kobo, fee_kobo=result.fee_kobo)


@router.post("/v1/orders/by-token/{token}/cancel", response_model=OrderOut)
async def cancel_order(token: str, session: SessionDep) -> OrderOut:
    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    actor = Actor("customer", str(order.customer_id))
    try:
        if order.status in cancellation.UNPAID:
            await svc.cancel(order.id, actor, reason="web")
        else:
            await cancellation.cancel_paid(session, order, actor)
    except OrderError as exc:
        raise _problem(exc) from None
    except cancellation.CancelRefused as exc:
        raise ProblemError(
            409, exc.code.replace("_", " ").capitalize(), str(exc), code=exc.code, order_status=order.status.value
        ) from None
    out = await _view(svc, order)
    await session.commit()
    return out


class PayOut(BaseModel):
    status: Literal["not_live", "redirect", "account", "checkout"]
    message: str
    url: str | None
    # Paystack Checkout (web, once payments are live): open InlineJS with the access code.
    reference: str | None = None
    access_code: str | None = None
    amount_kobo: int | None = None
    public_key: str | None = None


@router.post("/v1/orders/by-token/{token}/pay", response_model=PayOut)
async def pay_order(token: str, session: SessionDep, settings: SettingsDep) -> PayOut:
    """Start paying. On the web with payments live this checks there is still an agent and
    the time to pay hasn't passed, then initialises a Paystack transaction for the exact total.
    Only the webhook (or the server's own Verify) funds the order, never the browser."""
    from app.payments.collect import CollectError, start_checkout
    from app.payments.provider import get_gateway

    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    gateway = get_gateway()
    if gateway is None or order.channel != "web":
        try:
            start = await svc.start_payment(order.id)
        except OrderError as exc:
            raise _problem(exc) from None
        await session.commit()
        return PayOut(status=start.status, message=start.message, url=start.url)
    # The agent was found before confirm and stays found while online (agents.offer_fresh_seconds),
    # so this refuses only when they went offline or took another order and nobody else near is free.
    supply = await svc.supply.check(order)
    if not supply.available:
        kept = ""
        if order.payment_expires_at is not None:
            from app.orders.slots import LAGOS

            kept = f" Your order is kept until {order.payment_expires_at.astimezone(LAGOS):%H:%M}."
        raise ProblemError(
            409,
            "Your agent is no longer free",
            f"Your agent just went offline or took another order, and no one else nearby is free. "
            f"No money was taken.{kept} Try again in a few minutes.",
            code="no_agent",
        )
    try:
        started = await start_checkout(
            session, order, gateway, settings, callback_url=f"{settings.web_base_url}/o/{token}"
        )
    except CollectError as exc:
        status = 503 if exc.code == "gateway_unavailable" else 409
        raise ProblemError(status, "Can't pay this order", str(exc), code=exc.code) from None
    await session.commit()
    return PayOut(
        status="checkout",
        message="Pay with card, bank transfer or USSD.",
        url=started.authorization_url or None,
        reference=started.reference,
        access_code=started.access_code,
        amount_kobo=started.amount_kobo,
        public_key=started.public_key,
    )


class PaymentStatusOut(BaseModel):
    status: str  # none | pending | success | failed | late | duplicate | mismatch | ...
    funded: bool
    reference: str | None = None
    channel: str | None = None


@router.get("/v1/orders/by-token/{token}/payment", response_model=PaymentStatusOut)
async def payment_status(token: str, session: SessionDep) -> PaymentStatusOut:
    """For "Confirming your payment…": polled by the order page."""
    from app.payments.collect import status_for
    from app.payments.provider import get_gateway

    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    view = await status_for(session, order, get_gateway())
    await session.commit()
    return PaymentStatusOut(**view)


class RefundOut(BaseModel):
    id: str
    amount_kobo: int
    reason: str
    status: str
    status_text: str
    needs_account: bool
    account_last4: str | None
    account_name: str | None
    created_at: datetime


@router.get("/v1/orders/by-token/{token}/refunds", response_model=list[RefundOut])
async def order_refunds(token: str, session: SessionDep) -> list[RefundOut]:
    from app.payments import refunds
    from app.payments.models import Refund

    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    rows = (
        await session.execute(select(Refund).where(Refund.order_id == order.id).order_by(Refund.created_at))
    ).scalars()
    return [RefundOut(**refunds.public(r)) for r in rows]


class RefundAccountIn(BaseModel):
    bank_code: str = Field(min_length=2, max_length=16)
    account_number: str = Field(min_length=10, max_length=10, pattern=r"^\d{10}$")


class RefundAccountOut(BaseModel):
    account_name: str
    account_last4: str


async def _refund_on(session: SessionDep, token: str, refund_id: str) -> Any:
    import uuid as _uuid

    from app.payments.models import Refund

    svc = OrderService(session)
    order = await _by_order_token(svc, token)
    try:
        rid = _uuid.UUID(refund_id)
    except ValueError:
        raise ProblemError(404, "Refund not found", code="not_found") from None
    refund = await session.get(Refund, rid, with_for_update=True)
    if refund is None or refund.order_id != order.id:
        raise ProblemError(404, "Refund not found", code="not_found")
    return refund


@router.post("/v1/orders/by-token/{token}/refunds/{refund_id}/account", response_model=RefundAccountOut)
async def refund_account(
    token: str, refund_id: str, body: RefundAccountIn, request: Request, session: SessionDep
) -> RefundAccountOut:
    """Needs attention: look up the account name for the customer to confirm."""
    from app.payments import refunds
    from app.payments.provider import get_gateway

    await per_ip_hour(session, request, "refund-account", "refunds.max_account_checks_per_ip_hour")
    refund = await _refund_on(session, token, refund_id)
    gateway = get_gateway()
    if gateway is None:
        raise ProblemError(503, "Payments are not enabled")
    try:
        name = await refunds.submit_account(
            session, refund, gateway, bank_code=body.bank_code, account_number=body.account_number
        )
    except refunds.RefundError as exc:
        await session.commit()
        raise ProblemError(422, "Check the account", str(exc), code=exc.code) from None
    await session.commit()
    return RefundAccountOut(account_name=name, account_last4=body.account_number[-4:])


@router.post("/v1/orders/by-token/{token}/refunds/{refund_id}/account/confirm", response_model=RefundOut)
async def refund_account_confirm(token: str, refund_id: str, session: SessionDep) -> RefundOut:
    from app.payments import refunds
    from app.payments.provider import get_gateway

    refund = await _refund_on(session, token, refund_id)
    gateway = get_gateway()
    if gateway is None:
        raise ProblemError(503, "Payments are not enabled")
    try:
        await refunds.confirm_account(session, refund, gateway)
    except refunds.RefundError as exc:
        raise ProblemError(409, "Can't send yet", str(exc), code=exc.code) from None
    await session.commit()
    return RefundOut(**refunds.public(refund))


class QuotePageOut(BaseModel):
    code: str
    items: list[ItemOut]
    basket_kobo: int
    quote: QuoteOut


@router.get("/v1/quotes/{token}", response_model=QuotePageOut)
async def quote_page(token: str, session: SessionDep) -> QuotePageOut:
    svc = OrderService(session)
    quote = await svc.quote_by_token(token)
    if quote is None:
        raise ProblemError(404, "Quote not found", "This quote has expired. Ask for fresh prices.", code="not_found")
    order = await session.get_one(Order, quote.order_id)
    view = await _view(svc, order)
    if view.quote is None or view.quote.version != quote.version:
        raise ProblemError(404, "Quote not found", "A newer quote replaced this one.", code="superseded")
    return QuotePageOut(code=view.code, items=view.items, basket_kobo=view.basket_kobo, quote=view.quote)


# ---- find my order ----


class FindIn(BaseModel):
    phone: str = Field(min_length=7, max_length=32)
    code: str = Field(min_length=6, max_length=6)


class ReorderItem(BaseModel):
    """One line of a past order, in the shape the app's draft list takes."""

    text: str
    name: str
    item_id: str | None
    unit: str | None
    cap_kobo: int | None
    quantity_milli: int | None


class FoundOrder(BaseModel):
    code: str
    status: str
    label: str  # the customer-facing status word, as on the order page
    created_at: datetime
    total_kobo: int | None
    basket_kobo: int
    landmark: str | None
    token: str  # a fresh link to the order page (/o/{token})
    items: list[ReorderItem]


class FoundOrders(BaseModel):
    orders: list[FoundOrder]


@router.post("/v1/orders/find", response_model=FoundOrders)
async def find_orders(body: FindIn, session: SessionDep, settings: SettingsDep) -> FoundOrders:
    """Your orders: the phone's recent orders, newest first, each with a fresh link to its page.
    The SMS code proves the phone, and a number that never ordered gets the same empty
    answer as one with no recent orders. Only checked-out orders carry a phone."""
    phone = await _verify(session, settings, body.phone, "find_order", body.code)
    customer = (await session.execute(select(Customer).where(Customer.phone_e164 == phone))).scalar_one_or_none()
    if customer is None:
        return FoundOrders(orders=[])
    views = await load_settings(session)
    since = datetime.now(UTC) - timedelta(days=views.get_int("orders.history_days"))
    stmt = (
        select(Order)
        .where(Order.customer_id == customer.id, Order.created_at >= since)
        .order_by(Order.created_at.desc())
        .limit(views.get_int("orders.history_limit"))
    )
    orders = list((await session.execute(stmt)).scalars())
    rows = (
        await session.execute(
            select(OrderItem)
            .where(OrderItem.order_id.in_([o.id for o in orders]))
            .order_by(OrderItem.order_id, OrderItem.position)
        )
    ).scalars()
    items: dict[Any, list[ReorderItem]] = {}
    for i in rows:
        items.setdefault(i.order_id, []).append(
            ReorderItem(
                text=i.raw_text or i.name,
                name=i.name,
                item_id=str(i.price_index_item_id) if i.price_index_item_id else None,
                unit=i.unit,
                cap_kobo=i.cap_kobo,
                quantity_milli=i.quantity_milli,
            )
        )
    found = []
    for order in orders:
        token, digest = new_token()
        session.add(OrderAccessToken(order_id=order.id, token_hash=digest, kind="order"))
        found.append(
            FoundOrder(
                code=order.code,
                status=order.status.value,
                label=status_label(order.status),
                created_at=order.created_at,
                total_kobo=order.total_kobo,
                basket_kobo=order.basket_kobo,
                landmark=order.landmark,
                token=token,
                items=items.get(order.id, []),
            )
        )
    await session.commit()
    return FoundOrders(orders=found)
