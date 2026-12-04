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


def test_0010_orders_vehicle_fees_and_lets_bicycles_go_10_km_on_a_seeded_database() -> None:
    def amounts(code: str) -> list[int]:
        rows = db_exec("SELECT rule FROM fee_rules WHERE code = %s ORDER BY version DESC LIMIT 1", code)
        return [b["amount_kobo"] for b in rows[0][0]["bands"]]  # type: ignore[index]

    def bicycle_limits() -> tuple[int, int]:
        rows = db_exec(
            "SELECT (SELECT value->'bicycle'->>'max_distance_m' FROM settings WHERE key = 'market.vehicle_rules'),"
            " (SELECT value->>'bicycle' FROM settings WHERE key = 'agents.max_km')"
        )
        return int(str(rows[0][0])), int(str(rows[0][1]))

    alembic("downgrade", "0009")
    for key, value in (
        ("market.vehicle_rules", '{"bicycle": {"max_distance_m": 4000, "max_weight_g": 15000}}'),
        ("agents.max_km", '{"walker": 3, "bicycle": 6, "motorbike": 12}'),
    ):
        db_exec(
            "INSERT INTO settings (key, value) VALUES (%s, %s::jsonb) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            key,
            value,
        )
    db_exec("DELETE FROM fee_rules WHERE code IN ('delivery_fee.walker', 'delivery_fee.bicycle')")
    old = '{"kind": "bands", "unit": "metres", "bands": [{"min": 0, "max": 4000, "amount_kobo": 100000}]}'
    db_exec(
        "INSERT INTO fee_rules (id, code, version, rule, created_by) VALUES "
        "(gen_random_uuid(), 'delivery_fee.walker', 1, %s::jsonb, 'test'), "
        "(gen_random_uuid(), 'delivery_fee.bicycle', 1, %s::jsonb, 'test')",
        old,
        old,
    )
    alembic("upgrade", "head")
    assert amounts("delivery_fee.walker") == [75_000, 100_000, 125_000, 150_000]
    assert amounts("delivery_fee.bicycle") == [115_000, 150_000, 190_000, 225_000]
    assert bicycle_limits() == (10_000, 12)
    alembic("downgrade", "0009")
    assert amounts("delivery_fee.walker") == [100_000]
    assert bicycle_limits() == (4_000, 6)
    alembic("upgrade", "head")


def test_migrations_down_and_up() -> None:
    alembic("downgrade", "base")
    assert not _tables() & (PHASE_1 | PHASE_2)
    assert not db_exec("SELECT 1 FROM pg_type WHERE typname = 'order_status'")
    alembic("upgrade", "head")
    assert _tables() >= (PHASE_1 | PHASE_2)
