"""Application settings. Every value comes from the environment (CLAUDE.md rule 9).

Infrastructure and security knobs live here. Business numbers (fees, caps, SLAs)
live in the `settings` and `fee_rules` tables instead (rule 13).
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # RUNNS_ENV_FILE="" disables the .env file (the tests do this, so a developer's
    # local backend/.env never leaks into them).
    model_config = SettingsConfigDict(
        env_file=os.environ.get("RUNNS_ENV_FILE", ".env") or None, env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["dev", "test", "staging", "production"] = "dev"
    git_sha: str = "dev"
    log_level: str = "INFO"

    # Database. DATABASE_URL is for SQLAlchemy (asyncpg); JOBS_DATABASE_URL is a libpq URL
    # for procrastinate (psycopg) and pg_dump. On Supabase both use the session-mode pooler.
    database_url: str = "postgresql+asyncpg://runns:runns@localhost:5433/runns"
    jobs_database_url: str = "postgresql://runns:runns@localhost:5433/runns"
    db_pool_size: int = 5
    db_max_overflow: int = 2
    jobs_pool_max: int = 3

    # Jobs
    jobs_mode: Literal["inprocess", "external", "off"] = "inprocess"
    jobs_concurrency: int = 2
    jobs_heartbeat_max_age_seconds: int = 180
    backup_enabled: bool = False
    backup_stale_hours: int = 26
    backup_retention_days: int = 14
    db_size_warn_mb: int = 400
    run_migrations_on_start: bool = False

    # HTTP
    web_origin: str = "http://localhost:3000"
    api_public_url: str = "http://localhost:8000"
    refresh_cookie_path: str = "/v1/admin/auth"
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

    # Object storage (SeaweedFS locally, Cloudflare R2 in production)
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_region: str = "auto"
    s3_access_key_id: SecretStr = SecretStr("runns")
    s3_secret_access_key: SecretStr = SecretStr("runns-dev-secret")
    s3_bucket_media: str = "runns-media"
    s3_bucket_backups: str = "runns-backups"

    secure_cookies: bool | None = Field(default=None)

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

    @property
    def is_production_like(self) -> bool:
        return self.app_env in ("staging", "production")

    @property
    def cookies_secure(self) -> bool:
        if self.secure_cookies is not None:
            return self.secure_cookies
        return self.is_production_like

    def check_production_secrets(self) -> None:
        """Refuse to start staging/production with development secrets."""
        if not self.is_production_like:
            return
        problems: list[str] = []
        if "dev-only" in self.jwt_secret.get_secret_value() or len(self.jwt_secret.get_secret_value()) < 32:
            problems.append("JWT_SECRET must be a random value of at least 32 characters")
        if not self.field_encryption_keys.get_secret_value():
            problems.append("FIELD_ENCRYPTION_KEYS must be set")
        if problems:
            raise RuntimeError("Unsafe configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
