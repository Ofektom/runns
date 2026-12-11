"""Dispatch tables (Phase 4A): where agents are, and which agent was offered which order.

`rider_presence` and `rider_positions` keep the names of CLAUDE.md rule 20. In 4A every agent
delivers their own order, so every agent is the rider; 4B's riders use the same tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

import app.agents.models
import app.orders.models  # noqa: F401  (foreign-key target: orders)
from app.core.db import Base
from app.core.ids import uuid7


class RiderPresence(Base):
    """The latest fix of each agent (one row each); GiST-indexed for nearest-agent queries."""

    __tablename__ = "rider_presence"
    __table_args__ = (Index("ix_rider_presence_point", "point", postgresql_using="gist"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    accuracy_m: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RiderPosition(Base):
    """Sampled breadcrumbs during an order only; pruned after 30 days (rule 20)."""

    __tablename__ = "rider_positions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), index=True
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    accuracy_m: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DispatchOffer(Base):
    """One offer of one order's leg to one agent, open for `agents.pick_timeout_seconds` (or
    `dispatch.rider_offer_seconds` for a delivery leg). One open offer per leg (4B §3.4)."""

    __tablename__ = "dispatch_offers"
    __table_args__ = (
        UniqueConstraint("leg_id", "agent_id", name="uq_dispatch_offers_leg_agent"),
        Index(
            "uq_dispatch_offers_one_open",
            "leg_id",
            unique=True,
            postgresql_where=text("status = 'offered'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"))
    leg_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_legs.id", ondelete="CASCADE"), index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    # offered | accepted | declined | expired | withdrawn
    status: Mapped[str] = mapped_column(String(16), default="offered", server_default="offered")
    offered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    alert: Mapped[str] = mapped_column(String(8), default="none", server_default="none")  # push | sms | none
