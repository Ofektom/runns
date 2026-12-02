"""Build and sign Cloud API webhook bodies the way Meta sends them.

Used by `make wa-simulate` (scripts/wa_simulate.py) and the tests, so both exercise the
real webhook: signature check, storage, the job and the engine.
"""

from __future__ import annotations

import hashlib
import hmac
import itertools
import time
from typing import Any

import orjson

_counter = itertools.count(1)


def wamid() -> str:
    return f"wamid.SIM{int(time.time() * 1000)}{next(_counter):06d}"


def envelope(
    *, phone_number_id: str = "100000000000001", messages: list[dict[str, Any]] | None = None,
    statuses: list[dict[str, Any]] | None = None, wa_id: str | None = None, name: str = "Ima",
) -> dict[str, Any]:  # fmt: skip
    value: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550000000", "phone_number_id": phone_number_id},
    }
    if messages:
        value["contacts"] = [{"profile": {"name": name}, "wa_id": wa_id or messages[0]["from"]}]
        value["messages"] = messages
    if statuses:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": value}]}],
    }


def _message(sender: str, kind: str, extra: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "from": sender,
        "id": fields.get("id") or wamid(),
        "timestamp": str(int(time.time())),
        "type": kind,
        **extra,
    }


def text(sender: str, body: str, **fields: Any) -> dict[str, Any]:
    message = _message(sender, "text", {"text": {"body": body}}, **fields)
    if fields.get("referral"):
        message["referral"] = fields["referral"]
    return message


def location(sender: str, lat: float, lng: float, name: str | None = None, **fields: Any) -> dict[str, Any]:
    loc: dict[str, Any] = {"latitude": lat, "longitude": lng}
    if name:
        loc["name"] = name
    return _message(sender, "location", {"location": loc}, **fields)


def choice(sender: str, choice_id: str, title: str = "", *, list_reply: bool = False, **fields: Any) -> dict[str, Any]:
    key = "list_reply" if list_reply else "button_reply"
    kind = "list_reply" if list_reply else "button_reply"
    return _message(
        sender, "interactive", {"interactive": {"type": kind, key: {"id": choice_id, "title": title}}}, **fields
    )


def voice(sender: str, media_id: str, **fields: Any) -> dict[str, Any]:
    return _message(
        sender, "audio", {"audio": {"id": media_id, "mime_type": "audio/ogg; codecs=opus", "voice": True}}, **fields
    )


def status(
    message_id: str, state: str, *, recipient: str, billable: bool = True, category: str = "service",
    pricing_model: str = "PMP",
) -> dict[str, Any]:  # fmt: skip
    return {
        "id": message_id,
        "status": state,
        "timestamp": str(int(time.time())),
        "recipient_id": recipient,
        "conversation": {"id": "CONVERSATION_ID", "origin": {"type": category}},
        "pricing": {"billable": billable, "pricing_model": pricing_model, "category": category},
    }


def signed(body: dict[str, Any], app_secret: str) -> tuple[bytes, dict[str, str]]:
    raw = orjson.dumps(body)
    digest = hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"Content-Type": "application/json", "X-Hub-Signature-256": f"sha256={digest}"}
