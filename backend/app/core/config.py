"""Application settings. Every value comes from the environment (CLAUDE.md rule 9).

Infrastructure and security knobs live here. Business numbers (fees, caps, SLAs)
live in the `settings` and `fee_rules` tables instead (rule 13).
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # RUNNS_ENV_FILE="" disables the .env file (the tests do this, so a developer's
    # local backend/.env never leaks into them).
    model_config = SettingsConfigDict(
        env_file=os.environ.get("RUNNS_ENV_FILE", ".env") or None, env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["dev", "test", "staging", "production"] = "dev"
    # Version reported by /healthz: GIT_SHA if set, else Render's RENDER_GIT_COMMIT.
    git_sha: str = Field(default="dev", validation_alias=AliasChoices("GIT_SHA", "RENDER_GIT_COMMIT"))
    log_level: str = "INFO"

    # Database. DATABASE_URL is for SQLAlchemy (asyncpg); JOBS_DATABASE_URL is a libpq URL
    # for procrastinate (psycopg) and pg_dump. On Supabase both use the session-mode pooler.
    database_url: str = "postgresql+asyncpg://runns:runns@localhost:5433/runns"
    jobs_database_url: str = "postgresql://runns:runns@localhost:5433/runns"
    # Capped for Supabase Free's session pooler: API <= 5 connections, procrastinate <= 3
    # (its LISTEN connection included). pg_dump takes 1 more during the nightly backup.
    db_pool_size: int = 4
    db_max_overflow: int = 1
    jobs_pool_max: int = 3

    # Jobs
    jobs_mode: Literal["inprocess", "external", "off"] = "inprocess"
    jobs_concurrency: int = 2
    jobs_heartbeat_max_age_seconds: int = 180
    backup_enabled: bool = False
    backup_stale_hours: int = 26
    backup_retention_days: int = 14
    # A missed backup is queued again by the heartbeat; failed attempts wait this long.
    backup_catchup_retry_minutes: int = 60
    db_size_warn_mb: int = 400
    # Retention (CLAUDE.md rule 21: keep the database under 400 MB).
    raw_webhook_retention_days: int = 30
    anonymous_draft_retention_days: int = 7
    # Seconds the worker waits for running jobs on shutdown (inside the host's SIGTERM window).
    jobs_shutdown_graceful_seconds: float = 15.0

    # HTTP
    # Exact origins allowed to call the API with credentials, comma-separated. The web app
    # reaches the API through its own /api rewrite, so in production this is a safety net.
    cors_allowed_origins: str | None = None
    # Optional regex (full match) for this project's Vercel preview URLs only.
    cors_allowed_origin_regex: str | None = None
    # Public base URL of the API for webhooks and absolute links. Falls back to Render's
    # RENDER_EXTERNAL_URL, then http://localhost:8000 (see public_base_url).
    api_public_url: str | None = None
    render_external_url: str | None = None
    refresh_cookie_path: str = "/v1/admin/auth"
    agent_refresh_cookie_path: str = "/v1/agent/auth"  # /api/v1/agent/auth behind the Vercel rewrite
    trusted_proxy_hops: int = 0

    # Auth
    jwt_secret: SecretStr = SecretStr("dev-only-jwt-secret-change-me-0123456789")
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 604_800
    challenge_token_ttl_seconds: int = 300
    field_encryption_keys: SecretStr = SecretStr("")
    login_max_failures: int = 5
    login_lockout_seconds: int = 900

    # Owner admin, used by `make seed`
    owner_email: str | None = None
    owner_password: SecretStr | None = None
    owner_name: str = "Owner"

    # Object storage (SeaweedFS locally, Cloudflare R2 in production): database backups in a
    # private bucket; the self-hosted Uyo map (fallback tiles) in a separate public bucket.
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_region: str = "auto"
    s3_access_key_id: SecretStr = SecretStr("runns")
    s3_secret_access_key: SecretStr = SecretStr("runns-dev-secret")
    s3_bucket_backups: str = "runns-backups"
    s3_bucket_map: str = "runns-map"

    # Media (Cloudinary). Either CLOUDINARY_URL (cloudinary://key:secret@cloud) or the three parts.
    cloudinary_url: SecretStr | None = None
    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: str | None = None
    cloudinary_api_secret: SecretStr | None = None
    cloudinary_folder: str = "runns/dev"
    media_max_bytes: int = 10 * 1024 * 1024
    # Signed URLs for private media; CLAUDE.md rule 10 allows at most 15 minutes.
    media_signed_url_ttl_seconds: int = 300

    secure_cookies: bool | None = Field(default=None)

    # AI on free providers (founder, 10 Dec 2026): rules first, then a chain of OpenAI-compatible
    # providers, each tried in order after a 429, a timeout, a 5xx or an invalid answer. "off"
    # means rules-only parsing and no voice notes, so Runns runs without any key.
    parser_provider: Literal["chain", "fake", "off"] = "off"
    speech_provider: Literal["chain", "fake", "off"] = "off"
    ai_text_chain: str = "groq,cloudflare,gemini"
    ai_vision_chain: str = "groq,cloudflare,gemini"  # list photos and proof codes
    ai_speech_chain: str = "groq,cloudflare"
    ai_timeout_seconds: float = Field(
        default=20.0, validation_alias=AliasChoices("ai_timeout_seconds", "parser_timeout_seconds")
    )
    speech_timeout_seconds: float = 30.0
    # Models are settings, not code: free models change often (checked 11 Dec 2026).
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_text_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = "qwen/qwen3.8-27b"  # preview: Groq has no production vision model yet
    groq_speech_model: str = "whisper-large-v3-turbo"
    cloudflare_account_id: str | None = None
    cloudflare_ai_token: SecretStr | None = None
    cloudflare_text_model: str = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    cloudflare_vision_model: str = "@cf/meta/llama-4-scout-17b-16e-instruct"
    cloudflare_speech_model: str = "@cf/openai/whisper-large-v3-turbo"
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-3.8-flash"

    # SMS codes and SMS messages (Termii; the fake logs codes only in development).
    sms_provider: Literal["termii", "fake"] = "fake"
    termii_base_url: str | None = None  # each Termii account has its own base URL (dashboard)
    termii_api_key: SecretStr | None = None
    # TERMII_FROM and TERMII_CHANNEL are accepted too (the names used in Kopkad).
    termii_sender_id: str | None = Field(default=None, validation_alias=AliasChoices("termii_sender_id", "termii_from"))
    termii_channel: Literal["dnd", "generic"] = "dnd"  # dnd reaches DND numbers; generic must not carry codes
    sms_timeout_seconds: float = 10.0
    otp_hmac_key: SecretStr | None = None

    # Maps data (Phase 2.1). OpenStreetMap is read only by the operator commands
    # `make import-markets` / `make import-places`, never per order. Google Places is off
    # unless a key is set: it only attaches a place_id to an agent-found market candidate.
    # LocationIQ is an optional search fallback for customers (off by default).
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    # GOOGLE_MAPS_SERVER_KEY: Geocoding for tracking street names (only with
    # maps.tracking_provider = google) and Places Nearby for market candidates. The old name
    # GOOGLE_PLACES_API_KEY is accepted too.
    google_maps_server_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("google_maps_server_key", "google_places_api_key")
    )
    google_places_base_url: str = "https://places.googleapis.com/v1"
    google_geocoding_url: str = "https://maps.googleapis.com/maps/api/geocode/json"
    geocoder_provider: Literal["off", "locationiq"] = "off"
    locationiq_api_key: SecretStr | None = None
    locationiq_base_url: str = "https://us1.locationiq.com/v1"
    maps_timeout_seconds: float = 10.0

    # Customer-facing web app (links in messages: /o/{token}, /q/{token}, /privacy).
    web_public_url: str | None = None

    # Web push (Phase 4A: offer alerts to agents, order updates to customers). Off until both
    # keys are set; without push, alerts fall back to SMS within the per-order caps.
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str = "mailto:ops@kopkad.ng"

    # WhatsApp Cloud API. The channel is off until all of these are set (the webhook
    # answers 503 and nothing is sent); production then requires the full set.
    wa_app_secret: SecretStr | None = None
    wa_verify_token: SecretStr | None = None
    wa_access_token: SecretStr | None = None
    wa_phone_number_id: str | None = None
    wa_business_account_id: str | None = None
    wa_graph_version: str = "v23.0"
    wa_graph_base_url: str = "https://graph.facebook.com"
    wa_timeout_seconds: float = 15.0

    # Payments (Phase 3). "off": nothing is collected and the order page says payment isn't live
    # (NotLiveProvider). "paystack": test or live keys. "fake": in-memory, development only.
    payment_provider: Literal["off", "paystack", "fake"] = "off"
    paystack_secret_key: SecretStr | None = None
    paystack_public_key: str | None = None
    paystack_base_url: str = "https://api.paystack.co"
    paystack_timeout_seconds: float = 20.0
    # Paystack needs an email per payment; customers give only a phone, so Runns sends
    # c-{customer id}@{this domain}. A domain Runns controls (env only, CLAUDE.md rule 21).
    paystack_customer_email_domain: str = "customers.runns.invalid"

    @field_validator(
        "cloudinary_url",
        "cloudinary_cloud_name",
        "cloudinary_api_key",
        "cloudinary_api_secret",
        "groq_api_key",
        "cloudflare_account_id",
        "cloudflare_ai_token",
        "gemini_api_key",
        "google_maps_server_key",
        "locationiq_api_key",
        "termii_base_url",
        "termii_api_key",
        "termii_sender_id",
        "otp_hmac_key",
        "web_public_url",
        "vapid_public_key",
        "vapid_private_key",
        "wa_app_secret",
        "wa_verify_token",
        "wa_access_token",
        "wa_phone_number_id",
        "wa_business_account_id",
        "paystack_secret_key",
        "paystack_public_key",
        "owner_email",
        "owner_password",
        "cors_allowed_origins",
        "cors_allowed_origin_regex",
        "api_public_url",
        "render_external_url",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, v: object) -> object:
        # `KEY=` pasted into a host's env editor arrives as "": treat it as not set.
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("database_url")
    @classmethod
    def _asyncpg_driver(cls, v: str) -> str:
        if v.startswith("postgresql://") or v.startswith("postgres://"):
            return "postgresql+asyncpg://" + v.split("://", 1)[1]
        return v

    @field_validator("jobs_database_url")
    @classmethod
    def _libpq_url(cls, v: str) -> str:
        if "+" in v.split("://", 1)[0]:
            return "postgresql://" + v.split("://", 1)[1]
        return v

    @model_validator(mode="after")
    def _cap_pools(self) -> Self:
        if self.db_pool_size + self.db_max_overflow > MAX_API_CONNECTIONS:
            raise ValueError(f"DB_POOL_SIZE + DB_MAX_OVERFLOW must be at most {MAX_API_CONNECTIONS}")
        if not 1 <= self.jobs_pool_max <= MAX_JOBS_CONNECTIONS:
            raise ValueError(f"JOBS_POOL_MAX must be between 1 and {MAX_JOBS_CONNECTIONS}")
        if not 1 <= self.media_signed_url_ttl_seconds <= MAX_SIGNED_URL_TTL_SECONDS:
            raise ValueError(f"MEDIA_SIGNED_URL_TTL_SECONDS must be between 1 and {MAX_SIGNED_URL_TTL_SECONDS}")
        if self.media_max_bytes < 1:
            raise ValueError("MEDIA_MAX_BYTES must be positive")
        return self

    @property
    def cors_origins(self) -> list[str]:
        """Exact allowed origins: trimmed, trailing slashes stripped, empties dropped."""
        raw = self.cors_allowed_origins if self.cors_allowed_origins is not None else DEFAULT_CORS_ORIGIN
        return [o.strip().rstrip("/") for o in raw.split(",") if o.strip().rstrip("/")]

    @property
    def public_base_url(self) -> str:
        """The only source for webhook URLs and absolute links to the API."""
        url = self.api_public_url or self.render_external_url or DEFAULT_PUBLIC_BASE_URL
        return url.rstrip("/")

    @property
    def web_base_url(self) -> str:
        """Where customers open links: WEB_PUBLIC_URL (required in production; the local web
        app in development)."""
        return (self.web_public_url or DEFAULT_CORS_ORIGIN).rstrip("/")

    def missing_deploy_env(self) -> list[str]:
        """Keys `render.yaml` sets to a value the code's default would get wrong, missing from
        this process's environment (Phase 4B, 0.24: Render doesn't re-apply the blueprint)."""
        if not self.is_production_like:
            return []
        return [key for key in DEPLOY_ENV_KEYS if not os.environ.get(key, "").strip()]

    @property
    def _wa_values(self) -> tuple[object, ...]:
        return (
            self.wa_app_secret,
            self.wa_verify_token,
            self.wa_access_token,
            self.wa_phone_number_id,
            self.wa_business_account_id,
        )

    @property
    def whatsapp_enabled(self) -> bool:
        return all(v is not None for v in self._wa_values)

    @property
    def paystack_test_mode(self) -> bool:
        """Paystack with a test secret key: webhooks fire but no balance is ever credited."""
        key = self.paystack_secret_key.get_secret_value() if self.paystack_secret_key else ""
        return self.payment_provider == "paystack" and key.startswith("sk_test_")

    @property
    def payments_live(self) -> bool:
        return self.payment_provider != "off"

    @property
    def cloudinary_configured(self) -> bool:
        if self.cloudinary_url is not None:
            return True
        return None not in (self.cloudinary_cloud_name, self.cloudinary_api_key, self.cloudinary_api_secret)

    @property
    def is_production_like(self) -> bool:
        return self.app_env in ("staging", "production")

    @property
    def cookies_secure(self) -> bool:
        if self.secure_cookies is not None:
            return self.secure_cookies
        return self.is_production_like

    @property
    def push_enabled(self) -> bool:
        return self.vapid_public_key is not None and self.vapid_private_key is not None

    def check_production_secrets(self) -> None:
        """Refuse to start staging/production with development secrets or a wrong Supabase endpoint."""
        if not self.is_production_like:
            return
        problems: list[str] = []
        if "dev-only" in self.jwt_secret.get_secret_value() or len(self.jwt_secret.get_secret_value()) < 32:
            problems.append("JWT_SECRET must be a random value of at least 32 characters")
        if not self.field_encryption_keys.get_secret_value():
            problems.append("FIELD_ENCRYPTION_KEYS must be set")
        for name, url in (("DATABASE_URL", self.database_url), ("JOBS_DATABASE_URL", self.jobs_database_url)):
            problem = supabase_url_problem(url)
            if problem:
                problems.append(f"{name}: {problem}")
        problems.extend(cors_problems(self.cors_origins, self.cors_allowed_origin_regex))
        if not self.web_public_url:
            problems.append("WEB_PUBLIC_URL must be set (links in customer and agent messages)")
        local = [
            name
            for name, url in (
                ("WEB_PUBLIC_URL", self.web_public_url or ""),
                ("API_PUBLIC_URL", self.api_public_url or ""),
                *(("CORS_ALLOWED_ORIGINS", o) for o in self.cors_origins),
            )
            if _is_local(url)
        ]
        if local:
            problems.append(f"{', '.join(sorted(set(local)))} must not point at localhost")
        if not self.cloudinary_configured:
            problems.append(
                "Cloudinary credentials must be set (CLOUDINARY_URL, or CLOUDINARY_CLOUD_NAME, "
                "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET)"
            )
        problems.extend(ai_problems(self))
        if self.geocoder_provider == "locationiq" and self.locationiq_api_key is None:
            problems.append("LOCATIONIQ_API_KEY must be set for GEOCODER_PROVIDER=locationiq")
        if self.sms_provider == "fake":
            problems.append("SMS_PROVIDER must be termii (the fake is for tests and development)")
        elif None in (self.termii_api_key, self.termii_base_url, self.termii_sender_id):
            problems.append("TERMII_API_KEY, TERMII_BASE_URL and TERMII_FROM must be set for SMS_PROVIDER=termii")
        if self.otp_hmac_key is None or len(self.otp_hmac_key.get_secret_value()) < 32:
            problems.append("OTP_HMAC_KEY must be a random value of at least 32 characters")
        if any(v is not None for v in self._wa_values) and not self.whatsapp_enabled:
            problems.append(
                "WhatsApp is half configured: set all of WA_APP_SECRET, WA_VERIFY_TOKEN, WA_ACCESS_TOKEN, "
                "WA_PHONE_NUMBER_ID and WA_BUSINESS_ACCOUNT_ID, or none"
            )
        if self.payment_provider == "fake":
            problems.append("PAYMENT_PROVIDER must be paystack or off (the fake is for tests and development)")
        elif self.payment_provider == "paystack":
            if self.paystack_secret_key is None or self.paystack_public_key is None:
                problems.append("PAYSTACK_SECRET_KEY and PAYSTACK_PUBLIC_KEY must be set for PAYMENT_PROVIDER=paystack")
            domain = self.paystack_customer_email_domain.strip()
            if not domain or domain.endswith(".invalid"):
                problems.append("PAYSTACK_CUSTOMER_EMAIL_DOMAIN must be a domain Runns controls")
        if (self.vapid_public_key is None) != (self.vapid_private_key is None):
            problems.append("Web push is half configured: set both VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY, or none")
        if problems:
            raise RuntimeError("Unsafe configuration: " + "; ".join(problems))


MAX_API_CONNECTIONS = 5
MAX_JOBS_CONNECTIONS = 3
MAX_SIGNED_URL_TTL_SECONDS = 15 * 60
DEFAULT_CORS_ORIGIN = "http://localhost:3000"
DEFAULT_PUBLIC_BASE_URL = "http://localhost:8000"

# render.yaml values the code's defaults would get wrong; checked at start in production
# (`missing_deploy_env`). A test keeps this in step with render.yaml.
DEPLOY_ENV_KEYS = (
    "APP_ENV",
    "AGENT_REFRESH_COOKIE_PATH",
    "BACKUP_ENABLED",
    "BACKUP_RETENTION_DAYS",
    "CLOUDINARY_CLOUD_NAME",
    "CLOUDINARY_FOLDER",
    "CORS_ALLOWED_ORIGINS",
    "REFRESH_COOKIE_PATH",
    "RUN_MIGRATIONS_ON_START",
    "SMS_PROVIDER",
    "TRUSTED_PROXY_HOPS",
    "WEB_PUBLIC_URL",
)


def _is_local(url: str) -> bool:
    host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].strip("[]").lower()
    local_hosts = ("localhost", "127.0.0.1", "::1", "0.0.0.0")  # noqa: S104 (a check, not a bind)
    return host in local_hosts or host.endswith(".localhost")


# Origins that are not ours. A preview regex matching any of them (or any listed origin
# with a foreign suffix) is too broad: it would let other sites make credentialed calls.
FOREIGN_PROBE_ORIGINS = (
    "https://evil.vercel.app",
    "https://runns-evil.vercel.app",
    "https://evil.kopkad.ng",
    "https://evil.example",
)


def cors_problems(origins: list[str], origin_regex: str | None) -> list[str]:
    """Credentials are allowed, so staging/production refuse wildcards and broad patterns."""
    problems: list[str] = []
    if any("*" in o for o in origins):
        problems.append("CORS_ALLOWED_ORIGINS must list exact origins, no wildcard")
    if origin_regex is not None:
        try:
            pattern = re.compile(origin_regex)
        except re.error:
            return [*problems, "CORS_ALLOWED_ORIGIN_REGEX is not a valid regular expression"]
        probes = [*FOREIGN_PROBE_ORIGINS, *(f"{o}.evil.example" for o in origins)]
        if any(pattern.fullmatch(probe) for probe in probes):
            problems.append("CORS_ALLOWED_ORIGIN_REGEX is too broad: it must match only this project's Vercel previews")
    return problems


def supabase_url_problem(url: str) -> str | None:
    """Supabase must be reached through the session pooler (port 5432): the direct host is
    IPv6-only, and the transaction pooler (6543) breaks LISTEN/NOTIFY and prepared statements."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return "use Supabase's session pooler, not the direct connection (IPv6-only)"
    if host.endswith(".pooler.supabase.com") and parts.port == 6543:
        return "use the session pooler on port 5432, not the transaction pooler (6543)"
    return None


