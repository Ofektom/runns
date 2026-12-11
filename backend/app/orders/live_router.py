"""The customer's order after checkout: tracking, Call agent, chat and approvals (by link
token), and the note for the agent on the draft. Nothing here returns a phone number or a
market: calls redirect straight to the dialer and are logged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Cookie, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.chat import service as chat
from app.core.config import get_settings
from app.core.errors import ProblemError
from app.dispatch.assignments import DbAssignments
from app.media.models import MediaRecord
from app.media.service import signed_url
from app.media.store import MediaKind, MediaStoreError
from app.media.upload import upload_body
from app.notify import service as notices
from app.orders import tracking
from app.orders.models import Order
from app.orders.purchases import PurchaseRejected, Purchases
from app.orders.service import OrderService
from app.orders.state_machine import Actor
from app.public.limits import per_ip_hour

router = APIRouter(tags=["orders"])

_override: tracking.AssignmentLookup | None = None


def use_assignments(lookup: tracking.AssignmentLookup | None) -> None:
    """Tests plug in their own lookup; None restores the real one (`DbAssignments`)."""
    global _override
    _override = lookup


def _lookup(session: SessionDep) -> tracking.AssignmentLookup:
    return _override or DbAssignments(session)


async def _order(session: SessionDep, token: str) -> Order:
    order = await OrderService(session).by_token(token, "order")
    if order is None:
        raise ProblemError(404, "Order not found", "This link isn't valid.", code="not_found")
    return order


def _customer(order: Order) -> Actor:
    return Actor("customer", str(order.customer_id) if order.customer_id else None)


# ---- tracking and calls ----


class TrackingAgent(BaseModel):
    first_name: str
    initials: str
    rating_tenths: int
    vehicle: str


class TrackingPoint(BaseModel):
    lat: float
    lng: float
    at: str | None = None
    landmark: str | None = None
    address_text: str | None = None


class TrackingItem(BaseModel):
    name: str
    state: Literal["waiting", "bought", "needs_ok", "auto_approved", "skipped"]
    # What the agent recorded, shown once delivered (4B 0.20).
    paid_kobo: int | None = None
    paid_quantity_milli: int | None = None
    unit: str | None = None


class TrackingApproval(BaseModel):
    id: str
    kind: str
    item: str | None
    delta_kobo: int
    expires_at: str | None


class TrackingOut(BaseModel):
    """The tracking page. No phone numbers, no markets."""

    code: str
    status: str
    label: str
    steps_done: int  # of Paid, Shopping, On the way, Delivered
    live: bool
    eta_minutes: int | None
    delivered_at: str | None = None
    shopped_by: str | None = None  # the foot agent, after a hand-off to a rider (4B)
    start_by: str | None = None  # bought, the delivery starts by then (decision 10)
    vehicle: str | None
    agent: TrackingAgent | None
    street: str | None = None  # the road the agent is on, when known
    agent_position: TrackingPoint | None
    delivery: TrackingPoint | None
    items: list[TrackingItem]
    items_bought: int
    items_total: int
    held_kobo: int | None
    released_kobo: int
    total_kobo: int | None
    payment_expires_at: str | None
    approvals: list[TrackingApproval]
    unread: int
    chat_open: bool
    can_call: bool
    is_sample: bool
    features: dict[str, bool]
    # Phase 4A
    delivery_pin: str | None = None  # only at the gate, or once the agent is close
    agent_last_seen_s: int | None = None  # seconds since the agent's last fix, once stale
    can_cancel: bool = False
    cancel_kind: Literal["unpaid", "free", "fee", "help", "none"] = "none"
    # Phase 4B: report a problem (at the gate, or within disputes.window_hours of delivery)
    can_report: bool = False
    report_until: str | None = None
    has_report: bool = False  # one report per order: show its card instead


@router.get("/v1/orders/by-token/{token}/tracking", response_model=TrackingOut)
async def order_tracking(token: str, session: SessionDep) -> dict[str, Any]:
    order = await _order(session, token)
    out = await tracking.payload(session, order, _lookup(session))
    await notices.mark_read(session, order.id, "customer")  # seen: no SMS for what's on screen
    await session.commit()
    return out


@router.get("/v1/orders/by-token/{token}/call", response_class=RedirectResponse, status_code=302)
async def call_agent(token: str, session: SessionDep) -> RedirectResponse:
    """Logs the call and sends the phone to its dialer. The number never appears in our pages."""
    order = await _order(session, token)
    try:
        phone = await tracking.call_target(session, order, _lookup(session), _customer(order))
    except tracking.CallClosed:
        raise ProblemError(
            409, "Calling isn't open", "Calling opens when your agent starts shopping.", code="call_closed"
        ) from None
    await session.commit()
    response = RedirectResponse(f"tel:{phone}", status_code=302)
    response.headers["Cache-Control"] = "no-store"
    return response


# ---- chat ----


class MessageOut(BaseModel):
    id: uuid.UUID
    sender: Literal["customer", "agent", "ops", "system"]
    kind: str
    body: str | None
    media_url: str | None  # signed, expires within minutes
    duration_ms: int | None
    approval_id: uuid.UUID | None
    masked: bool
    created_at: datetime
    read: bool


class ThreadOut(BaseModel):
    messages: list[MessageOut]
    open: bool
    unread: int


def _message_out(entry: chat.ChatEntry) -> MessageOut:
    m = entry.message
    url = None
    if entry.media is not None:
        try:
            url = signed_url(entry.media)
        except MediaStoreError:
            url = None
    return MessageOut(
        id=m.id,
        sender=m.sender_role,
        kind=m.kind,
        body=m.body,
        media_url=url,
        duration_ms=m.duration_ms,
        approval_id=m.approval_id,
        masked=m.masked,
        created_at=m.created_at,
        read=m.read_at is not None,
    )


@router.get("/v1/orders/by-token/{token}/messages", response_model=ThreadOut)
async def list_messages(token: str, session: SessionDep, after: uuid.UUID | None = None) -> ThreadOut:
    order = await _order(session, token)
    entries = await chat.thread(session, order.id, after=after)
    return ThreadOut(
        messages=[_message_out(e) for e in entries],
        open=chat.is_open(order),
        unread=await chat.unread(session, order.id, "customer"),
    )


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=chat.MAX_BODY)
    client_id: str = Field(min_length=8, max_length=64)


def _chat_problem(exc: chat.ChatError) -> ProblemError:
    return ProblemError(409 if exc.code == "chat_closed" else 422, "Message not sent", str(exc), code=exc.code)


@router.post("/v1/orders/by-token/{token}/messages", response_model=MessageOut, status_code=201)
async def send_message(token: str, body: MessageIn, request: Request, session: SessionDep) -> MessageOut:
    order = await _order(session, token)
    await per_ip_hour(session, request, "chat", "chat.max_messages_per_ip_hour")
    try:
        message = await chat.post(session, order, role="customer", body=body.body, client_id=body.client_id)
    except chat.ChatError as exc:
        raise _chat_problem(exc) from None
    await session.commit()
    return _message_out(chat.ChatEntry(message, None))


async def _upload(request: Request, session: SessionDep, kind: MediaKind) -> MediaRecord:
    return await upload_body(request, session, kind)


@router.post("/v1/orders/by-token/{token}/messages/media", response_model=MessageOut, status_code=201)
async def send_media(
    token: str,
    request: Request,
    session: SessionDep,
    kind: Annotated[Literal["photo", "voice"], Query()],
    client_id: Annotated[str, Query(min_length=8, max_length=64)],
) -> MessageOut:
    """A photo (JPEG, PNG or WebP) or a voice message (Ogg/Opus, ≤ `voice.chat_max_seconds`)."""
    order = await _order(session, token)
    if not chat.is_open(order):
        raise ProblemError(409, "Message not sent", "this order's chat is closed", code="chat_closed")
    await per_ip_hour(session, request, "chat", "chat.max_messages_per_ip_hour")
    record = await _upload(request, session, MediaKind.chat_photo if kind == "photo" else MediaKind.chat_voice)
    if kind == "voice":
        limit = (await load_settings(session)).get_int("voice.chat_max_seconds")
        if (record.duration or 0) > limit + 1:
            raise ProblemError(422, "Voice message too long", f"Keep it under {limit} seconds.", code="too_long")
    message = await chat.post(
        session,
        order,
        role="customer",
        kind=kind,
        media_id=record.id,
        duration_ms=int((record.duration or 0) * 1000) if kind == "voice" else None,
        client_id=client_id,
    )
    await session.commit()
    return _message_out(chat.ChatEntry(message, record))


@router.post("/v1/orders/by-token/{token}/messages/read", status_code=204)
async def read_messages(token: str, session: SessionDep) -> None:
    order = await _order(session, token)
    await chat.mark_read(session, order.id, "customer")
    await session.commit()


# ---- approvals ----


class DecisionIn(BaseModel):
    decision: Literal["approve", "decline"]


@router.post("/v1/orders/by-token/{token}/approvals/{approval_id}")
async def decide_approval(token: str, approval_id: uuid.UUID, body: DecisionIn, session: SessionDep) -> dict[str, str]:
    order = await _order(session, token)
    try:
        approval = await Purchases(session, now=datetime.now(UTC)).decide(
            order.id, approval_id, body.decision == "approve", _customer(order)
        )
    except PurchaseRejected as exc:
        await session.commit()  # an expiry found here is kept
        status = 404 if exc.code == "not_found" else 409
        raise ProblemError(status, "Can't change that", str(exc), code=exc.code) from None
    await session.commit()
    return {"status": approval.status}


# ---- the note for the agent (draft) ----


@router.post("/v1/orders/current/note-voice", status_code=204)
async def note_voice(
    request: Request, session: SessionDep, runns_draft: Annotated[str | None, Cookie()] = None
) -> None:
    """A voice note for the agent (Ogg/Opus, ≤ `voice.note_max_seconds`). Not transcribed."""
    order = await OrderService(session).by_token(runns_draft, "draft") if runns_draft else None
    if order is None:
        raise ProblemError(404, "No order in progress", "Start a new order.", code="no_draft")
    await per_ip_hour(session, request, "chat", "chat.max_messages_per_ip_hour")
    record = await _upload(request, session, MediaKind.chat_voice)
    limit = (await load_settings(session)).get_int("voice.note_max_seconds")
    if (record.duration or 0) > limit + 1:
        raise ProblemError(422, "Voice note too long", f"Keep it under {limit} seconds.", code="too_long")
    order.agent_note_media_id = record.id
    await session.commit()


@router.delete("/v1/orders/current/note-voice", status_code=204)
async def delete_note_voice(session: SessionDep, runns_draft: Annotated[str | None, Cookie()] = None) -> None:
    order = await OrderService(session).by_token(runns_draft, "draft") if runns_draft else None
    if order is None:
        raise ProblemError(404, "No order in progress", "Start a new order.", code="no_draft")
    order.agent_note_media_id = None
    await session.commit()


# ---- push (Phase 4A) ----


class PushKeyOut(BaseModel):
    enabled: bool
    public_key: str | None


@router.get("/v1/orders/by-token/{token}/push-key", response_model=PushKeyOut)
async def order_push_key(token: str, session: SessionDep) -> PushKeyOut:
    await _order(session, token)
    settings = get_settings()
    return PushKeyOut(enabled=settings.push_enabled, public_key=settings.vapid_public_key)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000, pattern=r"^https://")
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=8, max_length=100)


@router.post("/v1/orders/by-token/{token}/push-subscriptions", status_code=204)
async def order_push_subscribe(token: str, body: PushSubscriptionIn, session: SessionDep) -> None:
    """Order updates by web push on this browser (then SMS only if a notice stays unread)."""
    order = await _order(session, token)
    await notices.subscribe(session, "order", order.id, endpoint=body.endpoint, p256dh=body.p256dh, auth=body.auth)
    await session.commit()
