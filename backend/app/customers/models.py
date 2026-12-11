"""Customers (one per phone across channels), waitlist leads and one-time codes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Customer(TimestampMixin, Base):
    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    phone_e164: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str | None] = mapped_column(String(120))
    wa_name: Mapped[str | None] = mapped_column(String(120))
    first_channel: Mapped[str] = mapped_column(String(16))  # web | whatsapp
    acquisition_source: Mapped[str | None] = mapped_column(String(64))
    ref_code: Mapped[str | None] = mapped_column(String(40))
    ctwa_clid: Mapped[str | None] = mapped_column(String(255))
    consent_version: Mapped[str | None] = mapped_column(String(40))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_address: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # card_only: repeated rejected disputes; WhatsApp then offers the card link, never the
    # dedicated account (4B §3.9).
    payment_restriction: Mapped[str | None] = mapped_column(String(16))


class CustomerPlace(Base):
    """A saved delivery spot (Home, Office or a named place), synced from the device at checkout."""

    __tablename__ = "customer_places"
    __table_args__ = (UniqueConstraint("customer_id", "label", name="uq_customer_places_label"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(40))
    address_text: Mapped[str | None] = mapped_column(String(200))  # customer-confirmed
    place_id: Mapped[str | None] = mapped_column(String(255))
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    landmark: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Lead(Base):
    """Someone outside every delivery zone who wants to hear when Runns reaches them."""

    __tablename__ = "leads"
    __table_args__ = (Index("ix_leads_point", "point", postgresql_using="gist"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    landmark: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(16), default="out_of_zone", server_default="out_of_zone")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OtpChallenge(Base):
    """A one-time SMS code. Only an HMAC of the code is stored."""

    __tablename__ = "otp_challenges"
    __table_args__ = (Index("ix_otp_challenges_phone_purpose", "phone_e164", "purpose", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    phone_e164: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(20))  # checkout | find_order | agent_login
    code_hmac: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RateLimit(Base):
    """Fixed-window counters in Postgres (no Redis). Pruned after two days."""

    __tablename__ = "rate_limits"

    bucket: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
