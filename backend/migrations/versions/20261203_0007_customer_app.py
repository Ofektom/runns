"""Customer app (Phase 2.1): markets registry, places, matched shopping area, purchases,
approvals, flags, order chat, saved places, image parse jobs and lead reasons.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _point() -> geoalchemy2.Geometry:
    return geoalchemy2.Geometry("POINT", srid=4326, spatial_index=False)


def _uuid() -> pg.UUID:  # type: ignore[type-arg]
    return pg.UUID(as_uuid=True)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    # ---- markets registry ----
    op.add_column("markets", sa.Column("point", _point(), nullable=True))
    op.add_column("markets", sa.Column("radius_m", sa.Integer(), server_default="150", nullable=False))
    op.add_column("markets", sa.Column("source", sa.String(16), server_default="admin", nullable=False))
    op.add_column("markets", sa.Column("external_ref", sa.String(255), nullable=True))
    op.add_column("markets", sa.Column("status", sa.String(16), server_default="pending", nullable=False))
    op.add_column("markets", sa.Column("verified_by", sa.String(64), nullable=True))
    op.add_column("markets", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("markets", "geofence", nullable=True)
    op.alter_column("markets", "is_active", server_default="false")
    # Existing rows are the seeded markets: active, verified, centred on their geofence.
    op.execute(
        """
        UPDATE markets SET point = ST_Centroid(geofence), source = 'seed',
               status = CASE WHEN is_active THEN 'active' ELSE 'rejected' END,
               verified_by = 'seed', verified_at = now()
        """
    )
    op.create_index("ix_markets_point", "markets", ["point"], postgresql_using="gist")
    op.create_unique_constraint("uq_markets_source_ref", "markets", ["source", "external_ref"])
    op.create_check_constraint("ck_markets_status", "markets", "status IN ('pending', 'active', 'rejected')")
    op.create_check_constraint("ck_markets_active_status", "markets", "is_active = (status = 'active')")
    op.create_check_constraint("ck_markets_active_point", "markets", "status <> 'active' OR point IS NOT NULL")

    op.create_table(
        "places",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("point", _point(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("external_ref", sa.String(64), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", "external_ref", name="uq_places_source_ref"),
    )
    op.create_index("ix_places_point", "places", ["point"], postgresql_using="gist")
    op.execute("CREATE INDEX ix_places_name_trgm ON places USING gin (lower(name) gin_trgm_ops)")

    # ---- orders: matched shopping area and the note for the agent ----
    op.add_column("orders", sa.Column("area_point", _point(), nullable=True))
    op.add_column("orders", sa.Column("area_radius_m", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("area_market_id", _uuid(), sa.ForeignKey("markets.id"), nullable=True))
    op.add_column("orders", sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("matched_point", _point(), nullable=True))
    op.add_column("orders", sa.Column("agent_note", sa.Text(), nullable=True))
    op.add_column(
        "orders",
        sa.Column("agent_note_media_id", _uuid(), sa.ForeignKey("media.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "order_approvals",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("order_id", _uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("order_item_id", _uuid(), sa.ForeignKey("order_items.id", ondelete="CASCADE"), nullable=True),
        sa.Column("delta_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("payload", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('leave_area', 'price_over', 'quantity_change', 'substitute')", name="ck_order_approvals_kind"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'auto_approved', 'declined', 'expired')",
            name="ck_order_approvals_status",
        ),
    )
    op.create_index("ix_order_approvals_order_id", "order_approvals", ["order_id"])
    op.create_index("ix_order_approvals_status_expires", "order_approvals", ["status", "expires_at"])

    op.create_table(
        "order_purchases",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("order_id", _uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_item_id", _uuid(), sa.ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("price_kobo", sa.BigInteger(), nullable=False),
        sa.Column("quantity_milli", sa.BigInteger(), nullable=True),
        sa.Column("photo_media_id", _uuid(), sa.ForeignKey("media.id", ondelete="SET NULL"), nullable=True),
        sa.Column("point", _point(), nullable=True),
        sa.Column("accuracy_m", sa.Integer(), nullable=True),
        sa.Column("market_id", _uuid(), sa.ForeignKey("markets.id"), nullable=True),
        sa.Column("place_kind", sa.String(10), server_default="shop", nullable=False),
        sa.Column("approval_id", _uuid(), sa.ForeignKey("order_approvals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("recorded_by", sa.String(64), nullable=True),
        sa.CheckConstraint("price_kobo >= 0", name="ck_order_purchases_price"),
    )
    op.create_index("ix_order_purchases_order_time", "order_purchases", ["order_id", "recorded_at"])

    op.create_table(
        "order_flags",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("order_id", _uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("evidence", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        sa.Column("reviewed_by", sa.String(64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_order_flags_order_id", "order_flags", ["order_id"])

    # ---- chat ----
    op.create_table(
        "order_messages",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("order_id", _uuid(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_role", sa.String(10), nullable=False),
        sa.Column("sender_id", sa.String(64), nullable=True),
        sa.Column("kind", sa.String(10), server_default="text", nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("media_id", _uuid(), sa.ForeignKey("media.id", ondelete="SET NULL"), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("approval_id", _uuid(), sa.ForeignKey("order_approvals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("client_id", sa.String(64), nullable=True),
        sa.Column("masked", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("order_id", "client_id", name="uq_order_messages_client_id"),
        sa.CheckConstraint(
            "sender_role IN ('customer', 'agent', 'ops', 'system')", name="ck_order_messages_sender_role"
        ),
        sa.CheckConstraint("kind IN ('text', 'photo', 'voice', 'approval', 'notice')", name="ck_order_messages_kind"),
    )
    op.create_index("ix_order_messages_order_id", "order_messages", ["order_id", "id"])
    op.create_table(
        "order_messages_raw",
        sa.Column("message_id", _uuid(), sa.ForeignKey("order_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("original_body", sa.Text(), nullable=False),
    )

    # ---- customers ----
    op.create_table(
        "customer_places",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("customer_id", _uuid(), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(40), nullable=False),
        sa.Column("point", _point(), nullable=False),
        sa.Column("landmark", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("customer_id", "label", name="uq_customer_places_label"),
    )
    op.create_index("ix_customer_places_customer_id", "customer_places", ["customer_id"])
    op.add_column("leads", sa.Column("reason", sa.String(16), server_default="out_of_zone", nullable=False))

    # Chat with Runns support goes live in this phase (the seed only inserts missing keys).
    op.execute("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.order_chat'")

    # ---- parsing ----
    op.add_column("parse_jobs", sa.Column("media_ids", pg.ARRAY(_uuid()), server_default="{}", nullable=False))


def downgrade() -> None:
    op.execute("UPDATE settings SET value = 'false'::jsonb WHERE key = 'features.order_chat'")
    op.drop_column("parse_jobs", "media_ids")
    op.drop_column("leads", "reason")
    op.drop_index("ix_customer_places_customer_id", table_name="customer_places")
    op.drop_table("customer_places")
    op.drop_table("order_messages_raw")
    op.drop_index("ix_order_messages_order_id", table_name="order_messages")
    op.drop_table("order_messages")
    op.drop_index("ix_order_flags_order_id", table_name="order_flags")
    op.drop_table("order_flags")
    op.drop_index("ix_order_purchases_order_time", table_name="order_purchases")
    op.drop_table("order_purchases")
    op.drop_index("ix_order_approvals_status_expires", table_name="order_approvals")
    op.drop_index("ix_order_approvals_order_id", table_name="order_approvals")
    op.drop_table("order_approvals")
    for column in (
        "agent_note_media_id",
        "agent_note",
        "matched_point",
        "matched_at",
        "area_market_id",
        "area_radius_m",
        "area_point",
    ):
        op.drop_column("orders", column)
    op.execute("DROP INDEX IF EXISTS ix_places_name_trgm")
    op.drop_index("ix_places_point", table_name="places")
    op.drop_table("places")
    op.drop_constraint("ck_markets_active_point", "markets", type_="check")
    op.drop_constraint("ck_markets_active_status", "markets", type_="check")
    op.drop_constraint("ck_markets_status", "markets", type_="check")
    op.drop_constraint("uq_markets_source_ref", "markets", type_="unique")
    op.drop_index("ix_markets_point", table_name="markets")
    # Markets created after the upgrade may have no geofence: give them a small square.
    op.execute(
        """
        UPDATE markets SET geofence = ST_Envelope(ST_Buffer(point::geography, radius_m)::geometry)
        WHERE geofence IS NULL AND point IS NOT NULL
        """
    )
    op.execute("DELETE FROM markets WHERE geofence IS NULL")
    op.alter_column("markets", "is_active", server_default="true")
    op.alter_column("markets", "geofence", nullable=False)
    for column in ("verified_at", "verified_by", "status", "external_ref", "source", "radius_m", "point"):
        op.drop_column("markets", column)
