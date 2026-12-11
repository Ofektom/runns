"""Phase 4B: riders and hand-offs, disputes, WhatsApp agent mode, and the 4A run fixes.

- `agent_kyc` gains `face_confirmed_by/at`: an admin compared the selfie with the ID (0.4).
- `order_legs` gains the agent, fees, times, hand-off code, meeting point and pick-up issue (§3.2).
  Every order past awaiting_payment gets exactly one `shop_deliver` leg mirroring the order.
- §3.9 disputes: the `disputes` table (codes DP- from `dispute_code_seq`), one open per order;
  `customers.payment_restriction` (card_only after repeated rejected disputes).
- §3.17 runs not tied to a market: `agents.max_km` becomes walker 5 / bicycle 10 / motorbike null;
  `order_purchases.place_kind` widens to 16 for its labels; each zone that prices a vehicle gets a
  flat delivery fee (`delivery_fee.{vehicle}.flat`) for orders with no place named.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-09
"""

# ruff: noqa: S608 - the SQL here is built only from this module's constants
from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.core.ids import uuid7

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTOR = "migration:0014"
# 4B §3.17: today's 2–4 km band for each vehicle, the flat fee when no place is named.
FLAT_KOBO = {"walker": 100_000, "bicycle": 150_000, "motorbike": 200_000}


def upgrade() -> None:
    op.add_column("agent_kyc", sa.Column("face_confirmed_by", sa.String(64)))
    op.add_column("agent_kyc", sa.Column("face_confirmed_at", sa.DateTime(timezone=True)))
    # Agents approved before 4B were checked by eye at approval: record that.
    op.execute(
        "UPDATE agent_kyc k SET face_confirmed_at = a.updated_at, face_confirmed_by = 'migration-0014' "
        "FROM agents a WHERE a.id = k.agent_id AND a.status IN ('active', 'suspended')"
    )
    _legs_up()
    _offers_up()
    # 4B §3.17: where a purchase was made is a label (market | named_place | known_place | elsewhere).
    op.alter_column("order_purchases", "place_kind", type_=sa.String(16), server_default="elsewhere")
    _flat_fees_up()
    _disputes_up()
    _whatsapp_agents_up()
    # 4B §3.17: limits are agent → (named place →) delivery; motorbike covers the whole zone.
    op.execute(
        'UPDATE settings SET value = \'{"walker": 5, "bicycle": 10, "motorbike": null}\'::jsonb '
        "WHERE key = 'agents.max_km'"
    )


