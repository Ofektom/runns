"""WhatsApp webhook (CLAUDE.md rules 4 and 5).

GET verifies the subscription. POST checks `X-Hub-Signature-256` (HMAC-SHA256 of the raw
body with WA_APP_SECRET) before anything else: a bad or missing signature gets 401 and
nothing is stored. A good one stores the raw payload and defers `process_event` in the
same transaction, then returns 200. No other work happens in the request.

While WhatsApp isn't configured, both answer 503.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Annotated, Any

import orjson
import structlog
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from app.auth.deps import SessionDep
from app.channels.whatsapp.models import WaWebhookEvent
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.core.ids import uuid7
from app.jobs.defer import defer_in_tx

log = structlog.get_logger(__name__)

PROCESS_EVENT = "wa.process_event"

router = APIRouter(prefix="/v1/webhooks/whatsapp", tags=["whatsapp"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _enabled(settings: Settings) -> None:
    if not settings.whatsapp_enabled:
        raise ProblemError(503, "WhatsApp is not enabled", "This Runns server has no WhatsApp number yet.")


def signature_ok(secret: str, body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@router.get("", response_class=PlainTextResponse)
async def verify(
    settings: SettingsDep,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> str:
    _enabled(settings)
    expected = settings.wa_verify_token.get_secret_value()  # type: ignore[union-attr]
    if mode != "subscribe" or token is None or not hmac.compare_digest(token, expected):
        raise ProblemError(403, "Verification failed")
    return challenge or ""


@router.post("")
async def receive(request: Request, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    _enabled(settings)
    body = await request.body()
    secret = settings.wa_app_secret.get_secret_value()  # type: ignore[union-attr]
    if not signature_ok(secret, body, request.headers.get("x-hub-signature-256")):
        log.warning("wa_webhook_bad_signature")
        raise ProblemError(401, "Invalid signature")
    try:
        payload = orjson.loads(body)
    except orjson.JSONDecodeError:
        raise ProblemError(400, "Body is not JSON") from None
    if not isinstance(payload, dict):
        raise ProblemError(400, "Body is not a JSON object")
    event_id = uuid7()
    session.add(WaWebhookEvent(id=event_id, raw=payload))
    await session.flush()
    await defer_in_tx(session, PROCESS_EVENT, event_id=str(event_id))
    await session.commit()
    return {"received": True}
