"""Parse jobs for the web list screen, and measured AI usage per order."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

# Tables these rows refer to, so the mapper can resolve the foreign keys on its own.
import app.conversation.models
import app.media.models
import app.orders.models  # noqa: F401
from app.core.db import Base
from app.core.ids import uuid7


class AiUsage(Base):
    """One row per model call attempt, failed ones included (a fallback is attempt 2+ of the
    same `call_id`). Feeds the admin AI usage page."""

    __tablename__ = "ai_usage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL")
    )
    parse_key: Mapped[str | None] = mapped_column(String(64), index=True)
    call_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid7)
    attempt: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(16))  # text | vision | speech
    task: Mapped[str] = mapped_column(String(16))  # list_text | list_photo | voice | proof_code
    outcome: Mapped[str] = mapped_column(String(16), default="ok", server_default="ok")
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    audio_seconds: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    cost_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class ListParse(Base):
    """One row per list parsed (typed or spoken): how many lines the rules handled, how many a
    model, and how many were left. "Rules handled 71% of lines" on the admin AI usage page.
    Pruned after `ai.stats_keep_days`."""

    __tablename__ = "list_parses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"))
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL")
    )
    parse_key: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(8))  # text | voice
    lines_total: Mapped[int] = mapped_column(Integer)
    lines_rules: Mapped[int] = mapped_column(Integer)
    lines_ai: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class ParseJob(Base):
    """A list or voice note being parsed for the web list screen. Pruned after a day."""

    __tablename__ = "parse_jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # text | voice | image | pdf
    status: Mapped[str] = mapped_column(String(12), default="pending", server_default="pending")
    market_slug: Mapped[str | None] = mapped_column(String(64))
    input_text: Mapped[str | None] = mapped_column(Text)
    media_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("media.id", ondelete="SET NULL"))
    media_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list, server_default="{}")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