@lru_cache
def get_settings() -> Settings:
    return Settings()


AI_PROVIDERS = ("groq", "cloudflare", "gemini")


def ai_chain(value: str) -> list[str]:
    return [name.strip().lower() for name in value.split(",") if name.strip()]


def ai_problems(settings: Settings) -> list[str]:
    """Production start check for the AI chains (a chain needs one provider with its key)."""
    from app.parsing.providers import configured

    problems: list[str] = []
    for env, provider in (("PARSER_PROVIDER", settings.parser_provider), ("SPEECH_PROVIDER", settings.speech_provider)):
        if provider == "fake":
            problems.append(f"{env} must be chain or off (the fake is for tests and development)")
    chains = [
        ("AI_TEXT_CHAIN", settings.ai_text_chain, "text"),
        ("AI_VISION_CHAIN", settings.ai_vision_chain, "vision"),
    ]
    if settings.speech_provider == "chain":
        chains.append(("AI_SPEECH_CHAIN", settings.ai_speech_chain, "speech"))
    if settings.parser_provider != "chain":
        chains = [c for c in chains if c[2] == "speech"]
    for env, value, kind in chains:
        names = ai_chain(value)
        unknown = [n for n in names if n not in AI_PROVIDERS]
        if unknown:
            problems.append(f"{env} names unknown providers: {', '.join(unknown)}")
        elif not configured(settings, names, kind):  # type: ignore[arg-type]
            problems.append(f"{env} has no provider with its key set (GROQ_API_KEY, CLOUDFLARE_*, GEMINI_API_KEY)")
    return problems
