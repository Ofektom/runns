"""Per-customer conversation state, shared by every chat channel."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("customer_id", "channel", name="uq_conversations_customer_channel"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(32), default="idle", server_default="idle")
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    service_window_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    free_entry_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    referral: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    handover_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    handover_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_redirect_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
