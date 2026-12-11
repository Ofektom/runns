"""The `wa.process_event` job: turn one stored webhook body into state changes.

Statuses update the outbound rows (delivery, Meta's pricing). Each inbound message is
deduplicated by `wamid` (insert ... on conflict do nothing: a duplicate stops there),
binds the customer and conversation, opens the 24-hour service window (and the 72-hour
free-entry window for an ad referral), passes the per-phone rate limit, and runs the
conversation. Idempotent: a processed event is skipped, and replies carry outbox keys.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import wa_mode
from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.channels.agents import AgentInbound
from app.channels.whatsapp.models import WaMessage, WaWebhookEvent
from app.channels.whatsapp.outbox import WhatsAppAdapter, apply_status
from app.channels.whatsapp.payload import InboundMessage, parse
from app.conversation.runner import Runner
from app.core.config import Settings
from app.core.ids import uuid7
from app.core.logging import mask_tail
from app.customers import rate_limit
from app.customers.service import upsert_customer

log = structlog.get_logger(__name__)

SERVICE_WINDOW = timedelta(hours=24)
FREE_ENTRY_WINDOW = timedelta(hours=72)


async def process_event(
    session: AsyncSession,
    event_id: uuid.UUID,
    settings: Settings,
    adapter: WhatsAppAdapter,
    runner: Runner | None = None,
) -> int:
    event = await session.get(WaWebhookEvent, event_id, with_for_update=True)
    if event is None or event.processed_at is not None:
        return 0
    messages, statuses = parse(event.raw)
    for status in statuses:
        await apply_status(session, status)
    handled = 0
    for message in messages:
        handled += await _inbound(session, message, settings, adapter, runner)
    event.processed_at = datetime.now(UTC)
    await session.commit()
    return handled


async def _wa_agent(session: AsyncSession, phone: str) -> Agent | None:
    """An active WhatsApp-mode agent with this phone, while the mode is on."""
    if not (await load_settings(session)).get_bool("features.agent_whatsapp_mode"):
        return None
    return (
        await session.execute(
            select(Agent).where(Agent.phone_e164 == phone, Agent.status == "active", Agent.channel == "whatsapp")
        )
    ).scalar_one_or_none()


def _agent_inbound(m: InboundMessage) -> AgentInbound:
    e = m.event
    if m.image_id:
        return AgentInbound(m.wamid, "image", text=m.caption, image_ref=f"wa:{m.image_id}")
    if e.kind == "location":
        return AgentInbound(m.wamid, "location", lat=e.lat, lng=e.lng)
    if e.kind == "choice":
        return AgentInbound(m.wamid, "choice", choice_id=e.choice_id)
    if e.kind == "text":
        return AgentInbound(m.wamid, "text", text=e.text)
    return AgentInbound(m.wamid, "other")


async def _inbound(
    session: AsyncSession, m: InboundMessage, settings: Settings, adapter: WhatsAppAdapter, runner: Runner | None
) -> int:
    row_id = uuid7()
    inserted = (
        await session.execute(
            pg_insert(WaMessage)
            .values(id=row_id, direction="in", wamid=m.wamid, type=m.type, body=m.raw, status="received")
            .on_conflict_do_nothing(index_elements=["wamid"])
            .returning(WaMessage.id)
        )
    ).scalar_one_or_none()
    if inserted is None:
        log.info("wa_inbound_duplicate")
        return 0

    agent = await _wa_agent(session, m.phone_e164)
    if agent is not None:  # 4B Part D: never the customer conversation
        message = await session.get_one(WaMessage, row_id)
        message.agent_id = agent.id
        await adapter.acknowledge(m.wamid)
        await wa_mode.handle(session, agent, _agent_inbound(m))
        return 1

    referral = m.referral or {}
    source = referral.get("source_type") or ("ref_code" if m.ref_code else None)
    customer = await upsert_customer(
        session,
        m.phone_e164,
        channel="whatsapp",
        wa_name=m.profile_name,
        ref_code=m.ref_code,
        ctwa_clid=referral.get("ctwa_clid"),
        source=source,
    )
    run = runner or Runner(session, adapter, settings)
    conv = await run.conversation_for(customer, "whatsapp")
    first_contact = conv.last_inbound_at is None
    conv.last_inbound_at = m.at
    conv.service_window_expires_at = m.at + SERVICE_WINDOW
    if m.referral and first_contact:
        conv.free_entry_expires_at = m.at + FREE_ENTRY_WINDOW
    if m.referral or m.ref_code:
        conv.referral = {**(conv.referral or {}), **referral, **({"ref_code": m.ref_code} if m.ref_code else {})}
    message = await session.get_one(WaMessage, row_id)
    message.customer_id = customer.id
    message.conversation_id = conv.id
    message.order_id = conv.order_id

    views = await load_settings(session)
    limit = await rate_limit.hit(
        session,
        rate_limit.bucket_key("wa-in", m.phone_e164),
        limit=views.get_int("wa.inbound_per_minute"),
        window_seconds=60,
    )
    if not limit.allowed:
        log.warning("wa_inbound_rate_limited", phone=mask_tail(m.phone_e164))
        message.status = "rate_limited"
        return 0

    await adapter.acknowledge(m.wamid)
    await run.handle(conv, m.event, trigger=m.wamid)
    return 1
