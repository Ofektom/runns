"""Daily maintenance: database size check and pruning to stay under Supabase's 500 MB.

Later phases add their own pruning here (raw webhook payloads and rider breadcrumbs
after 30 days), as CLAUDE.md rule 21 requires.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.ops import procstats

log = structlog.get_logger(__name__)

# Heartbeats run every minute, so the `system` queue is pruned sooner than other jobs.
# Two days still keeps the last nightly_backup success that /readyz reports.
SYSTEM_QUEUE_HOURS = 48
OTHER_JOBS_HOURS = 24 * 7


@dataclass(frozen=True)
class MaintenanceResult:
    db_size_bytes: int
    over_threshold: bool


async def database_size_bytes() -> int:
    async with get_sessionmaker()() as session:
        return int((await session.execute(text("SELECT pg_database_size(current_database())"))).scalar_one())


async def prune_jobs() -> None:
    from app.jobs.app import job_app

    manager = job_app.job_manager
    await manager.delete_old_jobs(
        nb_hours=SYSTEM_QUEUE_HOURS, queue="system", include_failed=True, include_cancelled=True, include_aborted=True
    )
    await manager.delete_old_jobs(
        nb_hours=OTHER_JOBS_HOURS, include_failed=True, include_cancelled=True, include_aborted=True
    )


async def run(settings: Settings | None = None) -> MaintenanceResult:
    s = settings or get_settings()
    await prune_jobs()
    size = await database_size_bytes()
    over = size > s.db_size_warn_mb * 1024 * 1024
    if over:
        log.warning("db_size_over_threshold", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    else:
        log.info("db_size", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    log.info("process_stats", **procstats.snapshot())  # idle figures at 04:00 UTC
    return MaintenanceResult(db_size_bytes=size, over_threshold=over)
