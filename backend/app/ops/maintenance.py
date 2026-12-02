"""Daily maintenance: database size check and pruning to stay under Supabase's 500 MB.

Pruned here (CLAUDE.md rule 21): raw webhook payloads after 30 days, rate-limit counters,
one-time codes and parse jobs after a day or two, and anonymous web drafts (never checked
out, so no customer) after a week. Later phases add rider breadcrumbs.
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
    pruned: dict[str, int]


# (name, SQL deleting old rows; :days is the retention in days)
PRUNE_STATEMENTS: tuple[tuple[str, str], ...] = (
    ("wa_webhook_events", "DELETE FROM wa_webhook_events WHERE received_at < now() - make_interval(days => :raw_days)"),
    ("rate_limits", "DELETE FROM rate_limits WHERE window_start < now() - interval '2 days'"),
    ("otp_challenges", "DELETE FROM otp_challenges WHERE created_at < now() - interval '1 day'"),
    ("parse_jobs", "DELETE FROM parse_jobs WHERE created_at < now() - interval '1 day'"),
    (
        "anonymous_drafts",
        "DELETE FROM orders WHERE customer_id IS NULL "
        "AND status IN ('draft', 'quoted', 'expired', 'cancelled') "
        "AND updated_at < now() - make_interval(days => :draft_days)",
    ),
)


async def prune_rows(settings: Settings) -> dict[str, int]:
    """Delete by age only, so running twice is harmless."""
    params = {"raw_days": settings.raw_webhook_retention_days, "draft_days": settings.anonymous_draft_retention_days}
    pruned: dict[str, int] = {}
    async with get_sessionmaker()() as session:
        for name, sql in PRUNE_STATEMENTS:
            stmt = text(sql)
            used = {k: v for k, v in params.items() if f":{k}" in sql}
            result = await session.execute(stmt, used)
            pruned[name] = int(result.rowcount or 0)  # type: ignore[attr-defined]
        await session.commit()
    return pruned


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
    pruned = await prune_rows(s)
    log.info("rows_pruned", **pruned)
    size = await database_size_bytes()
    over = size > s.db_size_warn_mb * 1024 * 1024
    if over:
        log.warning("db_size_over_threshold", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    else:
        log.info("db_size", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    log.info("process_stats", **procstats.snapshot())  # idle figures at 04:00 UTC
    return MaintenanceResult(db_size_bytes=size, over_threshold=over, pruned=pruned)
