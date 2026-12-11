"""/healthz, /readyz and RFC 9457 error shapes."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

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
    # Nothing seeded in this test: every setting shows as missing (a deploy that skipped the seed).
    assert "settings_missing" in r.json()["warnings"]
    assert "features.disputes" in r.json()["settings_missing"]


async def test_settings_only_seed_adds_missing_keys_and_keeps_values(session: AsyncSession) -> None:
    from app.catalog.seed import seed_missing_settings
    from app.core.health import missing_setting_keys

    assert await seed_missing_settings(session) > 0
    db_exec("UPDATE settings SET value = '7' WHERE key = 'agents.max_cards'")
    db_exec("DELETE FROM settings WHERE key = 'features.disputes'")
    assert await missing_setting_keys(session) == ["features.disputes"]
    assert await seed_missing_settings(session) == 1
    assert await missing_setting_keys(session) == []
    assert db_exec("SELECT value FROM settings WHERE key = 'agents.max_cards'") == [(7,)]


def test_deploy_env_keys_match_render_yaml() -> None:
    """Every render.yaml value the code's default gets wrong is checked at start (4B, 0.24)."""
    import re
    from pathlib import Path

    from app.core.config import DEPLOY_ENV_KEYS, Settings

    blueprint = (Path(__file__).resolve().parents[2] / "render.yaml").read_text()
    fields = Settings.model_fields
    wrong = set()
    for key, value in re.findall(r"- key: (\S+)[^\n]*\n\s+value: ([^\n#]*)", blueprint):
        default = fields[key.lower()].default if key.lower() in fields else None
        if str(default).lower() != value.strip().strip('"').lower():
            wrong.add(key)
    assert wrong == set(DEPLOY_ENV_KEYS)


def test_missing_deploy_env_is_reported_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import DEPLOY_ENV_KEYS

    for key in DEPLOY_ENV_KEYS:
        monkeypatch.setenv(key, {"SMS_PROVIDER": "termii", "APP_ENV": "production"}.get(key, "1"))
    monkeypatch.delenv("AGENT_REFRESH_COOKIE_PATH")
    assert _production().missing_deploy_env() == ["AGENT_REFRESH_COOKIE_PATH"]  # type: ignore[attr-defined]
    from app.core.config import Settings

    assert Settings(app_env="dev").missing_deploy_env() == []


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
    assert "backup_stale" in r.json()["warnings"]
    assert r.json()["last_backup_at"]

    _insert_success("nightly_backup")
    assert "backup_stale" not in (await client.get("/readyz")).json()["warnings"]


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


PROD_ORIGINS = "https://runns.kopkad.ng , https://runns.vercel.app/"
PREVIEW_REGEX = r"https://runns-[a-z0-9]+-ofektom\.vercel\.app"


async def _preflight(origin: str, **settings: str) -> httpx.Response:
    from app.core.config import Settings
    from app.main import create_app

    app = create_app(Settings(jobs_mode="off", **settings))  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.options(
            "/v1/admin/auth/login", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
        )


