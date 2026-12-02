"""Conversations, WhatsApp webhook events and message log, parse jobs and AI usage.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _fk(col: str, table: str, src: str, ondelete: str | None = None) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], [f"{table}.id"], name=f"fk_{src}_{col}_{table}", ondelete=ondelete)


def _ts() -> list[sa.Column[object]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("state", sa.String(32), server_default="idle", nullable=False),
        sa.Column("context", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True)),
        sa.Column("service_window_expires_at", sa.DateTime(timezone=True)),
        sa.Column("free_entry_expires_at", sa.DateTime(timezone=True)),
        sa.Column("referral", pg.JSONB()),
        sa.Column("handover_requested_at", sa.DateTime(timezone=True)),
        sa.Column("handover_resolved_at", sa.DateTime(timezone=True)),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True)),
        sa.Column("last_redirect_at", sa.DateTime(timezone=True)),
        *_ts(),
        _fk("customer_id", "customers", "conversations", "CASCADE"),
        _fk("order_id", "orders", "conversations", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
        sa.UniqueConstraint("customer_id", "channel", name="uq_conversations_customer_channel"),
    )
    op.create_index("ix_conversations_order_id", "conversations", ["order_id"])
    op.create_index("ix_conversations_handover_requested_at", "conversations", ["handover_requested_at"])

    op.create_table(
        "wa_webhook_events",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("raw", pg.JSONB(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_wa_webhook_events"),
    )
    op.create_index("ix_wa_webhook_events_received_at", "wa_webhook_events", ["received_at"])

    op.create_table(
        "wa_messages",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("wamid", sa.String(255)),
        sa.Column("idempotency_key", sa.String(200)),
        sa.Column("conversation_id", pg.UUID(as_uuid=True)),
        sa.Column("customer_id", pg.UUID(as_uuid=True)),
        sa.Column("order_id", pg.UUID(as_uuid=True)),
        sa.Column("type", sa.String(24), nullable=False),
        sa.Column("body", pg.JSONB(), server_default="{}", nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("billable", sa.Boolean()),
        sa.Column("pricing_category", sa.String(32)),
        sa.Column("pricing_model", sa.String(32)),
        sa.Column("billed_to", sa.String(16)),
        sa.Column("counts_toward_budget", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("error", sa.Text()),
        *_ts(),
        _fk("conversation_id", "conversations", "wa_messages", "SET NULL"),
        _fk("customer_id", "customers", "wa_messages", "SET NULL"),
        _fk("order_id", "orders", "wa_messages", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_wa_messages"),
        sa.UniqueConstraint("wamid", name="uq_wa_messages_wamid"),
        sa.UniqueConstraint("idempotency_key", name="uq_wa_messages_idempotency_key"),
    )
    op.create_index("ix_wa_messages_conversation_id", "wa_messages", ["conversation_id"])
    op.create_index("ix_wa_messages_customer_id", "wa_messages", ["customer_id"])
    op.create_index("ix_wa_messages_order_id", "wa_messages", ["order_id"])

    op.create_table(
        "parse_jobs",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), server_default="pending", nullable=False),
        sa.Column("market_slug", sa.String(64)),
        sa.Column("input_text", sa.Text()),
        sa.Column("media_id", pg.UUID(as_uuid=True)),
        sa.Column("result", pg.JSONB()),
        sa.Column("error", sa.String(40)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        _fk("media_id", "media", "parse_jobs", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_parse_jobs"),
        sa.UniqueConstraint("token_hash", name="uq_parse_jobs_token_hash"),
    )
    op.create_index("ix_parse_jobs_created_at", "parse_jobs", ["created_at"])

    op.create_table(
        "ai_usage",
        sa.Column("id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", pg.UUID(as_uuid=True)),
        sa.Column("conversation_id", pg.UUID(as_uuid=True)),
        sa.Column("parse_key", sa.String(64)),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("input_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("output_tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("audio_seconds", sa.Float(), server_default="0", nullable=False),
        sa.Column("cost_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        _fk("order_id", "orders", "ai_usage", "SET NULL"),
        _fk("conversation_id", "conversations", "ai_usage", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_ai_usage"),
    )
    op.create_index("ix_ai_usage_order_id", "ai_usage", ["order_id"])
    op.create_index("ix_ai_usage_parse_key", "ai_usage", ["parse_key"])


def downgrade() -> None:
    op.drop_table("ai_usage")
    op.drop_table("parse_jobs")
    op.drop_table("wa_messages")
    op.drop_table("wa_webhook_events")
    op.drop_table("conversations")
