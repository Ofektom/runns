"""Agents: identity, status and tier (Phase 3 minimal, Phase 4A sign-up and KYC), their event
history, and the daily payout batches.

Agent status: applicant -> in_review -> active <-> suspended; in_review -> rejected -> in_review.
NIN, bank account number and guarantor phone are encrypted at the column level (rule 10)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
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
    # Phase 4A
    phone_e164: Mapped[str | None] = mapped_column(String(20), unique=True)
    first_name: Mapped[str | None] = mapped_column(String(60))
    last_name: Mapped[str | None] = mapped_column(String(60))
    reject_reason: Mapped[str | None] = mapped_column(Text)
    suspend_reason: Mapped[str | None] = mapped_column(Text)
    online: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    online_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rating_tenths: Mapped[int | None] = mapped_column(Integer)
    completed_orders: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    photo_media_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("media.id"))
    job_alerts: Mapped[str] = mapped_column(String(16), default="push_sms", server_default="push_sms")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # starts the KYC retention clock
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # bumped on sign-out


class AgentKyc(TimestampMixin, Base):
    """One agent's sign-up answers and KYC evidence; saved step by step (1-5)."""

    __tablename__ = "agent_kyc"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    step: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # next step to fill
    nin_enc: Mapped[str | None] = mapped_column(Text)
    nin_hmac: Mapped[str | None] = mapped_column(String(64), unique=True)  # one agent per NIN
    nin_last4: Mapped[str | None] = mapped_column(String(4))
    nin_name: Mapped[str | None] = mapped_column(String(160))  # the name as on the NIN, typed by the agent
    selfie_media_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("media.id"))
    id_doc_media_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("media.id"))
    provider: Mapped[str] = mapped_column(String(32), default="manual", server_default="manual")
    provider_result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    bank_code: Mapped[str | None] = mapped_column(String(16))
    bank_name: Mapped[str | None] = mapped_column(String(80))
    account_number_enc: Mapped[str | None] = mapped_column(Text)
    account_last4: Mapped[str | None] = mapped_column(String(4))
    resolved_name: Mapped[str | None] = mapped_column(String(160))
    name_match_bp: Mapped[int | None] = mapped_column(Integer)
    bank_fix_requested: Mapped[str | None] = mapped_column(Text)  # an admin's reason; cleared on a new account
    guarantor_name: Mapped[str | None] = mapped_column(String(120))
    guarantor_phone_enc: Mapped[str | None] = mapped_column(Text)
    guarantor_phone_last4: Mapped[str | None] = mapped_column(String(4))
    guarantor_relationship: Mapped[str | None] = mapped_column(String(60))
    guarantor_confirmed_by: Mapped[str | None] = mapped_column(String(64))
    guarantor_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    face_confirmed_by: Mapped[str | None] = mapped_column(String(64))
    face_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(32))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admin_note: Mapped[str | None] = mapped_column(Text)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentEvent(Base):
    """An agent's history: sign-up, review, tier, suspension, online changes, strikes."""

    __tablename__ = "agent_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    actor_type: Mapped[str] = mapped_column(String(16))  # agent | admin | system
    actor_id: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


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


class AgentWaState(Base):
    """A WhatsApp-mode agent's conversation with the bot (4B Part D): their 24-hour service
    window, the check-in pin and code selfie waiting to be paired, and item photos waiting
    for one batched acknowledgement."""

    __tablename__ = "agent_wa_state"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    window_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"))
    pin_lat: Mapped[float | None] = mapped_column(Float)
    pin_lng: Mapped[float | None] = mapped_column(Float)
    pin_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    selfie_media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.id", ondelete="SET NULL")
    )
    selfie_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    selfie_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ack_items: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    ack_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
