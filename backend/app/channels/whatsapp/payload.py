"""Read Cloud API webhook bodies into channel-neutral inbound events and status updates."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.conversation.messages import InboundEvent

# Ad and campaign codes customers paste or that a click-to-WhatsApp ad pre-fills:
# "Hi Runns RX-IG-07" -> ref code RX-IG-07, text "Hi Runns".
REF_CODE = re.compile(r"\b(R[A-Z0-9]{1,3}(?:-[A-Z0-9]{1,10}){1,3})\b")


@dataclass(frozen=True)
class InboundMessage:
    wamid: str
    phone_e164: str
    profile_name: str | None
    at: datetime
    type: str
    event: InboundEvent
    wa_media_id: str | None = None
    image_id: str | None = None  # a photo (agents in WhatsApp mode send these; 4B Part D)
    caption: str | None = None
    referral: dict[str, Any] | None = None
    ref_code: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StatusUpdate:
    wamid: str
    status: str  # sent | delivered | read | failed
    at: datetime
    billable: bool | None
    pricing_category: str | None
    pricing_model: str | None
    conversation_id: str | None
    conversation_origin: str | None
    error: str | None


def _when(value: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError):
        return datetime.now(UTC)


def _event(message: dict[str, Any]) -> tuple[InboundEvent, str | None]:
    kind = message.get("type")
    if kind == "text":
        return InboundEvent("text", text=str(message.get("text", {}).get("body", ""))[:4096]), None
    if kind == "location":
        loc = message.get("location", {})
        name = " ".join(str(loc.get(k)) for k in ("name", "address") if loc.get(k)) or None
        return InboundEvent("location", lat=float(loc["latitude"]), lng=float(loc["longitude"]), place_name=name), None
    if kind == "interactive":
        reply = message.get("interactive", {})
        picked = reply.get("button_reply") or reply.get("list_reply") or {}
        return InboundEvent("choice", choice_id=str(picked.get("id", ""))[:200]), None
    if kind == "button":  # quick-reply buttons on template messages
        return InboundEvent("choice", choice_id=str(message.get("button", {}).get("payload", ""))[:200]), None
    if kind == "audio":
        media_id = str(message.get("audio", {}).get("id", ""))
        return InboundEvent("media", media_public_id=f"wa:{media_id}"), media_id
    # Images, stickers, documents and the rest: nothing to act on; treated as empty text.
    return InboundEvent("text", text=""), None


def parse(body: dict[str, Any]) -> tuple[list[InboundMessage], list[StatusUpdate]]:
    messages: list[InboundMessage] = []
    statuses: list[StatusUpdate] = []
    for entry in body.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts", []) or []}
            for message in value.get("messages", []) or []:
                sender = str(message.get("from", ""))
                if not sender.isdigit():
                    continue
                event, media_id = _event(message)
                image = message.get("image") if message.get("type") == "image" else None
                ref_code = None
                if event.kind == "text" and event.text:
                    match = REF_CODE.search(event.text)
                    if match:
                        ref_code = match.group(1)
                        stripped = (event.text[: match.start()] + event.text[match.end() :]).strip()
                        event = InboundEvent("text", text=stripped)
                messages.append(
                    InboundMessage(
                        wamid=str(message["id"]),
                        phone_e164=f"+{sender}",
                        profile_name=names.get(sender),
                        at=_when(message.get("timestamp")),
                        type=str(message.get("type", "unknown")),
                        event=event,
                        wa_media_id=media_id,
                        image_id=str(image.get("id")) if image and image.get("id") else None,
                        caption=str(image.get("caption", ""))[:1024] if image else None,
                        referral=message.get("referral"),
                        ref_code=ref_code,
                        raw=message,
                    )
                )
            for status in value.get("statuses", []) or []:
                pricing = status.get("pricing") or {}
                conversation = status.get("conversation") or {}
                errors = status.get("errors") or []
                error = None
                if errors:
                    first = errors[0]
                    error = f"{first.get('code')}: {first.get('title') or first.get('message') or ''}"[:500]
                statuses.append(
                    StatusUpdate(
                        wamid=str(status.get("id", "")),
                        status=str(status.get("status", "")),
                        at=_when(status.get("timestamp")),
                        billable=pricing.get("billable"),
                        pricing_category=pricing.get("category"),
                        pricing_model=pricing.get("pricing_model"),
                        conversation_id=conversation.get("id"),
                        conversation_origin=(conversation.get("origin") or {}).get("type"),
                        error=error,
                    )
                )
    return messages, statuses
