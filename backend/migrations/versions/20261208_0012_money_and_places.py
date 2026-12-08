"""Phase 3: money (payments, webhooks, ledger, tranches, transfers, refunds, payouts,
reconciliation, alerts, a minimal agents table) and admin places (road lines, hide, lock).

- Every ledger journal must balance: a deferred constraint trigger checks Σ debit = Σ credit
  per journal at commit, so a journal can be written entry by entry inside one transaction.
- Places get `geom` (a LineString for roads), filled from `point` for existing rows, and
  `hidden`, kept equal to `NOT is_active` by a check constraint.
- The collection fee by payment channel (`collection_fee.web_checkout`, `collection_fee.dva`)
  is added to databases that already hold the old `collection_fee` rule (a fresh database
  gets them from the seed).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.ids import uuid7

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTOR = "migration:0012"
# Copies, not imports: a migration must not change when the seed does.
COLLECTION_RULES = {
    "collection_fee.web_checkout": {
        "kind": "percent_flat_cap",
        "rate_bp": 150,
        "flat_kobo": 10_000,
        "flat_waived_below_kobo": 250_000,
        "cap_kobo": 200_000,
        "vat_bp": 0,
    },
    "collection_fee.dva": {"kind": "percent_cap", "rate_bp": 100, "cap_kobo": 30_000, "vat_bp": 0},
}

BALANCE_FUNCTION = """
CREATE OR REPLACE FUNCTION ledger_journal_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    diff bigint;
BEGIN
    SELECT COALESCE(SUM(debit_kobo), 0) - COALESCE(SUM(credit_kobo), 0) INTO diff
    FROM ledger_entries WHERE journal_id = NEW.journal_id;
    IF diff <> 0 THEN
        RAISE EXCEPTION 'ledger journal % is not balanced (debits - credits = %)', NEW.journal_id, diff
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;
"""


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("tier", sa.String(length=4), server_default="T0", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("transport_mode", sa.String(length=16), nullable=False),
        sa.Column("channel", sa.String(length=16), server_default="pwa", nullable=False),
        sa.Column("is_sample", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=8), nullable=False),
        sa.Column("ref", sa.String(length=200), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=8), server_default="open", nullable=False),
        sa.Column("acked_by", sa.String(length=64), nullable=True),
        sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts")),
    )
    op.create_index("ix_alerts_status_created", "alerts", ["status", "created_at"], unique=False)
    op.create_table(
        "ledger_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("owner_type", sa.String(length=16), nullable=True),
        sa.Column("owner_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_accounts")),
        sa.UniqueConstraint("code", name=op.f("uq_ledger_accounts_code")),
    )
    op.create_table(
        "payout_batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending_approval", nullable=False),
        sa.Column("approved_by", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payout_batches")),
        sa.UniqueConstraint("day", name=op.f("uq_payout_batches_day")),
    )
    op.create_table(
        "provider_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("event", sa.String(length=64), nullable=False),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("signature_ok", sa.Boolean(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_events")),
        sa.UniqueConstraint("dedupe_key", name=op.f("uq_provider_events_dedupe_key")),
    )
    op.create_index("ix_provider_events_received_at", "provider_events", ["received_at"], unique=False)
    op.create_table(
        "recon_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("checked", sa.Integer(), server_default="0", nullable=False),
        sa.Column("issues", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recon_runs")),
        sa.UniqueConstraint("day", name=op.f("uq_recon_runs_day")),
    )
    op.create_table(
        "transfer_recipients",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("bank_code", sa.String(length=16), nullable=False),
        sa.Column("account_last4", sa.String(length=4), nullable=False),
        sa.Column("account_number_enc", sa.Text(), nullable=False),
        sa.Column("account_name", sa.String(length=120), nullable=False),
        sa.Column("recipient_code", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transfer_recipients")),
    )
    op.create_index("ix_transfer_recipients_owner", "transfer_recipients", ["owner_type", "owner_id"], unique=False)
    op.create_table(
        "dedicated_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("paystack_customer_code", sa.String(length=64), nullable=False),
        sa.Column("account_number_enc", sa.Text(), nullable=True),
        sa.Column("account_last4", sa.String(length=4), nullable=True),
        sa.Column("bank_name", sa.String(length=80), nullable=True),
        sa.Column("account_name", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["customers.id"], name=op.f("fk_dedicated_accounts_customer_id_customers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dedicated_accounts")),
        sa.UniqueConstraint("customer_id", name=op.f("uq_dedicated_accounts_customer_id")),
    )
    op.create_table(
        "recon_issues",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("ref", sa.String(length=200), nullable=False),
        sa.Column("expected_kobo", sa.BigInteger(), nullable=True),
        sa.Column("actual_kobo", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["recon_runs.id"], name=op.f("fk_recon_issues_run_id_recon_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recon_issues")),
    )
    op.create_index("ix_recon_issues_status", "recon_issues", ["status"], unique=False)
    op.create_table(
        "ledger_journals",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("memo", sa.Text(), nullable=True),
        sa.Column("posted_by", sa.String(length=64), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_ledger_journals_order_id_orders"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_journals")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_ledger_journals_idempotency_key")),
    )
    op.create_index(op.f("ix_ledger_journals_order_id"), "ledger_journals", ["order_id"], unique=False)
    op.create_table(
        "milestones",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=4), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], name=op.f("fk_milestones_agent_id_agents")),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_milestones_order_id_orders"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_milestones")),
    )
    op.create_index("ix_milestones_order_id", "milestones", ["order_id"], unique=False)
    op.create_table(
        "payments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("customer_id", sa.UUID(), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("reference", sa.String(length=100), nullable=False),
        sa.Column("quote_version", sa.Integer(), nullable=True),
        sa.Column("amount_kobo", sa.BigInteger(), nullable=False),
        sa.Column("paid_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("fee_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="initialized", nullable=False),
        sa.Column("access_code", sa.String(length=100), nullable=True),
        sa.Column("payer_account_last4", sa.String(length=4), nullable=True),
        sa.Column("payer_bank", sa.String(length=80), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_payments_customer_id_customers")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_payments_order_id_orders")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payments")),
        sa.UniqueConstraint("reference", name=op.f("uq_payments_reference")),
    )
    op.create_index("ix_payments_order_id", "payments", ["order_id"], unique=False)
    op.create_table(
        "transfers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("purpose", sa.String(length=20), nullable=False),
        sa.Column("ref_id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("recipient_id", sa.UUID(), nullable=False),
        sa.Column("amount_kobo", sa.BigInteger(), nullable=False),
        sa.Column("fee_kobo", sa.BigInteger(), nullable=True),
        sa.Column("stamp_duty_kobo", sa.BigInteger(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("reference", sa.String(length=180), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("transfer_code", sa.String(length=64), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_transfers_order_id_orders")),
        sa.ForeignKeyConstraint(
            ["recipient_id"], ["transfer_recipients.id"], name=op.f("fk_transfers_recipient_id_transfer_recipients")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transfers")),
        sa.UniqueConstraint("reference", name=op.f("uq_transfers_reference")),
    )
    op.create_index("ix_transfers_purpose_ref", "transfers", ["purpose", "ref_id"], unique=False)
    op.create_index("ix_transfers_status", "transfers", ["status"], unique=False)
    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("journal_id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("debit_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("credit_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "debit_kobo >= 0 AND credit_kobo >= 0 AND (debit_kobo = 0) <> (credit_kobo = 0)",
            name=op.f("ck_ledger_entries_one_side"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["ledger_accounts.id"],
            name=op.f("fk_ledger_entries_account_id_ledger_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["journal_id"],
            ["ledger_journals.id"],
            name=op.f("fk_ledger_entries_journal_id_ledger_journals"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_entries")),
    )
    op.create_index("ix_ledger_entries_account_id", "ledger_entries", ["account_id"], unique=False)
    op.create_index("ix_ledger_entries_journal_id", "ledger_entries", ["journal_id"], unique=False)
    op.create_table(
        "payout_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=True),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("gross_kobo", sa.BigInteger(), nullable=False),
        sa.Column("messages_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("reserve_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("fee_kobo", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("net_kobo", sa.BigInteger(), nullable=False),
        sa.Column("instant", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="planned", nullable=False),
        sa.Column("transfer_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["payout_batches.id"],
            name=op.f("fk_payout_lines_batch_id_payout_batches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["transfer_id"], ["transfers.id"], name=op.f("fk_payout_lines_transfer_id_transfers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payout_lines")),
        sa.UniqueConstraint("batch_id", "owner_id", name="uq_payout_lines_batch_owner"),
    )
    op.create_table(
        "refunds",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=True),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("amount_kobo", sa.BigInteger(), nullable=False),
        sa.Column("method", sa.String(length=16), server_default="refund_api", nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("paystack_refund_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("account_bank_code", sa.String(length=16), nullable=True),
        sa.Column("account_number_enc", sa.Text(), nullable=True),
        sa.Column("account_last4", sa.String(length=4), nullable=True),
        sa.Column("account_name", sa.String(length=120), nullable=True),
        sa.Column("approved_by", sa.String(length=64), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_refunds_order_id_orders")),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], name=op.f("fk_refunds_payment_id_payments")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refunds")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_refunds_idempotency_key")),
    )
    op.create_index("ix_refunds_order_id", "refunds", ["order_id"], unique=False)
    op.create_index("ix_refunds_status", "refunds", ["status"], unique=False)
    op.create_index(
        "uq_refunds_one_open_per_payment",
        "refunds",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'processing', 'needs_attention')"),
    )
    op.create_table(
        "tranches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("amount_kobo", sa.BigInteger(), nullable=False),
        sa.Column("milestone", sa.String(length=8), nullable=False),
        sa.Column("approval_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="planned", nullable=False),
        sa.Column("idempotency_key", sa.String(length=120), nullable=False),
        sa.Column("unlocked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], name=op.f("fk_tranches_agent_id_agents")),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["order_approvals.id"],
            name=op.f("fk_tranches_approval_id_order_approvals"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_tranches_order_id_orders"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tranches")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_tranches_idempotency_key")),
        sa.UniqueConstraint("order_id", "seq", name="uq_tranches_order_seq"),
    )
    op.create_index("ix_tranches_status", "tranches", ["status"], unique=False)
    op.add_column("orders", sa.Column("agent_id", sa.UUID(), nullable=True))
    op.add_column("orders", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_orders_agent_id"), "orders", ["agent_id"], unique=False)
    op.create_foreign_key(op.f("fk_orders_agent_id_agents"), "orders", "agents", ["agent_id"], ["id"])
    op.add_column(
        "places",
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(srid=4326, spatial_index=False, from_text="ST_GeomFromEWKT", name="geometry"),
            nullable=True,
        ),
    )
    op.execute("UPDATE places SET geom = point")
    op.alter_column("places", "geom", nullable=False)
    op.add_column("places", sa.Column("osm_id", sa.String(length=32), nullable=True))
    op.add_column("places", sa.Column("hidden", sa.Boolean(), server_default="false", nullable=False))
    op.add_column("places", sa.Column("hidden_reason", sa.Text(), nullable=True))
    op.add_column("places", sa.Column("admin_locked", sa.Boolean(), server_default="false", nullable=False))
    op.add_column(
        "places", sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)
    )
    op.add_column("places", sa.Column("updated_by", sa.String(length=64), nullable=True))
    op.create_index("ix_places_geom", "places", ["geom"], unique=False, postgresql_using="gist")
    op.execute("UPDATE places SET hidden = NOT is_active")
    op.execute("UPDATE places SET osm_id = external_ref WHERE source = 'osm'")
    op.create_check_constraint("active_is_not_hidden", "places", "is_active = NOT hidden")

    op.execute(BALANCE_FUNCTION)
    op.execute(
        "CREATE CONSTRAINT TRIGGER ledger_entries_balanced AFTER INSERT OR UPDATE OR DELETE ON ledger_entries "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_journal_balanced()"
    )

    bind = op.get_bind()
    seeded = bind.execute(sa.text("SELECT 1 FROM fee_rules WHERE code = 'collection_fee' LIMIT 1")).first()
    if seeded:
        for code, rule in COLLECTION_RULES.items():
            exists = bind.execute(sa.text("SELECT 1 FROM fee_rules WHERE code = :c LIMIT 1"), {"c": code}).first()
            if exists:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO fee_rules (id, code, version, zone_id, rule, created_by) "
                    "VALUES (:id, :code, 1, NULL, CAST(:rule AS jsonb), :actor)"
                ),
                {"id": uuid7(), "code": code, "rule": json.dumps(rule), "actor": ACTOR},
            )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM fee_rules WHERE created_by = :actor").bindparams(actor=ACTOR))
    op.execute("DROP TRIGGER IF EXISTS ledger_entries_balanced ON ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS ledger_journal_balanced()")
    op.drop_constraint("active_is_not_hidden", "places", type_="check")
    # Admin-drawn roads go back to their middle point; hidden places stay inactive.
    op.execute("UPDATE places SET is_active = NOT hidden")
    op.drop_index("ix_places_geom", table_name="places", postgresql_using="gist")
    op.drop_column("places", "updated_by")
    op.drop_column("places", "updated_at")
    op.drop_column("places", "admin_locked")
    op.drop_column("places", "hidden_reason")
    op.drop_column("places", "hidden")
    op.drop_column("places", "osm_id")
    op.drop_column("places", "geom")
    op.drop_constraint(op.f("fk_orders_agent_id_agents"), "orders", type_="foreignkey")
    op.drop_index(op.f("ix_orders_agent_id"), table_name="orders")
    op.drop_column("orders", "settled_at")
    op.drop_column("orders", "completed_at")
    op.drop_column("orders", "paid_at")
    op.drop_column("orders", "agent_id")
    op.drop_index("ix_tranches_status", table_name="tranches")
    op.drop_table("tranches")
    op.drop_index(
        "uq_refunds_one_open_per_payment",
        table_name="refunds",
        postgresql_where=sa.text("status IN ('pending', 'processing', 'needs_attention')"),
    )
    op.drop_index("ix_refunds_status", table_name="refunds")
    op.drop_index("ix_refunds_order_id", table_name="refunds")
    op.drop_table("refunds")
    op.drop_table("payout_lines")
    op.drop_index("ix_ledger_entries_journal_id", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_account_id", table_name="ledger_entries")
    op.drop_table("ledger_entries")
    op.drop_index("ix_transfers_status", table_name="transfers")
    op.drop_index("ix_transfers_purpose_ref", table_name="transfers")
    op.drop_table("transfers")
    op.drop_index("ix_payments_order_id", table_name="payments")
    op.drop_table("payments")
    op.drop_index("ix_milestones_order_id", table_name="milestones")
    op.drop_table("milestones")
    op.drop_index(op.f("ix_ledger_journals_order_id"), table_name="ledger_journals")
    op.drop_table("ledger_journals")
    op.drop_index("ix_recon_issues_status", table_name="recon_issues")
    op.drop_table("recon_issues")
    op.drop_table("dedicated_accounts")
    op.drop_index("ix_transfer_recipients_owner", table_name="transfer_recipients")
    op.drop_table("transfer_recipients")
    op.drop_table("recon_runs")
    op.drop_index("ix_provider_events_received_at", table_name="provider_events")
    op.drop_table("provider_events")
    op.drop_table("payout_batches")
    op.drop_table("ledger_accounts")
    op.drop_index("ix_alerts_status_created", table_name="alerts")
    op.drop_table("alerts")
    op.drop_table("agents")
