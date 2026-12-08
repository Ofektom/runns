"""Phase 4A: agents in the app.

- `agents` gains sign-up, status and presence columns; `agent_kyc` holds the sign-up answers
  (NIN, bank account and guarantor phone encrypted); `agent_events` is the agent's history.
- `rider_presence` (latest fix per agent, GiST) and `rider_positions` (breadcrumbs during an
  order), named as in CLAUDE.md rule 20.
- `dispatch_offers`: one open offer per order at a time (partial unique index).
- `push_subscriptions` and `notifications` (the per-order notice and SMS cost log).
- `orders` gains the delivery PIN (salt + hash, never the PIN), its lock, and `arrived_at`.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08
"""

from __future__ import annotations

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def _ts(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=NOW, nullable=False)


APPROVAL_KIND = "ck_order_approvals_ck_order_approvals_kind"


def upgrade() -> None:
    # ---- agents ----
    op.add_column("agents", sa.Column("phone_e164", sa.String(length=20), nullable=True))
    op.add_column("agents", sa.Column("first_name", sa.String(length=60), nullable=True))
    op.add_column("agents", sa.Column("last_name", sa.String(length=60), nullable=True))
    op.add_column("agents", sa.Column("reject_reason", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("suspend_reason", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("online", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("agents", sa.Column("online_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("rating_tenths", sa.Integer(), nullable=True))
    op.add_column("agents", sa.Column("completed_orders", sa.Integer(), server_default="0", nullable=False))
    op.add_column("agents", sa.Column("photo_media_id", sa.UUID(), nullable=True))
    op.add_column("agents", sa.Column("job_alerts", sa.String(length=16), server_default="push_sms", nullable=False))
    op.add_column("agents", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("approved_by", sa.String(length=64), nullable=True))
    op.add_column("agents", sa.Column("left_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("session_version", sa.Integer(), server_default="0", nullable=False))
    op.create_unique_constraint(op.f("uq_agents_phone_e164"), "agents", ["phone_e164"])
    op.create_foreign_key(op.f("fk_agents_photo_media_id_media"), "agents", "media", ["photo_media_id"], ["id"])

    op.create_table(
        "agent_kyc",
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("step", sa.Integer(), server_default="1", nullable=False),
        sa.Column("nin_enc", sa.Text(), nullable=True),
        sa.Column("nin_hmac", sa.String(length=64), nullable=True),
        sa.Column("nin_last4", sa.String(length=4), nullable=True),
        sa.Column("nin_name", sa.String(length=160), nullable=True),
        sa.Column("selfie_media_id", sa.UUID(), nullable=True),
        sa.Column("id_doc_media_id", sa.UUID(), nullable=True),
        sa.Column("provider", sa.String(length=32), server_default="manual", nullable=False),
        sa.Column("provider_result", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("bank_code", sa.String(length=16), nullable=True),
        sa.Column("bank_name", sa.String(length=80), nullable=True),
        sa.Column("account_number_enc", sa.Text(), nullable=True),
        sa.Column("account_last4", sa.String(length=4), nullable=True),
        sa.Column("resolved_name", sa.String(length=160), nullable=True),
        sa.Column("name_match_bp", sa.Integer(), nullable=True),
        sa.Column("bank_fix_requested", sa.Text(), nullable=True),
        sa.Column("guarantor_name", sa.String(length=120), nullable=True),
        sa.Column("guarantor_phone_enc", sa.Text(), nullable=True),
        sa.Column("guarantor_phone_last4", sa.String(length=4), nullable=True),
        sa.Column("guarantor_relationship", sa.String(length=60), nullable=True),
        sa.Column("guarantor_confirmed_by", sa.String(length=64), nullable=True),
        sa.Column("guarantor_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_version", sa.String(length=32), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_agent_kyc_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["selfie_media_id"], ["media.id"], name=op.f("fk_agent_kyc_selfie_media_id_media")),
        sa.ForeignKeyConstraint(["id_doc_media_id"], ["media.id"], name=op.f("fk_agent_kyc_id_doc_media_id_media")),
        sa.PrimaryKeyConstraint("agent_id", name=op.f("pk_agent_kyc")),
        sa.UniqueConstraint("nin_hmac", name=op.f("uq_agent_kyc_nin_hmac")),
    )
    op.create_table(
        "agent_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        _ts("created_at"),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_agent_events_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_events")),
    )
    op.create_index(op.f("ix_agent_events_agent_id"), "agent_events", ["agent_id"])

    # ---- presence and offers ----
    op.create_table(
        "rider_presence",
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column(
            "point",
            geoalchemy2.types.Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("accuracy_m", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_rider_presence_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("agent_id", name=op.f("pk_rider_presence")),
    )
    op.create_index("ix_rider_presence_point", "rider_presence", ["point"], postgresql_using="gist")
    op.create_table(
        "rider_positions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column(
            "point",
            geoalchemy2.types.Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("accuracy_m", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_rider_positions_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_rider_positions_order_id_orders"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rider_positions")),
    )
    op.create_index(op.f("ix_rider_positions_agent_id"), "rider_positions", ["agent_id"])
    op.create_index(op.f("ix_rider_positions_order_id"), "rider_positions", ["order_id"])
    op.create_index(op.f("ix_rider_positions_at"), "rider_positions", ["at"])
    op.create_table(
        "dispatch_offers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="offered", nullable=False),
        _ts("offered_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alert", sa.String(length=8), server_default="none", nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_dispatch_offers_order_id_orders"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_dispatch_offers_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispatch_offers")),
        sa.UniqueConstraint("order_id", "agent_id", name="uq_dispatch_offers_order_agent"),
    )
    op.create_index(op.f("ix_dispatch_offers_agent_id"), "dispatch_offers", ["agent_id"])
    op.create_index(
        "uq_dispatch_offers_one_open",
        "dispatch_offers",
        ["order_id"],
        unique=True,
        postgresql_where=sa.text("status = 'offered'"),
    )

    # ---- notifications ----
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_type", sa.String(length=8), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_push_subscriptions")),
        sa.UniqueConstraint("endpoint", name=op.f("uq_push_subscriptions_endpoint")),
    )
    op.create_index("ix_push_subscriptions_owner", "push_subscriptions", ["owner_type", "owner_id"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("recipient", sa.String(length=8), nullable=False),
        sa.Column("recipient_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="queued", nullable=False),
        sa.Column("cost_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        _ts("created_at"),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_notifications_order_id_orders"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    op.create_index("ix_notifications_order", "notifications", ["order_id", "recipient"])

    # ---- orders: the delivery PIN ----
    op.add_column("orders", sa.Column("pin_salt", sa.String(length=32), nullable=True))
    op.add_column("orders", sa.Column("pin_hash", sa.String(length=64), nullable=True))
    op.add_column("orders", sa.Column("pin_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("orders", sa.Column("pin_locked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=True))

    # An agent can skip an item (recorded like a declined approval).
    op.execute(f"ALTER TABLE order_approvals DROP CONSTRAINT {APPROVAL_KIND}")
    op.execute(
        f"ALTER TABLE order_approvals ADD CONSTRAINT {APPROVAL_KIND} "
        "CHECK (kind IN ('leave_area', 'price_over', 'quantity_change', 'substitute', 'skip'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM order_approvals WHERE kind = 'skip'")
    op.execute(f"ALTER TABLE order_approvals DROP CONSTRAINT {APPROVAL_KIND}")
    op.execute(
        f"ALTER TABLE order_approvals ADD CONSTRAINT {APPROVAL_KIND} "
        "CHECK (kind IN ('leave_area', 'price_over', 'quantity_change', 'substitute'))"
    )
    for column in ("arrived_at", "pin_locked_at", "pin_attempts", "pin_hash", "pin_salt"):
        op.drop_column("orders", column)
    op.drop_index("ix_notifications_order", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_push_subscriptions_owner", table_name="push_subscriptions")
    op.drop_table("push_subscriptions")
    op.drop_index("uq_dispatch_offers_one_open", table_name="dispatch_offers")
    op.drop_index(op.f("ix_dispatch_offers_agent_id"), table_name="dispatch_offers")
    op.drop_table("dispatch_offers")
    op.drop_index(op.f("ix_rider_positions_at"), table_name="rider_positions")
    op.drop_index(op.f("ix_rider_positions_order_id"), table_name="rider_positions")
    op.drop_index(op.f("ix_rider_positions_agent_id"), table_name="rider_positions")
    op.drop_table("rider_positions")
    op.drop_index("ix_rider_presence_point", table_name="rider_presence")
    op.drop_table("rider_presence")
    op.drop_index(op.f("ix_agent_events_agent_id"), table_name="agent_events")
    op.drop_table("agent_events")
    op.drop_table("agent_kyc")
    op.drop_constraint(op.f("fk_agents_photo_media_id_media"), "agents", type_="foreignkey")
    op.drop_constraint(op.f("uq_agents_phone_e164"), "agents", type_="unique")
    for column in (
        "session_version", "left_at", "approved_by", "approved_at", "job_alerts", "photo_media_id", "completed_orders",
        "rating_tenths", "online_changed_at", "online", "suspend_reason", "reject_reason", "last_name",
        "first_name", "phone_e164",
    ):  # fmt: skip
        op.drop_column("agents", column)
