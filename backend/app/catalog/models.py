"""Catalog tables: settings, versioned fee rules, markets, zones and the price index."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin
from app.core.ids import uuid7


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[str | None] = mapped_column(String(64))


class Zone(TimestampMixin, Base):
    __tablename__ = "zones"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    area: Mapped[Any] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text)


MARKET_SOURCES = ("seed", "osm", "google", "admin", "agent")
MARKET_STATUSES = ("pending", "active", "rejected")


class Market(TimestampMixin, Base):
    """A market or shopping spot. Internal only: customers never see markets (Phase 2.1).

    `point` + `radius_m` is the market's circle; `is_active` mirrors `status == "active"`
    (a check constraint keeps them in step). Candidates from OpenStreetMap, agent dwell or
    Google start `pending` until an admin verifies them.
    """

    __tablename__ = "markets"
    __table_args__ = (
        UniqueConstraint("source", "external_ref", name="uq_markets_source_ref"),
        Index("ix_markets_point", "point", postgresql_using="gist"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    geofence: Mapped[Any | None] = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True))
    point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    radius_m: Mapped[int] = mapped_column(Integer, default=150, server_default="150")
    source: Mapped[str] = mapped_column(String(16), default="admin", server_default="admin")
    external_ref: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    verified_by: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opening_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    notes: Mapped[str | None] = mapped_column(Text)
    # The city whose market words (units) apply to this market's prices ("uyo").
    city: Mapped[str] = mapped_column(String(40), default="uyo", server_default="uyo")


class Place(Base):
    """A named road, area or landmark for customer search and reverse lookup (never a market)."""

    __tablename__ = "places"
    __table_args__ = (
        UniqueConstraint("source", "external_ref", name="uq_places_source_ref"),
        Index("ix_places_point", "point", postgresql_using="gist"),
        Index("ix_places_geom", "geom", postgresql_using="gist"),
        Index("ix_places_name_trgm", text("lower(name) gin_trgm_ops"), postgresql_using="gin"),
        CheckConstraint("is_active = NOT hidden", name="active_is_not_hidden"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(16))  # road | area | landmark
    # The representative point (the middle of a road's line), kept so older code still works.
    point: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    # The shape: a LineString for roads (points in the order entered), else the point.
    geom: Mapped[Any] = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=False))
    source: Mapped[str] = mapped_column(String(16))  # osm | admin
    external_ref: Mapped[str | None] = mapped_column(String(64))
    osm_id: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    hidden_reason: Mapped[str | None] = mapped_column(Text)
    admin_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[str | None] = mapped_column(String(64))


class FeeRule(Base):
    __tablename__ = "fee_rules"
    __table_args__ = (
        UniqueConstraint(
            "code", "zone_id", "version", name="uq_fee_rules_code_zone_version", postgresql_nulls_not_distinct=True
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    code: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    zone_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("zones.id", ondelete="RESTRICT"))
    rule: Mapped[dict[str, Any]] = mapped_column(JSONB)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PriceIndexItem(TimestampMixin, Base):
    """An item customers ask for, with its local names. Units and prices live in `item_units`
    and observations."""

    __tablename__ = "price_index_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    category: Mapped[str] = mapped_column(String(40))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class ItemUnit(Base):
    """A way an item is sold in a city's markets, in that city's words ("custard bucket", "cup",
    "heap" in Uyo), priced on its own. Units are never converted into one another."""

    __tablename__ = "item_units"
    __table_args__ = (UniqueConstraint("item_id", "city", "name", name="uq_item_units_item_city_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_index_items.id", ondelete="CASCADE"), index=True
    )
    city: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(40))  # what customers in the city call it
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    est_weight_g: Mapped[int] = mapped_column(Integer)  # one unit's weight, for the vehicle choice
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 0: the usual unit
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class PriceObservation(Base):
    """One observed price for one unit of an item at a market. Quotes use the median of recent ones."""

    __tablename__ = "price_observations"
    __table_args__ = (
        UniqueConstraint("unit_id", "market_id", "source", "import_batch", name="uq_price_observations_unit_batch"),
        Index("ix_price_observations_unit_market_time", "unit_id", "market_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_index_items.id", ondelete="CASCADE")
    )
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("item_units.id", ondelete="CASCADE"))
    market_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("markets.id", ondelete="RESTRICT"))
    price_kobo: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(20))  # import | sample | agent_receipt | admin
    import_batch: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
