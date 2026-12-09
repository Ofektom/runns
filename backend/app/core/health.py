"""Liveness (/healthz) and readiness (/readyz)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import PROBLEM_JSON

log = structlog.get_logger(__name__)
router = APIRouter(tags=["health"])

_LAST_SUCCESS_SQL = text(
    """
    SELECT max(e.at)
      FROM procrastinate_jobs j
      JOIN procrastinate_events e ON e.job_id = j.id
     WHERE j.task_name = :task_name AND e.type = 'succeeded'
    """
)


async def missing_setting_keys(session: AsyncSession) -> list[str]:
    """Seeded settings absent from the table (they fall back to their defaults, but a deploy
    that skipped the seed shows here; Phase 4B, 0.5)."""
    from app.catalog.config_store import SEED_DEFAULTS

    stored = set((await session.execute(text("SELECT key FROM settings"))).scalars())
    return sorted(set(SEED_DEFAULTS) - stored)


class Health(BaseModel):
    status: str
    version: str


@router.get("/healthz", response_model=Health)
async def healthz() -> Health:
    """The process is up. No database call, so it stays cheap: Render's health check and the
    cron-job.org keep-awake ping (every 5 minutes) both hit it. Version = deployed commit."""
    return Health(status="ok", version=get_settings().git_sha)


@router.get("/readyz", responses={503: {"description": "Not ready (problem+json)"}})
async def readyz(request: Request) -> JSONResponse:
    """Database reachable and the job worker executing jobs. A stale backup only warns."""
    from app.jobs.tasks import HEARTBEAT, NIGHTLY_BACKUP

    settings = get_settings()
    now = datetime.now(UTC)
    body: dict[str, Any] = {"status": "ok", "version": settings.git_sha, "warnings": []}
    failures: list[str] = []
    env_missing = settings.missing_deploy_env()
    if env_missing:
        body["warnings"].append("env_missing")
        body["env_missing"] = env_missing

    try:
        async with get_sessionmaker()() as session:
            await session.execute(text("SELECT 1"))
            body["db"] = "ok"
            missing_settings = await missing_setting_keys(session)
            if missing_settings:
                body["warnings"].append("settings_missing")
                body["settings_missing"] = missing_settings
            if settings.jobs_mode != "off":
                last_beat = (await session.execute(_LAST_SUCCESS_SQL, {"task_name": HEARTBEAT})).scalar_one()
                last_backup = (await session.execute(_LAST_SUCCESS_SQL, {"task_name": NIGHTLY_BACKUP})).scalar_one()
                body["last_heartbeat_at"] = last_beat.isoformat() if last_beat else None
                body["last_backup_at"] = last_backup.isoformat() if last_backup else None
                max_age = timedelta(seconds=settings.jobs_heartbeat_max_age_seconds)
                worker = getattr(request.app.state, "worker", None)
                worker_dead = worker is not None and not worker.running
                if worker_dead or last_beat is None or now - last_beat > max_age:
                    failures.append("worker")
                    body["worker"] = "stale"
                else:
                    body["worker"] = "ok"
                if settings.backup_enabled and (
                    last_backup is None or now - last_backup > timedelta(hours=settings.backup_stale_hours)
                ):
                    body["warnings"].append("backup_stale")
            else:
                body["worker"] = "off"
    except Exception as exc:  # any DB error means not ready
        log.warning("readyz_db_failed", error=type(exc).__name__)
        failures.append("db")
        body["db"] = "unreachable"

    if failures:
        problem = {
            **body,
            "type": "about:blank",
            "title": "Service unavailable",
            "status": 503,
            "detail": "Not ready: " + ", ".join(failures),
            "instance": request.url.path,
        }
        return JSONResponse(problem, status_code=503, media_type=PROBLEM_JSON)
    return JSONResponse(body)
