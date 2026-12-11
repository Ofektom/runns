"""Test setup: a real PostGIS database (`runns_test`), migrated once per session.

Run the compose database first (`make up` or `docker compose up -d db`), or point
TEST_DATABASE_URL at any PostGIS server. Unit tests never touch the network.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

_BASE = os.environ.get("TEST_DATABASE_URL", "postgresql://runns:runns@localhost:5433/runns")
_ADMIN_URL = _BASE.rsplit("/", 1)[0] + "/postgres"
TEST_DB = "runns_test"
TEST_URL = _BASE.rsplit("/", 1)[0] + "/" + TEST_DB

# Real AI keys in a developer's shell must never reach the tests (no network in unit tests).
for _name in ("GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_AI_TOKEN", "GEMINI_API_KEY"):
    os.environ.pop(_name, None)

# Must be set before any app module reads settings.
os.environ.update(
    {
        "RUNNS_ENV_FILE": "",
        "APP_ENV": "test",
        "DATABASE_URL": TEST_URL.replace("postgresql://", "postgresql+asyncpg://"),
        "JOBS_DATABASE_URL": TEST_URL,
        "JOBS_MODE": "off",
        "BACKUP_ENABLED": "false",
        "JWT_SECRET": "test-jwt-secret-0123456789-abcdefghijklmnop",
        "FIELD_ENCRYPTION_KEYS": "",
        "OWNER_EMAIL": "owner@example.com",
        "OWNER_PASSWORD": "correct-horse-battery",
        "OWNER_NAME": "Test Owner",
        "LOGIN_MAX_FAILURES": "3",
        "S3_ENDPOINT_URL": "http://s3.invalid",
    }
)

import httpx  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import dispose_engine, get_sessionmaker  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


def alembic(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND, check=True, env=os.environ.copy(), capture_output=True
    )


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    with psycopg.connect(_ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    alembic("upgrade", "head")
    yield
    with psycopg.connect(_ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


_TABLES = (
    "audit_log, admin_users, fee_rules, markets, zones, settings, procrastinate_jobs, procrastinate_workers, "
    "media, price_index_items, price_observations, customers, leads, otp_challenges, rate_limits, orders, "
    "order_items, order_legs, order_events, order_quotes, order_access_tokens, conversations, "
    "wa_webhook_events, wa_messages, parse_jobs, ai_usage, places, customer_places, order_messages, "
    "order_messages_raw, order_approvals, order_purchases, order_flags, agents, alerts, ledger_accounts, "
    "ledger_journals, ledger_entries, payments, provider_events, dedicated_accounts, transfer_recipients, "
    "transfers, refunds, tranches, milestones, payout_batches, payout_lines, recon_runs, recon_issues, "
    "agent_kyc, agent_events, rider_presence, rider_positions, dispatch_offers, push_subscriptions, notifications"
)


@pytest.fixture(autouse=True)
async def clean_db() -> AsyncIterator[None]:
    yield
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {_TABLES} RESTART IDENTITY CASCADE")
        conn.execute("ALTER SEQUENCE order_code_seq RESTART WITH 1001")
    await dispose_engine()
    get_settings.cache_clear()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as s:
        yield s


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def db_exec(sql: str, *params: object) -> list[tuple[object, ...]]:
    """Run SQL on the test database outside the app (assertions and fixtures)."""
    with psycopg.connect(TEST_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(sql, params or None)  # type: ignore[arg-type]
        return cur.fetchall() if cur.description else []


@pytest.fixture
def courier() -> Iterator[Any]:
    """The test-only courier run type (tests/runtypes/courier), registered for one test."""
    from app.runtypes import registry
    from tests.runtypes.courier import CourierRunType

    registry.register(CourierRunType)
    try:
        yield registry.get("courier")
    finally:
        registry.unregister("courier")
