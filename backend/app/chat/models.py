"""Order chat messages. Masked originals live apart, for admins and dispute evidence only."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.media.models
import app.orders.models  # noqa: F401  (foreign-key targets)
from app.core.db import Base
from app.core.ids import uuid7

SENDER_ROLES = ("customer", "agent", "ops", "system")
MESSAGE_KINDS = ("text", "photo", "voice", "approval", "notice")


class OrderMessage(Base):
    __tablename__ = "order_messages"
    __table_args__ = (
        Index("ix_order_messages_order_id", "order_id", "id"),
        UniqueConstraint("order_id", "client_id", name="uq_order_messages_client_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    sender_role: Mapped[str] = mapped_column(String(10))
    sender_id: Mapped[str | None] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(10), default="text", server_default="text")
    body: Mapped[str | None] = mapped_column(Text)
    media_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("media.id", ondelete="SET NULL"))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_approvals.id", ondelete="SET NULL")
    )
    client_id: Mapped[str | None] = mapped_column(String(64))
    masked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderMessageRaw(Base):
    """The original text of a masked message. Never served to the other party."""

    __tablename__ = "order_messages_raw"

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_messages.id", ondelete="CASCADE"), primary_key=True
    )
    original_body: Mapped[str] = mapped_column(Text)
