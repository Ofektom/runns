"""Agents (minimal in Phase 3, so tranches, wallets and payouts have an owner; Phase 4 extends
it with onboarding, KYC and presence) and the daily payout batches."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.payments.models  # noqa: F401  (foreign-key target: transfers)
from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Agent(TimestampMixin, Base):
    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    display_name: Mapped[str] = mapped_column(String(80))
    tier: Mapped[str] = mapped_column(String(4), default="T0", server_default="T0")  # T0 | T1 | T2
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    transport_mode: Mapped[str] = mapped_column(String(16))  # walker | bicycle | motorbike
    channel: Mapped[str] = mapped_column(String(16), default="pwa", server_default="pwa")  # pwa | whatsapp
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class PayoutBatch(Base):
    __tablename__ = "payout_batches"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    day: Mapped[date] = mapped_column(Date, unique=True)
    # pending_approval | approved | sending | done
    status: Mapped[str] = mapped_column(String(20), default="pending_approval", server_default="pending_approval")
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PayoutLine(Base):
    """One agent's (or rider's) payout for a day, or an instant withdrawal (no batch)."""

    __tablename__ = "payout_lines"
    __table_args__ = (UniqueConstraint("batch_id", "owner_id", name="uq_payout_lines_batch_owner"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payout_batches.id", ondelete="CASCADE")
    )
    owner_type: Mapped[str] = mapped_column(String(16))  # agent | rider
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    gross_kobo: Mapped[int] = mapped_column(BigInteger)  # wallet balance taken
    messages_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")  # rule 18 line item
    reserve_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")  # passed on (instant only)
    net_kobo: Mapped[int] = mapped_column(BigInteger)
    instant: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # planned | sending | sent | failed
    status: Mapped[str] = mapped_column(String(16), default="planned", server_default="planned")
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("transfers.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
