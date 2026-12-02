"""Media records (StoredMedia fields only) and the price index.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _now() -> sa.Column[object]:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "media",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("public_id", sa.String(255), nullable=False),
        sa.Column("resource_type", sa.String(16), nullable=False),
        sa.Column("delivery_type", sa.String(16), nullable=False),
        sa.Column("format", sa.String(16), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("version", sa.BigInteger()),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("duration", sa.Float()),
        _now(),
        sa.PrimaryKeyConstraint("id", name="pk_media"),
        sa.UniqueConstraint("public_id", name="uq_media_public_id"),
    )
    op.create_table(
        "price_index_items",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("aliases", pg.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("unit_aliases", pg.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("est_weight_g", sa.Integer(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        _now(),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_price_index_items"),
        sa.UniqueConstraint("slug", name="uq_price_index_items_slug"),
    )
    op.create_table(
        "price_observations",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("item_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("market_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("price_kobo", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("import_batch", sa.String(64)),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["price_index_items.id"],
            name="fk_price_observations_item_id_price_index_items",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["market_id"], ["markets.id"], name="fk_price_observations_market_id_markets", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_price_observations"),
        sa.UniqueConstraint("item_id", "market_id", "source", "import_batch", name="uq_price_observations_batch"),
    )
    op.create_index(
        "ix_price_observations_item_market_time", "price_observations", ["item_id", "market_id", "observed_at"]
    )


def downgrade() -> None:
    op.drop_table("price_observations")
    op.drop_table("price_index_items")
    op.drop_table("media")
