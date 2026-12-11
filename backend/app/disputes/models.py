"""A customer's report of a problem with items (Phase 4B §3.9): one record whether it was
raised at the gate (before the PIN) or after delivery."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Sequence, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.customers.models
import app.orders.models  # noqa: F401  (foreign-key targets)
from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7

# DP-1001, DP-1002, ... (created by migration 0014).
DISPUTE_CODE_SEQ = Sequence("dispute_code_seq", start=1001, metadata=Base.metadata)
DISPUTE_CODE_DEFAULT = text("('DP-'::text || nextval('dispute_code_seq'::regclass))")

REASONS = ("spoiled", "wrong_item", "short_quantity")
STATUSES = ("open", "upheld", "partial", "rejected")
FAULTS = ("shopping_agent", "rider", "none")
FAULT_CAUSES = ("handling", "selection", "trader", "produce")


class Dispute(TimestampMixin, Base):
    __tablename__ = "disputes"
    __table_args__ = (
        # One open dispute per order.
        Index("uq_disputes_one_open", "order_id", unique=True, postgresql_where=text("status = 'open'")),
        Index("ix_disputes_status_created_at", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    code: Mapped[str] = mapped_column(String(20), unique=True, server_default=DISPUTE_CODE_DEFAULT)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="SET NULL"), index=True
    )
    stage: Mapped[str] = mapped_column(String(16))  # at_gate (only, since 11 Dec 2026)
    # [{item_id, purchase_ids, name, reason, cost_kobo}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    photo_media_ids: Mapped[list[str]] = mapped_column(JSONB)
    customer_note: Mapped[str | None] = mapped_column(Text)
    # [{agent_id, role: shopper | rider, text, at}]
    replies: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    reply_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decide_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    escalated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    fault: Mapped[str | None] = mapped_column(String(16))
    fault_cause: Mapped[str | None] = mapped_column(String(16))
    refund_kobo: Mapped[int | None] = mapped_column(BigInteger)
    refund_to: Mapped[str] = mapped_column(String(8), default="source", server_default="source")  # source | credit
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note_to_customer: Mapped[str | None] = mapped_column(Text)
