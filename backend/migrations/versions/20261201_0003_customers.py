"""Customers, waitlist leads, one-time codes and rate-limit counters.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql as pg

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_e164", sa.String(20), nullable=False),
        sa.Column("name", sa.String(120)),
        sa.Column("wa_name", sa.String(120)),
        sa.Column("first_channel", sa.String(16), nullable=False),
        sa.Column("acquisition_source", sa.String(64)),
        sa.Column("ref_code", sa.String(40)),
        sa.Column("ctwa_clid", sa.String(255)),
        sa.Column("consent_version", sa.String(40)),
        sa.Column("consent_at", sa.DateTime(timezone=True)),
        sa.Column("last_address", pg.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_customers"),
        sa.UniqueConstraint("phone_e164", name="uq_customers_phone_e164"),
    )
    op.create_table(
        "leads",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_e164", sa.String(20)),
        sa.Column("point", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        sa.Column("landmark", sa.Text()),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_leads"),
    )
    op.create_index("ix_leads_point", "leads", ["point"], postgresql_using="gist")
    op.create_table(
        "otp_challenges",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_e164", sa.String(20), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("code_hmac", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("ip", pg.INET()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_otp_challenges"),
    )
    op.create_index("ix_otp_challenges_phone_purpose", "otp_challenges", ["phone_e164", "purpose", "created_at"])
    op.create_table(
        "rate_limits",
        sa.Column("bucket", sa.String(160), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("bucket", "window_start", name="pk_rate_limits"),
    )


def downgrade() -> None:
    op.drop_table("rate_limits")
    op.drop_table("otp_challenges")
    op.drop_table("leads")
    op.drop_table("customers")
