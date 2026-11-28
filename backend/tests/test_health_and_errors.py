"""/healthz, /readyz and RFC 9457 error shapes."""

from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings
from tests.conftest import db_exec


def _insert_success(task_name: str, age: str = "0 seconds") -> None:
    rows = db_exec(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, status) "
        "VALUES ('system', %s, 'succeeded') RETURNING id",
        task_name,
    )
    db_exec(
        "INSERT INTO procrastinate_events (job_id, type, at) VALUES (%s, 'succeeded', now() - %s::interval)",
        rows[0][0],
        age,
    )


async def test_healthz(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "dev"}
    assert r.headers["x-request-id"]


async def test_healthz_reports_the_render_commit(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef0123456789abcdef01234567")
    get_settings.cache_clear()
    r = await client.get("/healthz")
    assert r.json()["version"] == "0123456789abcdef0123456789abcdef01234567"

    monkeypatch.setenv("GIT_SHA", "explicit")
    get_settings.cache_clear()
    assert (await client.get("/healthz")).json()["version"] == "explicit"


async def test_healthz_never_touches_the_database(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.core.db as db

    def broken() -> object:
        raise AssertionError("/healthz must not use the database")

    monkeypatch.setattr(db, "get_sessionmaker", broken)
    monkeypatch.setattr(db, "get_engine", broken)
    assert (await client.get("/healthz")).status_code == 200


async def test_request_id_is_echoed(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123"


async def test_readyz_ok_with_jobs_off(client: httpx.AsyncClient) -> None:
    r = await client.get("/readyz")
    assert r.status_code == 200
    assert r.json()["db"] == "ok"
    assert r.json()["worker"] == "off"


@pytest.fixture
def jobs_external(monkeypatch: pytest.MonkeyPatch) -> None:
    # External mode checks heartbeats in the database without starting a worker here.
    monkeypatch.setenv("JOBS_MODE", "external")
    get_settings.cache_clear()


@pytest.mark.usefixtures("jobs_external")
async def test_readyz_fails_without_heartbeat(client: httpx.AsyncClient) -> None:
    r = await client.get("/readyz")
    assert r.status_code == 503
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["status"] == 503
    assert body["worker"] == "stale"


@pytest.mark.usefixtures("jobs_external")
async def test_readyz_ok_with_fresh_heartbeat(client: httpx.AsyncClient) -> None:
    _insert_success("heartbeat")
    r = await client.get("/readyz")
    assert r.status_code == 200, r.text
    assert r.json()["worker"] == "ok"
    assert r.json()["last_heartbeat_at"]


@pytest.mark.usefixtures("jobs_external")
async def test_readyz_fails_with_stale_heartbeat(client: httpx.AsyncClient) -> None:
    _insert_success("heartbeat", "10 minutes")
    assert (await client.get("/readyz")).status_code == 503


@pytest.mark.usefixtures("jobs_external")
async def test_stale_backup_only_warns(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKUP_ENABLED", "true")
    get_settings.cache_clear()
    _insert_success("heartbeat")
    _insert_success("nightly_backup", "30 hours")
    r = await client.get("/readyz")
    assert r.status_code == 200
    assert r.json()["warnings"] == ["backup_stale"]
    assert r.json()["last_backup_at"]

    _insert_success("nightly_backup")
    assert (await client.get("/readyz")).json()["warnings"] == []


async def test_readyz_db_down(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.core.health as health

    def broken() -> object:
        raise OSError("connection refused")

    monkeypatch.setattr(health, "get_sessionmaker", broken)
    r = await client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["db"] == "unreachable"


async def test_404_is_problem_json(client: httpx.AsyncClient) -> None:
    r = await client.get("/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["title"] == "Not found"
    assert r.json()["instance"] == "/v1/nope"


async def test_422_is_problem_json_with_errors(client: httpx.AsyncClient) -> None:
    r = await client.post("/v1/admin/auth/login", json={"email": "not-an-email"})
    assert r.status_code == 422
    body = r.json()
    assert body["title"] == "Validation failed"
    assert {tuple(e["loc"]) for e in body["errors"]} >= {("body", "email"), ("body", "password")}


async def test_500_is_problem_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.get("/boom")
    assert r.status_code == 500
    assert r.json()["title"] == "Internal server error"
    assert "kaboom" not in r.text


async def test_cors_allows_web_origin_with_credentials(client: httpx.AsyncClient) -> None:
    r = await client.options(
        "/v1/admin/auth/login",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert r.headers["access-control-allow-credentials"] == "true"


def test_production_refuses_dev_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    unsafe = Settings(
        app_env="production", jwt_secret="dev-only-jwt-secret-change-me-0123456789", field_encryption_keys=""
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET") as exc:
        unsafe.check_production_secrets()
    assert "FIELD_ENCRYPTION_KEYS" in str(exc.value)
    Settings(app_env="dev", jwt_secret="dev-only-jwt-secret-change-me-0123456789").check_production_secrets()


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("postgresql+asyncpg://u:p@db.abcd.supabase.co:5432/postgres", "direct connection"),
        ("postgresql+asyncpg://u:p@aws-0-eu-central-1.pooler.supabase.com:6543/postgres", "transaction pooler"),
    ],
)
def test_production_refuses_wrong_supabase_endpoints(url: str, message: str) -> None:
    from app.core.config import Settings

    settings = Settings(
        app_env="production",
        jwt_secret="x" * 40,
        field_encryption_keys="a-key",
        database_url=url,
        jobs_database_url="postgresql://u:p@aws-0-eu-central-1.pooler.supabase.com:5432/postgres",
    )
    with pytest.raises(RuntimeError, match=message):
        settings.check_production_secrets()


def test_session_pooler_is_accepted() -> None:
    from app.core.config import Settings

    pooler = "u:p@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
    Settings(
        app_env="production",
        jwt_secret="x" * 40,
        field_encryption_keys="a-key",
        database_url="postgresql+asyncpg://" + pooler,
        jobs_database_url="postgresql://" + pooler,
    ).check_production_secrets()


def test_pools_are_capped() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    defaults = Settings()
    assert defaults.db_pool_size + defaults.db_max_overflow <= 5
    assert defaults.jobs_pool_max <= 3
    with pytest.raises(ValidationError, match="at most 5"):
        Settings(db_pool_size=5, db_max_overflow=1)
    with pytest.raises(ValidationError, match="JOBS_POOL_MAX"):
        Settings(jobs_pool_max=4)


def test_client_ip_trusts_exactly_one_hop(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.requests import Request

    from app.core.http import client_ip

    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    get_settings.cache_clear()

    def ip(xff: str) -> str | None:
        return client_ip(
            Request({"type": "http", "headers": [(b"x-forwarded-for", xff.encode())], "client": ("10.0.0.1", 1)})
        )

    assert ip("203.0.113.9") == "203.0.113.9"  # Render appended the real client
    assert ip("1.1.1.1, 203.0.113.9") == "203.0.113.9"  # a spoofed entry before it is ignored
