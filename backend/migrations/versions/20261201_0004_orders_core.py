"""Orders core: status enum, RN- code sequence, orders, items, legs, events, quotes, access tokens.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql as pg

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "draft",
    "quoted",
    "awaiting_payment",
    "expired",
    "cancelled",
    "funded",
    "refunded",
    "agent_assigned",
    "shopping",
    "extra_approval",
    "out_for_delivery",
    "arrived",
    "disputed",
    "completed",
    "settled",
)
ORDER_STATUS = pg.ENUM(*STATUSES, name="order_status", create_type=False)


def _fk(col: str, table: str, src: str, ondelete: str | None = None) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], [f"{table}.id"], name=f"fk_{src}_{col}_{table}", ondelete=ondelete)


def upgrade() -> None:
    ORDER_STATUS.create(op.get_bind(), checkfirst=True)
    op.execute("CREATE SEQUENCE order_code_seq START WITH 1001")
    op.create_table(
        "orders",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "code",
            sa.String(20),
            server_default=sa.text("('RN-'::text || nextval('order_code_seq'::regclass))"),
            nullable=False,
        ),
        sa.Column("run_type", sa.String(40), nullable=False),
        sa.Column("details", pg.JSONB(), nullable=False),
        sa.Column("details_version", sa.Integer(), nullable=False),
        sa.Column("status", ORDER_STATUS, server_default="draft", nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("customer_id", pg.UUID(as_uuid=True)),
        sa.Column("market_choice", sa.String(40)),
        sa.Column("market_id", pg.UUID(as_uuid=True)),
        sa.Column("zone_id", pg.UUID(as_uuid=True)),
        sa.Column("delivery_point", Geometry("POINT", srid=4326, spatial_index=False)),
        sa.Column("landmark", sa.Text()),
        sa.Column("distance_m", sa.Integer()),
        sa.Column("slot_key", sa.String(32)),
        sa.Column("slot_date", sa.Date()),
        sa.Column("vehicle_class", sa.String(32)),
        sa.Column("agent_preference", pg.JSONB(), server_default='{"kind": "best_match"}', nullable=False),
        sa.Column("basket_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("total_kobo", sa.BigInteger()),
        sa.Column("quote_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("current_quote_id", pg.UUID(as_uuid=True)),
        sa.Column("payment_expires_at", sa.DateTime(timezone=True)),
        sa.Column("is_sample", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        _fk("customer_id", "customers", "orders", "RESTRICT"),
        _fk("market_id", "markets", "orders"),
        _fk("zone_id", "zones", "orders"),
        sa.PrimaryKeyConstraint("id", name="pk_orders"),
        sa.UniqueConstraint("code", name="uq_orders_code"),
    )
    op.execute("ALTER SEQUENCE order_code_seq OWNED BY orders.code")
    op.create_index("ix_orders_customer_id", "orders", ["customer_id"])
    op.create_index("ix_orders_market_id", "orders", ["market_id"])
    op.create_index("ix_orders_zone_id", "orders", ["zone_id"])
    op.create_index("ix_orders_status_payment_expires_at", "orders", ["status", "payment_expires_at"])
    op.create_index("ix_orders_delivery_point", "orders", ["delivery_point"], postgresql_using="gist")

    op.create_table(
        "order_items",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("price_index_item_id", pg.UUID(as_uuid=True)),
        sa.Column("raw_text", sa.Text()),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("cap_kobo", sa.BigInteger()),
        sa.Column("quantity_milli", sa.BigInteger()),
        sa.Column("unit", sa.String(40)),
        sa.Column("unit_price_kobo", sa.BigInteger()),
        sa.Column("buffer_kobo", sa.BigInteger()),
        sa.Column("est_kobo", sa.BigInteger()),
        sa.Column("est_weight_g", sa.Integer()),
        _fk("order_id", "orders", "order_items", "CASCADE"),
        _fk("price_index_item_id", "price_index_items", "order_items", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_order_items"),
        sa.UniqueConstraint("order_id", "position", name="uq_order_items_order_position"),
    )
    op.create_table(
        "order_legs",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("vehicle_class", sa.String(32), nullable=False),
        sa.Column("status", sa.String(20), server_default="planned", nullable=False),
        _fk("order_id", "orders", "order_legs", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_legs"),
        sa.UniqueConstraint("order_id", "seq", name="uq_order_legs_order_seq"),
    )
    op.create_table(
        "order_events",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", ORDER_STATUS),
        sa.Column("to_status", ORDER_STATUS, nullable=False),
        sa.Column("event", sa.String(40), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(64)),
        sa.Column("data", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        _fk("order_id", "orders", "order_events", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_events"),
    )
    op.create_index("ix_order_events_order_id", "order_events", ["order_id"])
    op.create_table(
        "order_quotes",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("options", pg.JSONB(), nullable=False),
        sa.Column("selected_option", sa.String(32)),
        sa.Column("fee_rule_versions", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("is_sample", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        _fk("order_id", "orders", "order_quotes", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_quotes"),
        sa.UniqueConstraint("order_id", "version", name="uq_order_quotes_order_version"),
        sa.UniqueConstraint("token_hash", name="uq_order_quotes_token_hash"),
    )
    # orders <-> order_quotes refer to each other, so this key is added once both exist.
    op.create_foreign_key(
        "fk_orders_current_quote_id_order_quotes",
        "orders",
        "order_quotes",
        ["current_quote_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "order_access_tokens",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        _fk("order_id", "orders", "order_access_tokens", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_order_access_tokens"),
        sa.UniqueConstraint("token_hash", name="uq_order_access_tokens_token_hash"),
    )
    op.create_index("ix_order_access_tokens_order_id", "order_access_tokens", ["order_id"])


def downgrade() -> None:
    op.drop_table("order_access_tokens")
    op.drop_constraint("fk_orders_current_quote_id_order_quotes", "orders", type_="foreignkey")
    op.drop_table("order_quotes")
    op.drop_table("order_events")
    op.drop_table("order_legs")
    op.drop_table("order_items")
    op.drop_table("orders")  # drops order_code_seq too (OWNED BY)
    ORDER_STATUS.drop(op.get_bind(), checkfirst=True)
