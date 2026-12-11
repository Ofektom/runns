"""WhatsApp webhook payloads and the message log (both directions)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class WaWebhookEvent(Base):
    """A raw, signature-checked webhook body. Pruned after 30 days (CLAUDE.md rule 21)."""

    __tablename__ = "wa_webhook_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WaMessage(TimestampMixin, Base):
    """Every WhatsApp message, inbound and outbound (CLAUDE.md rule 11).

    Inbound rows are deduplicated by `wamid` (Meta's message.id). Outbound rows are the
    outbox: written with an `idempotency_key` in the same transaction as the change that
    caused them, then sent by a job that stores Meta's `wamid` and never sends twice.
    """

    __tablename__ = "wa_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    wamid: Mapped[str | None] = mapped_column(String(255), unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"), index=True
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[str] = mapped_column(String(24))
    body: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16))  # received | queued | sent | delivered | read | failed | skipped
    # From Meta's status callbacks: measured, not guessed.
    billable: Mapped[bool | None] = mapped_column(Boolean)
    pricing_category: Mapped[str | None] = mapped_column(String(32))
    pricing_model: Mapped[str | None] = mapped_column(String(32))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL"), index=True
    )  # 4B Part D: a message to or from a WhatsApp-mode agent
    # customer_order (priced into the order) | runns (help, handover, off-topic) | agent (Phase 4)
    billed_to: Mapped[str | None] = mapped_column(String(16))
    counts_toward_budget: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    error: Mapped[str | None] = mapped_column(Text)
