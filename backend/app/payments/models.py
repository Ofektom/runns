"""Payments, raw provider webhooks, dedicated accounts, transfers and refunds.

Money is integer kobo. Every `reference` is unique: it is the idempotency key Paystack sees
(CLAUDE.md rule 3). Bank account numbers are stored only encrypted (`*_enc`, rule 10).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.customers.models
import app.orders.models  # noqa: F401  (foreign-key targets)
from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Payment(TimestampMixin, Base):
    """One attempt to collect money for an order (a checkout, or a transfer into a DVA)."""

    __tablename__ = "payments"
    __table_args__ = (Index("ix_payments_order_id", "order_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"))
    provider: Mapped[str] = mapped_column(String(16))  # paystack
    kind: Mapped[str] = mapped_column(String(16))  # checkout | dva
    reference: Mapped[str] = mapped_column(String(100), unique=True)
    quote_version: Mapped[int | None] = mapped_column(Integer)
    amount_kobo: Mapped[int] = mapped_column(BigInteger)  # what we asked for
    paid_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    channel: Mapped[str | None] = mapped_column(String(20))  # card | bank_transfer | ussd | dva
    # initialized | pending | success | failed | abandoned | late | duplicate | mismatch
    status: Mapped[str] = mapped_column(String(16), default="initialized", server_default="initialized")
    access_code: Mapped[str | None] = mapped_column(String(100))
    payer_account_last4: Mapped[str | None] = mapped_column(String(4))
    payer_bank: Mapped[str | None] = mapped_column(String(80))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProviderEvent(Base):
    """A raw webhook, stored before any work is done (rule 4). Pruned after 30 days."""

    __tablename__ = "provider_events"
    __table_args__ = (Index("ix_provider_events_received_at", "received_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    provider: Mapped[str] = mapped_column(String(16))
    event: Mapped[str] = mapped_column(String(64))
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    signature_ok: Mapped[bool] = mapped_column(Boolean)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class DedicatedAccount(TimestampMixin, Base):
    """A customer's own bank account number for WhatsApp payments (features.whatsapp_dva)."""

    __tablename__ = "dedicated_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"), unique=True)
    paystack_customer_code: Mapped[str] = mapped_column(String(64))
    account_number_enc: Mapped[str | None] = mapped_column(Text)
    account_last4: Mapped[str | None] = mapped_column(String(4))
    bank_name: Mapped[str | None] = mapped_column(String(80))
    account_name: Mapped[str | None] = mapped_column(String(120))
    # pending | active | failed
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")


class TransferRecipient(TimestampMixin, Base):
    """A bank account Runns can send money to (agent, rider or a customer's refund account)."""

    __tablename__ = "transfer_recipients"
    __table_args__ = (Index("ix_transfer_recipients_owner", "owner_type", "owner_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    owner_type: Mapped[str] = mapped_column(String(16))  # agent | rider | customer
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bank_code: Mapped[str] = mapped_column(String(16))
    account_last4: Mapped[str] = mapped_column(String(4))
    account_number_enc: Mapped[str] = mapped_column(Text)
    account_name: Mapped[str] = mapped_column(String(120))
    recipient_code: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class Transfer(TimestampMixin, Base):
    """One attempt to send money out. Each attempt has its own reference `{key}-a{n}`."""

    __tablename__ = "transfers"
    __table_args__ = (
        Index("ix_transfers_purpose_ref", "purpose", "ref_id"),
        Index("ix_transfers_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    purpose: Mapped[str] = mapped_column(String(20))  # tranche | payout | refund_fallback | reserve_release
    ref_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # tranche, payout line or refund
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"))
    recipient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("transfer_recipients.id"))
    amount_kobo: Mapped[int] = mapped_column(BigInteger)
    fee_kobo: Mapped[int | None] = mapped_column(BigInteger)
    stamp_duty_kobo: Mapped[int | None] = mapped_column(BigInteger)
    idempotency_key: Mapped[str] = mapped_column(String(160))
    reference: Mapped[str] = mapped_column(String(180), unique=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # queued | pending | success | failed | reversed
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued")
    transfer_code: Mapped[str | None] = mapped_column(String(64))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Refund(TimestampMixin, Base):
    """Money going back to a customer. One open refund per payment at a time."""

    __tablename__ = "refunds"
    __table_args__ = (
        Index("ix_refunds_order_id", "order_id"),
        Index("ix_refunds_status", "status"),
        Index(
            "uq_refunds_one_open_per_payment",
            "payment_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'processing', 'needs_attention')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"))
    payment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("payments.id"))
    # change | skipped_item | cancelled | late_payment | duplicate | overpaid | mismatch | no_agent
    reason: Mapped[str] = mapped_column(String(20))
    amount_kobo: Mapped[int] = mapped_column(BigInteger)
    method: Mapped[str] = mapped_column(String(16), default="refund_api", server_default="refund_api")
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True)
    paystack_refund_id: Mapped[str | None] = mapped_column(String(64))
    # awaiting_approval | queued | pending | processing | needs_attention | processed | failed
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    account_bank_code: Mapped[str | None] = mapped_column(String(16))
    account_number_enc: Mapped[str | None] = mapped_column(Text)
    account_last4: Mapped[str | None] = mapped_column(String(4))
    account_name: Mapped[str | None] = mapped_column(String(120))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
