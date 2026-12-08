"""Split-Milestone Escrow (internal name only, CLAUDE.md rule 14): tranches and milestones."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.agents.models
import app.orders.models  # noqa: F401  (foreign-key targets)
from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Tranche(TimestampMixin, Base):
    """Item money released to the agent, unlocked by a milestone. `seq` 1 is unlocked by M1."""

    __tablename__ = "tranches"
    __table_args__ = (
        UniqueConstraint("order_id", "seq", name="uq_tranches_order_seq"),
        Index("ix_tranches_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"))
    agent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id"))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))  # planned | extra
    amount_kobo: Mapped[int] = mapped_column(BigInteger)
    milestone: Mapped[str] = mapped_column(String(8))  # M1 | M2 | extra
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_approvals.id", ondelete="SET NULL")
    )
    # planned | unlocked | sending | sent | failed | reversed | cancelled
    status: Mapped[str] = mapped_column(String(12), default="planned", server_default="planned")
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    unlocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Milestone(Base):
    """The audit trail of every unlock attempt (passed or not)."""

    __tablename__ = "milestones"
    __table_args__ = (Index("ix_milestones_order_id", "order_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    agent_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id"))
    kind: Mapped[str] = mapped_column(String(4))  # M1 | M2
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    passed: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