@pytest.mark.parametrize("origin", ["https://runns.kopkad.ng", "https://runns.vercel.app"])
async def test_cors_listed_origin_is_allowed_with_credentials(origin: str) -> None:
    r = await _preflight(origin, cors_allowed_origins=PROD_ORIGINS)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin
    assert r.headers["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize("origin", ["https://evil.example", "https://evil.vercel.app", "http://localhost:3000"])
async def test_cors_unlisted_origin_is_refused(origin: str) -> None:
    r = await _preflight(origin, cors_allowed_origins=PROD_ORIGINS)
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


async def test_cors_preview_regex_matches_only_our_previews() -> None:
    ours = await _preflight("https://runns-abc123-ofektom.vercel.app", cors_allowed_origin_regex=PREVIEW_REGEX)
    assert ours.headers["access-control-allow-origin"] == "https://runns-abc123-ofektom.vercel.app"
    other = await _preflight("https://runns-abc123-someone.vercel.app", cors_allowed_origin_regex=PREVIEW_REGEX)
    assert "access-control-allow-origin" not in other.headers


def test_cors_origins_are_trimmed() -> None:
    from app.core.config import Settings

    assert Settings(cors_allowed_origins=PROD_ORIGINS).cors_origins == [
        "https://runns.kopkad.ng",
        "https://runns.vercel.app",
    ]
    assert Settings().cors_origins == ["http://localhost:3000"]


def test_web_origin_alias_is_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    monkeypatch.setenv("WEB_ORIGIN", "https://runns.kopkad.ng")
    assert Settings().cors_origins == ["http://localhost:3000"]


_POOLER = "u:p@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
# Everything a production start needs; each test overrides one value to prove it is checked.
PRODUCTION_REQUIRED: dict[str, str] = {
    "app_env": "production",
    "jwt_secret": "x" * 40,
    "field_encryption_keys": "a-key",
    "database_url": "postgresql+asyncpg://" + _POOLER,
    "jobs_database_url": "postgresql://" + _POOLER,
    "cloudinary_url": "cloudinary://key:secret@cloud",
    "parser_provider": "chain",
    "speech_provider": "chain",
    "groq_api_key": "gsk-test",
    "sms_provider": "termii",
    "termii_base_url": "https://example.api.termii.com",
    "termii_api_key": "tk-test",
    "termii_sender_id": "Runns",
    "otp_hmac_key": "o" * 40,
    "cors_allowed_origins": "https://runns.kopkad.ng",
    "web_public_url": "https://runns.kopkad.ng",
}


def _production(**overrides: str) -> object:
    from app.core.config import Settings

    return Settings(**{**PRODUCTION_REQUIRED, **overrides})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"cors_allowed_origins": "*"}, "no wildcard"),
        ({"cors_allowed_origins": "https://runns.kopkad.ng,https://*.vercel.app"}, "no wildcard"),
        ({"cors_allowed_origin_regex": ".*"}, "too broad"),
        ({"cors_allowed_origin_regex": r"https://.*\.vercel\.app"}, "too broad"),
        ({"cors_allowed_origin_regex": r"https://runns-.*\.vercel\.app"}, "too broad"),
        ({"cors_allowed_origin_regex": r"https://[a-z0-9-]+\.kopkad\.ng"}, "too broad"),
        (
            {"cors_allowed_origins": PROD_ORIGINS, "cors_allowed_origin_regex": r"https://runns\.kopkad\.ng.*"},
            "too broad",
        ),
        ({"cors_allowed_origin_regex": "(unclosed"}, "not a valid"),
        ({"web_public_url": ""}, "WEB_PUBLIC_URL must be set"),
        ({"web_public_url": "http://localhost:3000"}, "WEB_PUBLIC_URL must not point at localhost"),
        ({"cors_allowed_origins": "https://runns.kopkad.ng,http://127.0.0.1:3000"}, "CORS_ALLOWED_ORIGINS must not"),
        ({"api_public_url": "http://localhost:8000"}, "API_PUBLIC_URL must not point"),
        ({"payment_provider": "fake"}, "fake is for tests"),
        ({"payment_provider": "paystack"}, "PAYSTACK_SECRET_KEY and PAYSTACK_PUBLIC_KEY"),
        (
            {
                "payment_provider": "paystack",
                "paystack_secret_key": "sk",
                "paystack_public_key": "pk",
                "paystack_customer_email_domain": "",
            },
            "PAYSTACK_CUSTOMER_EMAIL_DOMAIN",
        ),
    ],
)
def test_production_refuses_wildcard_cors(overrides: dict[str, str], message: str) -> None:
    settings = _production(**overrides)
    with pytest.raises(RuntimeError, match=message):
        settings.check_production_secrets()  # type: ignore[attr-defined]


def test_production_accepts_exact_origins_and_a_project_preview_regex() -> None:
    _production(cors_allowed_origins=PROD_ORIGINS, cors_allowed_origin_regex=PREVIEW_REGEX).check_production_secrets()  # type: ignore[attr-defined]
    from app.core.config import Settings

    Settings(app_env="dev", cors_allowed_origins="*").check_production_secrets()


