"""Paystack webhook (CLAUDE.md rules 4 and 5).

POST checks `x-paystack-signature` (HMAC-SHA512 of the raw body with the secret key) before
anything else: a bad or missing signature gets 401 and nothing is stored. A good one stores
the raw payload in `provider_events` (unique per event + reference, so a repeat does nothing)
and defers `payments.process_event` in the same transaction, then returns 200.

While payments are off (PAYMENT_PROVIDER=off or no secret key) it answers 503.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import orjson
import structlog
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.core.http import client_ip
from app.core.ids import uuid7
from app.jobs.defer import defer_in_tx
from app.payments.models import ProviderEvent
from app.payments.paystack import signature_ok

log = structlog.get_logger(__name__)

PROCESS_EVENT = "payments.process_event"

router = APIRouter(prefix="/v1/webhooks/paystack", tags=["payments"])
SettingsDep = Annotated[Settings, Depends(get_settings)]

bad_signatures = 0  # a counter only: a request without a good signature is never stored


def dedupe_key(event: str, data: dict[str, Any]) -> str:
    ref = data.get("reference") or data.get("id") or data.get("transaction_reference") or data.get("refund_reference")
    if ref is None and isinstance(data.get("customer"), dict):
        ref = data["customer"].get("customer_code")
    return f"{event}:{ref}"[:200]


@router.post("")
async def receive(request: Request, session: SessionDep, settings: SettingsDep) -> dict[str, Any]:
    global bad_signatures
    if not settings.payments_live or settings.paystack_secret_key is None:
        raise ProblemError(503, "Payments are not enabled", "This Runns server takes no payments yet.")
    body = await request.body()
    if not signature_ok(
        settings.paystack_secret_key.get_secret_value(), body, request.headers.get("x-paystack-signature")
    ):
        bad_signatures += 1
        log.warning("paystack_webhook_bad_signature", count=bad_signatures)
        raise ProblemError(401, "Invalid signature")
    allowed: list[str] = (await load_settings(session)).get("paystack.webhook_ips")
    if allowed and client_ip(request) not in allowed:
        log.warning("paystack_webhook_ip_refused")
        raise ProblemError(403, "Forbidden")
    try:
        payload = orjson.loads(body)
    except orjson.JSONDecodeError:
        raise ProblemError(400, "Body is not JSON") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ProblemError(400, "Body is not a Paystack event")
    event = str(payload.get("event") or "unknown")[:64]
    event_id = uuid7()
    inserted = (
        await session.execute(
            insert(ProviderEvent)
            .values(
                id=event_id,
                provider="paystack",
                event=event,
                dedupe_key=dedupe_key(event, payload["data"]),
                payload=payload,
                signature_ok=True,
            )
            .on_conflict_do_nothing(index_elements=["dedupe_key"])
            .returning(ProviderEvent.id)
        )
    ).scalar_one_or_none()
    if inserted is not None:
        await defer_in_tx(session, PROCESS_EVENT, event_id=str(event_id))
    await session.commit()
    return {"received": True}


async def process_event(session: AsyncSession, event_id: uuid.UUID) -> str:
    """Job body. Idempotent: an event is processed once (`processed_at`), and every handler
    is itself idempotent (journal keys, status checks under row locks)."""
    from app.payments import collect, refunds, transfers
    from app.payments.paystack import charge_from

    row = (
        await session.execute(select(ProviderEvent).where(ProviderEvent.id == event_id).with_for_update())
    ).scalar_one_or_none()
    if row is None or row.processed_at is not None:
        return "skipped"
    data: dict[str, Any] = row.payload.get("data") or {}
    outcome = "ignored"
    if row.event == "charge.success":
        outcome = await collect.apply_charge(session, charge_from(data))
    elif row.event.startswith("transfer."):
        outcome = "matched" if await transfers.on_event(session, row.event, data) else "unknown_transfer"
    elif row.event.startswith("refund."):
        outcome = "matched" if await refunds.on_event(session, row.event, data) else "unknown_refund"
    elif row.event.startswith("dedicatedaccount.assign."):
        from app.payments.dva import on_assign_event

        outcome = await on_assign_event(session, row.event, data)
    row.processed_at = datetime.now(UTC)
    row.error = None if outcome not in ("unknown_transfer", "unknown_refund") else outcome
    await session.commit()
    log.info("paystack_event_processed", paystack_event=row.event, outcome=outcome)
    return outcome