def _leg_columns() -> list[sa.Column]:  # type: ignore[type-arg]
    from geoalchemy2 import Geometry
    from sqlalchemy.dialects.postgresql import JSONB, UUID

    return [
        sa.Column("agent_id", UUID(as_uuid=True), sa.ForeignKey("agents.id", name="fk_order_legs_agent_id_agents")),
        sa.Column("shopping_fee_kobo", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("delivery_fee_kobo", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("handed_off_at", sa.DateTime(timezone=True)),
        sa.Column("start_by", sa.DateTime(timezone=True)),  # bought, waiting for Start delivery (decision 10)
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("handoff_salt", sa.String(64)),
        sa.Column("handoff_hash", sa.String(64)),
        sa.Column("handoff_attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("handoff_locked_at", sa.DateTime(timezone=True)),
        sa.Column("meeting_point", Geometry("POINT", srid=4326, spatial_index=False)),
        sa.Column("meeting_label", sa.String(160)),
        sa.Column("pickup_issue", JSONB),
    ]


_PAID = "('draft', 'quoted', 'awaiting_payment', 'expired', 'cancelled')"


def _fee(name: str) -> str:
    return (
        f"COALESCE((SELECT (opt ->> '{name}')::bigint FROM order_quotes q, jsonb_array_elements(q.options) opt "
        f"WHERE q.id = o.current_quote_id AND opt ->> 'vehicle' = o.vehicle_class LIMIT 1), 0)"
    )


def _legs_up() -> None:
    for column in _leg_columns():
        op.add_column("order_legs", column)
    op.create_index("ix_order_legs_agent_id", "order_legs", ["agent_id"])
    # One shop_deliver leg per paid market order, mirroring the order (spec §3.2).
    op.execute(
        f"DELETE FROM order_legs l USING orders o WHERE o.id = l.order_id AND o.run_type = 'market' "
        f"AND o.status::text NOT IN {_PAID}"
    )
    op.execute(
        f"""
        INSERT INTO order_legs (id, order_id, seq, kind, vehicle_class, status, agent_id,
                                shopping_fee_kobo, delivery_fee_kobo, completed_at)
        SELECT o.id, o.id, 1, 'shop_deliver', COALESCE(o.vehicle_class, 'walker'),
               CASE o.status::text
                 WHEN 'funded' THEN 'planned'
                 WHEN 'agent_assigned' THEN 'accepted'
                 WHEN 'refunded' THEN 'cancelled'
                 WHEN 'completed' THEN 'done' WHEN 'disputed' THEN 'done' WHEN 'settled' THEN 'done'
                 ELSE 'in_progress' END,
               o.agent_id, {_fee("shopping_fee_kobo")}, {_fee("delivery_fee_kobo")}, o.completed_at
        FROM orders o
        WHERE o.run_type = 'market' AND o.status::text NOT IN {_PAID}
        """
    )
    # Unpaid market orders: their planned legs fold into one shop_deliver leg.
    op.execute(
        "DELETE FROM order_legs l USING orders o WHERE o.id = l.order_id AND o.run_type = 'market' AND l.seq > 1"
    )
    op.execute(
        "UPDATE order_legs l SET kind = 'shop_deliver', vehicle_class = COALESCE(o.vehicle_class, 'walker') "
        "FROM orders o WHERE o.id = l.order_id AND o.run_type = 'market' AND l.kind = 'shop'"
    )


def _offers_up() -> None:
    from sqlalchemy.dialects.postgresql import UUID

    op.add_column("dispatch_offers", sa.Column("leg_id", UUID(as_uuid=True)))
    op.execute(
        "UPDATE dispatch_offers d SET leg_id = (SELECT l.id FROM order_legs l WHERE l.order_id = d.order_id "
        "ORDER BY l.seq LIMIT 1)"
    )
    op.execute("DELETE FROM dispatch_offers WHERE leg_id IS NULL")
    op.alter_column("dispatch_offers", "leg_id", nullable=False)
    op.create_foreign_key(
        "fk_dispatch_offers_leg_id_order_legs", "dispatch_offers", "order_legs", ["leg_id"], ["id"], ondelete="CASCADE"
    )
    op.create_index("ix_dispatch_offers_leg_id", "dispatch_offers", ["leg_id"])
    op.drop_constraint("uq_dispatch_offers_order_agent", "dispatch_offers", type_="unique")
    op.create_unique_constraint("uq_dispatch_offers_leg_agent", "dispatch_offers", ["leg_id", "agent_id"])
    op.drop_index("uq_dispatch_offers_one_open", table_name="dispatch_offers")
    op.create_index(
        "uq_dispatch_offers_one_open", "dispatch_offers", ["leg_id"], unique=True,
        postgresql_where=sa.text("status = 'offered'"),
    )  # fmt: skip


def _offers_down() -> None:
    op.drop_index("uq_dispatch_offers_one_open", table_name="dispatch_offers")
    op.execute("DELETE FROM dispatch_offers d USING order_legs l WHERE l.id = d.leg_id AND l.kind = 'deliver'")
    op.create_index(
        "uq_dispatch_offers_one_open", "dispatch_offers", ["order_id"], unique=True,
        postgresql_where=sa.text("status = 'offered'"),
    )  # fmt: skip
    op.drop_constraint("uq_dispatch_offers_leg_agent", "dispatch_offers", type_="unique")
    op.create_unique_constraint("uq_dispatch_offers_order_agent", "dispatch_offers", ["order_id", "agent_id"])
    op.drop_index("ix_dispatch_offers_leg_id", table_name="dispatch_offers")
    op.drop_constraint("fk_dispatch_offers_leg_id_order_legs", "dispatch_offers", type_="foreignkey")
    op.drop_column("dispatch_offers", "leg_id")


def _legs_down() -> None:
    op.drop_index("ix_order_legs_agent_id", table_name="order_legs")
    for column in reversed(_leg_columns()):
        op.drop_column("order_legs", column.name)
    # Walker orders go back to two planned legs.
    op.execute(
        "UPDATE order_legs SET kind = 'shop', vehicle_class = 'foot' "
        "WHERE kind = 'shop_deliver' AND vehicle_class = 'walker'"
    )
    op.execute(
        "INSERT INTO order_legs (id, order_id, seq, kind, vehicle_class, status) "
        "SELECT gen_random_uuid(), order_id, 2, 'deliver', 'open', 'planned' FROM order_legs "
        "WHERE kind = 'shop' AND vehicle_class = 'foot' AND seq = 1"
    )


def _disputes_up() -> None:
    op.execute("CREATE SEQUENCE dispute_code_seq START WITH 1001")
    op.create_table(
        "disputes",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "code", sa.String(20), nullable=False, unique=True,
            server_default=sa.text("('DP-'::text || nextval('dispute_code_seq'::regclass))"),
        ),
        sa.Column("order_id", sa.UUID(), sa.ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("customer_id", sa.UUID(), sa.ForeignKey("customers.id", ondelete="SET NULL")),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("items", JSONB(), nullable=False),
        sa.Column("photo_media_ids", JSONB(), nullable=False),
        sa.Column("customer_note", sa.Text()),
        sa.Column("replies", JSONB(), nullable=False, server_default="[]"),
        sa.Column("reply_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decide_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence", JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("escalated", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("fault", sa.String(16)),
        sa.Column("fault_cause", sa.String(16)),
        sa.Column("refund_kobo", sa.BigInteger()),
        sa.Column("refund_to", sa.String(8), nullable=False, server_default="source"),
        sa.Column("decided_by", sa.String(64)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("note_to_customer", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )  # fmt: skip
    op.create_index("ix_disputes_customer_id", "disputes", ["customer_id"])
    op.create_index("ix_disputes_status_created_at", "disputes", ["status", "created_at"])
    op.create_index(
        "uq_disputes_one_open", "disputes", ["order_id"], unique=True, postgresql_where=sa.text("status = 'open'")
    )
    op.execute("ALTER SEQUENCE dispute_code_seq OWNED BY disputes.code")
    op.add_column("customers", sa.Column("payment_restriction", sa.String(16)))


def _whatsapp_agents_up() -> None:
    """Part D: WhatsApp agent mode."""
    op.add_column("orders", sa.Column("proof_code", sa.String(3)))
    # ok | review (a WhatsApp photo whose code couldn't be read: not proof until ops accept) | rejected
    op.add_column("order_purchases", sa.Column("proof_status", sa.String(12), nullable=False, server_default="ok"))
    op.add_column(
        "wa_messages",
        sa.Column("agent_id", sa.UUID(), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_wa_messages_agent_id", "wa_messages", ["agent_id"])
    op.create_table(
        "agent_wa_state",
        sa.Column("agent_id", sa.UUID(), sa.ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("window_expires_at", sa.DateTime(timezone=True)),
        sa.Column("order_id", sa.UUID(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("pin_lat", sa.Float()),
        sa.Column("pin_lng", sa.Float()),
        sa.Column("pin_at", sa.DateTime(timezone=True)),
        sa.Column("selfie_media_id", sa.UUID(), sa.ForeignKey("media.id", ondelete="SET NULL")),
        sa.Column("selfie_at", sa.DateTime(timezone=True)),
        sa.Column("selfie_review", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("ack_items", JSONB(), nullable=False, server_default="[]"),
        sa.Column("ack_due_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def _whatsapp_agents_down() -> None:
    op.drop_table("agent_wa_state")
    op.drop_index("ix_wa_messages_agent_id", table_name="wa_messages")
    op.drop_column("wa_messages", "agent_id")
    op.drop_column("order_purchases", "proof_status")
    op.drop_column("orders", "proof_code")


def _disputes_down() -> None:
    op.drop_column("customers", "payment_restriction")
    op.drop_table("disputes")
    op.execute("DROP SEQUENCE IF EXISTS dispute_code_seq")


def _flat_fees_up() -> None:
    """A flat fee in every zone that has the vehicle's banded rule but no flat one yet (the seed
    adds both on a fresh database)."""
    conn = op.get_bind()
    for vehicle, amount in FLAT_KOBO.items():
        code = f"delivery_fee.{vehicle}.flat"
        zones = conn.execute(
            sa.text(
                "SELECT DISTINCT zone_id FROM fee_rules b WHERE b.code = :banded AND NOT EXISTS "
                "(SELECT 1 FROM fee_rules f WHERE f.code = :code AND f.zone_id IS NOT DISTINCT FROM b.zone_id)"
            ),
            {"banded": f"delivery_fee.{vehicle}", "code": code},
        ).scalars()
        for zone_id in zones:
            conn.execute(
                sa.text(
                    "INSERT INTO fee_rules (id, code, version, zone_id, rule, created_by) "
                    "VALUES (:id, :code, 1, :zone_id, CAST(:rule AS jsonb), :actor)"
                ),
                {
                    "id": uuid7(), "code": code, "zone_id": zone_id, "actor": ACTOR,
                    "rule": json.dumps({"kind": "flat", "amount_kobo": amount}),
                },
            )  # fmt: skip


def downgrade() -> None:
    _whatsapp_agents_down()
    _disputes_down()
    op.execute("DELETE FROM fee_rules WHERE code LIKE 'delivery_fee.%.flat'")
    op.execute("UPDATE order_purchases SET place_kind = 'shop' WHERE place_kind NOT IN ('market', 'shop')")
    op.alter_column("order_purchases", "place_kind", type_=sa.String(10), server_default="shop")
    op.execute(
        'UPDATE settings SET value = \'{"walker": 3, "bicycle": 12, "motorbike": 12}\'::jsonb '
        "WHERE key = 'agents.max_km'"
    )
    _offers_down()
    _legs_down()
    op.drop_column("agent_kyc", "face_confirmed_at")
    op.drop_column("agent_kyc", "face_confirmed_by")