def test_public_base_url_falls_back_to_render_then_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    for name in ("API_PUBLIC_URL", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(name, raising=False)
    assert Settings().public_base_url == "http://localhost:8000"
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://runns.onrender.com")
    assert Settings().public_base_url == "https://runns.onrender.com"
    monkeypatch.setenv("API_PUBLIC_URL", "https://api.example.test/")
    assert Settings().public_base_url == "https://api.example.test"
    monkeypatch.setenv("API_PUBLIC_URL", "")
    assert Settings().public_base_url == "https://runns.onrender.com"


def test_app_code_names_no_domain() -> None:
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = [
        f"{path.relative_to(app_dir)}: {needle}"
        for path in app_dir.rglob("*.py")
        for needle in ("onrender.com", "runns.vercel.app", "//runns.kopkad.ng", "//api.runns")
        if needle in path.read_text()
    ]
    assert offenders == []


def test_no_retired_runns_domain_anywhere() -> None:
    """Runns lives at runns.kopkad.ng (Phase 4A). Historical records (CHANGELOG, earlier specs
    and handoffs) keep what was true then; everything else must not name the retired domain."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    retired = "runns" + ".ng"
    skip_dirs = {".git", "node_modules", ".next", ".venv", "__pycache__", "test-results", "playwright-report"}
    history = ("docs/CHANGELOG.md", "docs/handoff/", "docs/specs/phase-1", "docs/specs/phase-2", "docs/specs/phase-3")
    spec = "docs/specs/phase-4a-agents.md"  # names the retired domain to say it's gone
    suffixes = {".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".md", ".yaml", ".yml", ".toml", ".txt", ".html"}
    offenders = []
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or skip_dirs & set(path.parts) or rel.startswith(history) or rel == spec:
            continue
        if path.suffix not in suffixes and path.name != ".env.example":
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        if retired in text.replace("runns.kopkad.ng", ""):
            offenders.append(rel)
    assert offenders == []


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

    settings = Settings(**{**PRODUCTION_REQUIRED, "database_url": url})  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match=message):
        settings.check_production_secrets()


def test_session_pooler_is_accepted() -> None:
    _production().check_production_secrets()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "overrides",
    [
        {"cloudinary_url": ""},
        {"cloudinary_url": "", "cloudinary_cloud_name": "c", "cloudinary_api_key": "k"},
    ],
)
def test_production_requires_cloudinary(overrides: dict[str, str]) -> None:
    with pytest.raises(RuntimeError, match="Cloudinary credentials"):
        _production(**overrides).check_production_secrets()  # type: ignore[attr-defined]
    _production(
        cloudinary_url="", cloudinary_cloud_name="c", cloudinary_api_key="k", cloudinary_api_secret="s"
    ).check_production_secrets()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"parser_provider": "fake"}, "PARSER_PROVIDER must be chain or off"),
        ({"groq_api_key": ""}, "AI_TEXT_CHAIN has no provider with its key set"),
        ({"speech_provider": "fake"}, "SPEECH_PROVIDER must be chain or off"),
        ({"ai_speech_chain": "gemini"}, "AI_SPEECH_CHAIN has no provider"),  # Gemini does no speech
        ({"ai_text_chain": "groq,openrouter"}, "unknown providers: openrouter"),
        ({"sms_provider": "fake"}, "SMS_PROVIDER must be termii"),
        ({"termii_base_url": ""}, "TERMII_API_KEY, TERMII_BASE_URL and TERMII_FROM"),
        ({"termii_sender_id": ""}, "TERMII_API_KEY, TERMII_BASE_URL and TERMII_FROM"),
        ({"otp_hmac_key": "short"}, "OTP_HMAC_KEY must be"),
        ({"otp_hmac_key": ""}, "OTP_HMAC_KEY must be"),
    ],
)
def test_production_refuses_fake_or_unkeyed_ai_providers(overrides: dict[str, str], message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        _production(**overrides).check_production_secrets()  # type: ignore[attr-defined]


def test_production_starts_with_the_ai_features_off() -> None:
    _production(parser_provider="off", speech_provider="off", groq_api_key="").check_production_secrets()  # type: ignore[attr-defined]


def test_whatsapp_is_all_or_nothing() -> None:
    _production().check_production_secrets()  # type: ignore[attr-defined]  # off: fine
    with pytest.raises(RuntimeError, match="half configured"):
        _production(wa_app_secret="s", wa_access_token="t").check_production_secrets()  # type: ignore[attr-defined]
    full = _production(
        wa_app_secret="s",
        wa_verify_token="v",
        wa_access_token="t",
        wa_phone_number_id="1",
        wa_business_account_id="2",
    )
    full.check_production_secrets()  # type: ignore[attr-defined]
    assert full.whatsapp_enabled  # type: ignore[attr-defined]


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
