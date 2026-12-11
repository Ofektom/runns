"""Orders, items, legs, events, quote versions and access tokens.

`orders.status` is changed only by `app.orders.state_machine.transition()` (CLAUDE.md rule 6).
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.agents.models
import app.customers.models
import app.media.models  # noqa: F401  (foreign-key targets: customers, notes and purchase photos)
from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class OrderStatus(enum.StrEnum):
    """The full lifecycle from system-design §5, plus `cancelled`."""

    draft = "draft"
    quoted = "quoted"
    awaiting_payment = "awaiting_payment"
    expired = "expired"
    cancelled = "cancelled"
    funded = "funded"
    refunded = "refunded"
    agent_assigned = "agent_assigned"
    shopping = "shopping"
    extra_approval = "extra_approval"
    out_for_delivery = "out_for_delivery"
    arrived = "arrived"
    disputed = "disputed"
    completed = "completed"
    settled = "settled"


ORDER_STATUS = Enum(OrderStatus, name="order_status", values_callable=lambda e: [m.value for m in e])
# Human order codes are RN-1001, RN-1002, ... from this sequence (created by migration 0005).
ORDER_CODE_SEQ = Sequence("order_code_seq", start=1001, metadata=Base.metadata)
ORDER_CODE_DEFAULT = text("('RN-'::text || nextval('order_code_seq'::regclass))")


class Order(TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_status_payment_expires_at", "status", "payment_expires_at"),
        Index("ix_orders_delivery_point", "delivery_point", postgresql_using="gist"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    code: Mapped[str] = mapped_column(String(20), unique=True, server_default=ORDER_CODE_DEFAULT)
    run_type: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    details_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[OrderStatus] = mapped_column(ORDER_STATUS, default=OrderStatus.draft, server_default="draft")
    channel: Mapped[str] = mapped_column(String(16))  # web | whatsapp
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), index=True
    )
    market_choice: Mapped[str | None] = mapped_column(String(40))
    market_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("markets.id"), index=True)
    zone_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("zones.id"), index=True)
    delivery_point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    landmark: Mapped[str | None] = mapped_column(Text)
    address_text: Mapped[str | None] = mapped_column(String(200))  # customer-confirmed
    place_id: Mapped[str | None] = mapped_column(String(255))  # Google, when a suggestion was picked
    distance_m: Mapped[int | None] = mapped_column(Integer)
    slot_key: Mapped[str | None] = mapped_column(String(32))
    slot_date: Mapped[date | None] = mapped_column(Date)
    vehicle_class: Mapped[str | None] = mapped_column(String(32))
    agent_preference: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=lambda: {"kind": "best_match"}, server_default='{"kind": "best_match"}'
    )
    basket_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    total_kobo: Mapped[int | None] = mapped_column(BigInteger)
    quote_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    current_quote_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_quotes.id", ondelete="SET NULL", use_alter=True)
    )
    payment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Shopping area, set by the system at match time (Phase 2.1). Internal only.
    area_point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    area_radius_m: Mapped[int | None] = mapped_column(Integer)
    area_market_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("markets.id"))
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    matched_point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    agent_note: Mapped[str | None] = mapped_column(Text)
    agent_note_media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.id", ondelete="SET NULL")
    )
    # Phase 3: money. The agent doing the run (a sample agent until Phase 4's dispatch).
    agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id"), index=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Phase 4A: the delivery PIN. Never stored in plain text: the PIN is derived from a server key
    # and `pin_salt` (to show the customer) and checked against `pin_hash`.
    pin_salt: Mapped[str | None] = mapped_column(String(32))
    pin_hash: Mapped[str | None] = mapped_column(String(64))
    pin_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    pin_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 4B Part D: a WhatsApp-mode agent writes this on a card in their check-in and item photos.
    proof_code: Mapped[str | None] = mapped_column(String(3))
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (UniqueConstraint("order_id", "position", name="uq_order_items_order_position"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    price_index_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_index_items.id", ondelete="SET NULL")
    )
    raw_text: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(10))  # A | B | unpriced
    cap_kobo: Mapped[int | None] = mapped_column(BigInteger)
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger)
    unit: Mapped[str | None] = mapped_column(String(40))
    unit_price_kobo: Mapped[int | None] = mapped_column(BigInteger)
    buffer_kobo: Mapped[int | None] = mapped_column(BigInteger)
    est_kobo: Mapped[int | None] = mapped_column(BigInteger)
    est_weight_g: Mapped[int | None] = mapped_column(Integer)


class OrderLeg(Base):
    __tablename__ = "order_legs"
    __table_args__ = (UniqueConstraint("order_id", "seq", name="uq_order_legs_order_seq"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # shop | deliver | shop_deliver
    vehicle_class: Mapped[str] = mapped_column(String(32))
    # planned -> offered -> accepted -> in_progress -> awaiting_handoff (shop legs) -> done; or cancelled
    status: Mapped[str] = mapped_column(String(20), default="planned", server_default="planned")
    agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agents.id"), index=True)
    shopping_fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    delivery_fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handed_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_by: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # status "ready" (decision 10)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # deliver legs only (§3.5): the hand-off code, stored like the delivery PIN
    handoff_salt: Mapped[str | None] = mapped_column(String(64))
    handoff_hash: Mapped[str | None] = mapped_column(String(64))
    handoff_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    handoff_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meeting_point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    meeting_label: Mapped[str | None] = mapped_column(String(160))
    pickup_issue: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[OrderStatus | None] = mapped_column(ORDER_STATUS)
    to_status: Mapped[OrderStatus] = mapped_column(ORDER_STATUS)
    event: Mapped[str] = mapped_column(String(40))
    actor_type: Mapped[str] = mapped_column(String(16))  # customer | system | admin | agent
    actor_id: Mapped[str | None] = mapped_column(String(64))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderQuote(Base):
    """One quote version: an option per vehicle class, with the full cost breakdown."""

    __tablename__ = "order_quotes"
    __table_args__ = (UniqueConstraint("order_id", "version", name="uq_order_quotes_order_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(16))
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    selected_option: Mapped[str | None] = mapped_column(String(32))
    fee_rule_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # basket, distance and weight, blockers, notes, market (options hold the per-vehicle costs)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderAccessToken(Base):
    """Unguessable links to an order. Only SHA-256 hashes are stored."""

    __tablename__ = "order_access_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # draft | order
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderPurchase(Base):
    """One thing an agent bought: photo, price, quantity and where (Phase 4 writes these)."""

    __tablename__ = "order_purchases"
    __table_args__ = (Index("ix_order_purchases_order_time", "order_id", "recorded_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_items.id", ondelete="CASCADE")
    )
    price_kobo: Mapped[int] = mapped_column(BigInteger)
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger)
    photo_media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.id", ondelete="SET NULL")
    )
    point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    accuracy_m: Mapped[int | None] = mapped_column(Integer)
    market_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("markets.id"))
    # market | named_place | known_place | elsewhere (4B §3.17); "shop" on older rows
    place_kind: Mapped[str] = mapped_column(String(16), default="elsewhere", server_default="elsewhere")
    # ok | review (WhatsApp photo without a readable proof code: not proof until ops accept) | rejected
    proof_status: Mapped[str] = mapped_column(String(12), default="ok", server_default="ok")
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_approvals.id", ondelete="SET NULL")
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    recorded_by: Mapped[str | None] = mapped_column(String(64))


class OrderApproval(Base):
    """Something the customer must OK: leaving the area, a price or quantity change, a substitute."""

    __tablename__ = "order_approvals"
    __table_args__ = (Index("ix_order_approvals_status_expires", "status", "expires_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # price_over | quantity_change | substitute
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_items.id", ondelete="CASCADE")
    )
    delta_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderFlag(Base):
    """A possible-fraud signal for admin review. Flags block nothing on their own."""

    __tablename__ = "order_flags"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))  # outside_area_unapproved | outside_service_area | impossible_speed
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open")
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
