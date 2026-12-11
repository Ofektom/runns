"""The WhatsApp outbox (CLAUDE.md rules 3 and 11).

`WhatsAppAdapter.queue()` writes a `wa_messages` row (direction out, status queued,
a unique idempotency key) in the caller's transaction and defers `send_message`. The
job sends only while the row has no `wamid`, and stores Meta's `wamid` on success, so
a retried job never sends twice. The one gap: a crash after Meta accepted the message
but before the commit; the retry then sends it again (logged, accepted; Graph has no
client idempotency key).

Outside the 24-hour service window nothing is sent (no templates in Phase 2): the row
is written as `skipped` so the attempt is still on record.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.channels.agents import Template
from app.channels.whatsapp.client import GraphClient, GraphError
from app.channels.whatsapp.models import WaMessage
from app.channels.whatsapp.payload import StatusUpdate
from app.channels.whatsapp.renderer import render, render_template
from app.conversation.messages import Reply
from app.conversation.models import Conversation
from app.core.config import Settings
from app.core.ids import uuid7
from app.core.logging import mask_tail
from app.customers.models import Customer
from app.jobs.defer import defer_in_tx

log = structlog.get_logger(__name__)

SEND_MESSAGE = "wa.send_message"
MAX_SEND_ATTEMPTS = 5

_STATUS_RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


class WhatsAppAdapter:
    channel = "whatsapp"

    def __init__(self, settings: Settings, graph: GraphClient | None = None, clock: object = None) -> None:
        self.settings = settings
        self._graph = graph
        self.now = clock if callable(clock) else (lambda: datetime.now(UTC))

    @property
    def graph(self) -> GraphClient:
        if self._graph is None:
            self._graph = GraphClient(self.settings)
        return self._graph

    async def queue(
        self,
        session: AsyncSession,
        conversation: Conversation,
        reply: Reply,
        *,
        key: str,
        billed_to: str,
        counts_toward_budget: bool,
        order_id: uuid.UUID | None,
    ) -> None:
        customer = await session.get_one(Customer, conversation.customer_id)
        payload = render(reply, customer.phone_e164.lstrip("+"))  # raises on a Meta limit breach
        window = conversation.service_window_expires_at
        open_window = window is not None and window > self.now()
        row_id = uuid7()
        inserted = (
            await session.execute(
                pg_insert(WaMessage)
                .values(
                    id=row_id,
                    direction="out",
                    idempotency_key=key[:200],
                    conversation_id=conversation.id,
                    customer_id=customer.id,
                    order_id=order_id,
                    type=payload["type"],
                    body=payload,
                    status="queued" if open_window else "skipped",
                    error=None if open_window else "outside_service_window",
                    billed_to=billed_to,
                    counts_toward_budget=counts_toward_budget,
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(WaMessage.id)
            )
        ).scalar_one_or_none()
        if inserted is None:
            log.info("wa_outbox_duplicate", key=key[:80])
            return
        if not open_window:
            log.warning("wa_outside_service_window", purpose=reply.purpose, to=mask_tail(customer.phone_e164))
            return
        await defer_in_tx(session, SEND_MESSAGE, message_id=str(row_id), queueing_lock=f"wa-send:{row_id}")

    async def send_to_agent(
        self,
        session: AsyncSession,
        agent: Agent,
        reply: Reply,
        *,
        key: str,
        order_id: uuid.UUID | None,
        window_open: bool,
        template: Template | None = None,
    ) -> bool:
        """A message to a WhatsApp-mode agent (4B Part D), billed to them. Inside their 24-hour
        window: the reply; outside it, only a template (offers), else recorded as skipped."""
        if not agent.phone_e164:
            return False
        to = agent.phone_e164.lstrip("+")
        if window_open:
            payload, status, error = render(reply, to), "queued", None
        elif template is not None:
            payload = render_template(template.name, template.params, to, template.button_payload)
            status, error = "queued", None
        else:
            payload, status, error = render(reply, to), "skipped", "outside_service_window"
        row_id = uuid7()
        inserted = (
            await session.execute(
                pg_insert(WaMessage)
                .values(
                    id=row_id, direction="out", idempotency_key=key[:200], agent_id=agent.id, order_id=order_id,
                    type=payload["type"], body=payload, status=status, error=error, billed_to="agent",
                    counts_toward_budget=False,
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(WaMessage.id)
            )
        ).scalar_one_or_none()  # fmt: skip
        if inserted is None or status != "queued":
            if status != "queued":
                log.warning("wa_agent_outside_window", purpose=reply.purpose, to=mask_tail(agent.phone_e164))
            return False
        await defer_in_tx(session, SEND_MESSAGE, message_id=str(row_id), queueing_lock=f"wa-send:{row_id}")
        return True

    async def fetch_media(self, ref: str, max_bytes: int) -> tuple[bytes, str | None]:
        info = await self.graph.media_info(ref.removeprefix("wa:"))
        return await self.graph.download(info.url, max_bytes)

    async def fetch_audio(self, ref: str, max_bytes: int) -> tuple[bytes, str | None]:
        info = await self.graph.media_info(ref.removeprefix("wa:"))
        return await self.graph.download(info.url, max_bytes)

    async def acknowledge(self, inbound_ref: str) -> None:
        try:
            await self.graph.mark_read(inbound_ref, typing=True)
        except GraphError as exc:
            log.info("wa_mark_read_failed", error=str(exc))


async def send_message(session: AsyncSession, message_id: uuid.UUID, graph: GraphClient, attempt: int) -> str:
    """Send one queued message. Returns the outcome; raises GraphError to ask for a retry."""
    row = (
        await session.execute(select(WaMessage).where(WaMessage.id == message_id).with_for_update())
    ).scalar_one_or_none()
    if row is None or row.direction != "out":
        return "missing"
    if row.wamid is not None or row.status != "queued":
        return "already_sent"
    try:
        wamid = await graph.send(row.body)
    except GraphError as exc:
        if exc.retryable and attempt < MAX_SEND_ATTEMPTS:
            log.warning("wa_send_retry", attempt=attempt, error=str(exc))
            raise
        row.status = "failed"
        row.error = str(exc)[:500]
        log.error("wa_send_failed", error=str(exc), attempts=attempt)
        await session.commit()
        return "failed"
    row.wamid = wamid
    row.status = "sent"
    await session.commit()
    return "sent"


async def apply_status(session: AsyncSession, update: StatusUpdate) -> bool:
    """Record Meta's delivery status and pricing on the outbound row (measured message cost)."""
    row = (
        await session.execute(select(WaMessage).where(WaMessage.wamid == update.wamid).with_for_update())
    ).scalar_one_or_none()
    if row is None:
        return False
    if update.status == "failed":
        row.status = "failed"
        row.error = update.error
    elif _STATUS_RANK.get(update.status, -1) > _STATUS_RANK.get(row.status, -1):
        row.status = update.status
    if update.billable is not None:
        row.billable = update.billable
    if update.pricing_category:
        row.pricing_category = update.pricing_category
    if update.pricing_model:
        row.pricing_model = update.pricing_model
    return True
