"""AI on free providers, and markets known by their community (founder, 10 and 11 Dec 2026).

- `ai_usage`: one row per attempt. Adds `call_id` and `attempt` (a fallback is attempt 2+ of a
  call), `task`, `outcome` and `latency_ms`. `purpose` becomes text | vision | speech; old rows
  are mapped parse -> text/list_text, vision -> vision/list_photo, speech -> speech/voice.
- `list_parses`: lines handled by rules vs a model, per list (admin AI usage).
- `settings.ai.prices`: the Anthropic and Deepgram prices are replaced by the free providers at 0,
  only where the stored value is still the old seed default.
- `markets`: `community` (filled from today's name without a trailing " market") and
  `proper_name`. `name` stays as the stored display name ("Itam Market" -> "Itam market").

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-11
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PRICES = {
    "anthropic": {"input_usd_per_mtok": "0.10", "output_usd_per_mtok": "0.50"},
    "deepgram": {"usd_per_minute": "0.0048"},
}
NEW_PRICES = {
    "groq": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0", "usd_per_minute": "0"},
    "cloudflare": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0", "usd_per_minute": "0"},
    "gemini": {"input_usd_per_mtok": "0", "output_usd_per_mtok": "0"},
}


def _swap_prices(old: dict[str, object], new: dict[str, object]) -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE settings SET value = CAST(:new AS jsonb) WHERE key = 'ai.prices' AND value = CAST(:old AS jsonb)"
        ),
        {"old": json.dumps(old), "new": json.dumps(new)},
    )


def upgrade() -> None:
    op.add_column("ai_usage", sa.Column("call_id", UUID(as_uuid=True)))
    op.execute("UPDATE ai_usage SET call_id = id")
    op.alter_column("ai_usage", "call_id", nullable=False)
    op.add_column("ai_usage", sa.Column("attempt", sa.SmallInteger(), nullable=False, server_default="1"))
    op.add_column("ai_usage", sa.Column("task", sa.String(16)))
    op.execute(
        "UPDATE ai_usage SET task = CASE purpose WHEN 'vision' THEN 'list_photo' "
        "WHEN 'speech' THEN 'voice' ELSE 'list_text' END"
    )
    op.execute("UPDATE ai_usage SET purpose = 'text' WHERE purpose = 'parse'")
    op.alter_column("ai_usage", "task", nullable=False)
    op.add_column("ai_usage", sa.Column("outcome", sa.String(16), nullable=False, server_default="ok"))
    op.add_column("ai_usage", sa.Column("latency_ms", sa.Integer()))
    op.create_index("ix_ai_usage_created_at", "ai_usage", ["created_at"])

    op.create_table(
        "list_parses",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", UUID(as_uuid=True)),
        sa.Column("conversation_id", UUID(as_uuid=True)),
        sa.Column("parse_key", sa.String(64)),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("lines_total", sa.Integer(), nullable=False),
        sa.Column("lines_rules", sa.Integer(), nullable=False),
        sa.Column("lines_ai", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name="fk_list_parses_order_id_orders", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name="fk_list_parses_conversation_id_conversations",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_list_parses"),
    )
    op.create_index("ix_list_parses_created_at", "list_parses", ["created_at"])

    _swap_prices(OLD_PRICES, NEW_PRICES)

    op.add_column("markets", sa.Column("community", sa.String(120)))
    op.execute(
        "UPDATE markets SET community = CASE WHEN name = 'Unnamed spot' THEN '' "
        "ELSE COALESCE(NULLIF(trim(regexp_replace(name, '\\s+market\\s*$', '', 'i')), ''), name) END"
    )
    op.alter_column("markets", "community", nullable=False)
    op.add_column("markets", sa.Column("proper_name", sa.String(120)))
    # A spot nobody has named yet keeps its placeholder until an admin verifies it.
    op.execute("UPDATE markets SET name = left(community || ' market', 120) WHERE community <> ''")


def downgrade() -> None:
    op.drop_column("markets", "proper_name")
    op.drop_column("markets", "community")
    _swap_prices(NEW_PRICES, OLD_PRICES)
    op.drop_index("ix_list_parses_created_at", table_name="list_parses")
    op.drop_table("list_parses")
    op.drop_index("ix_ai_usage_created_at", table_name="ai_usage")
    op.drop_column("ai_usage", "latency_ms")
    op.drop_column("ai_usage", "outcome")
    op.execute("UPDATE ai_usage SET purpose = 'parse' WHERE purpose = 'text'")
    op.drop_column("ai_usage", "task")
    op.drop_column("ai_usage", "attempt")
    op.drop_column("ai_usage", "call_id")
