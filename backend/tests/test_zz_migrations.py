"""Migrations down to base and back up. Runs last (file order): it rebuilds the schema."""

from __future__ import annotations

from tests.conftest import alembic, db_exec

PHASE_1 = {"admin_users", "audit_log", "settings", "fee_rules", "markets", "zones", "procrastinate_jobs"}
PHASE_2 = {
    "media",
    "price_index_items",
    "price_observations",
    "customers",
    "leads",
    "otp_challenges",
    "rate_limits",
    "orders",
    "order_items",
    "order_legs",
    "order_events",
    "order_quotes",
    "order_access_tokens",
    "conversations",
    "wa_webhook_events",
    "wa_messages",
    "parse_jobs",
    "ai_usage",
}


def _tables() -> set[str]:
    return {str(r[0]) for r in db_exec("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}


def test_models_match_migrations() -> None:
    """`alembic check` fails if the models and the migrations disagree."""
    alembic("check")


def test_migrations_down_and_up() -> None:
    alembic("downgrade", "base")
    assert not _tables() & (PHASE_1 | PHASE_2)
    assert not db_exec("SELECT 1 FROM pg_type WHERE typname = 'order_status'")
    alembic("upgrade", "head")
    assert _tables() >= (PHASE_1 | PHASE_2)
