"""Migrations down to base and back up. Runs last (file order): it rebuilds the schema."""

from __future__ import annotations

from tests.conftest import alembic, db_exec


def test_migrations_down_and_up() -> None:
    alembic("downgrade", "base")
    tables = {r[0] for r in db_exec("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert not tables & {"admin_users", "audit_log", "settings", "fee_rules", "markets", "zones", "procrastinate_jobs"}
    alembic("upgrade", "head")
    tables = {r[0] for r in db_exec("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"admin_users", "audit_log", "settings", "fee_rules", "markets", "zones", "procrastinate_jobs"} <= tables
