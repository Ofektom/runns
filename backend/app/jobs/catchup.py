"""Catch up a missed nightly backup.

The 01:00 UTC run is lost if the host is down or asleep then (procrastinate defers a
periodic job at most 10 minutes late). On every heartbeat this queues one backup when
the last success is older than BACKUP_STALE_HOURS, nothing is queued or running, and no
attempt was made in the last BACKUP_CATCHUP_RETRY_MINUTES (so a failing backup is not
retried every minute). Idempotent: an extra backup only adds an object retention prunes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.jobs.defer import defer_in_tx
from app.jobs.tasks import NIGHTLY_BACKUP

log = structlog.get_logger(__name__)

_STATE_SQL = text(
    """
    SELECT
      (SELECT max(e.at) FROM procrastinate_jobs j JOIN procrastinate_events e ON e.job_id = j.id
        WHERE j.task_name = :task AND e.type = 'succeeded') AS last_success,
      (SELECT max(e.at) FROM procrastinate_jobs j JOIN procrastinate_events e ON e.job_id = j.id
        WHERE j.task_name = :task) AS last_activity,
      (SELECT count(*) FROM procrastinate_jobs
        WHERE task_name = :task AND status IN ('todo', 'doing')) AS pending
    """
)


async def ensure_recent_backup(now: datetime | None = None) -> int | None:
    """Queue a catch-up backup if one is due. Returns the job id, or None."""
    settings = get_settings()
    if not settings.backup_enabled:
        return None
    moment = now or datetime.now(UTC)
    async with get_sessionmaker()() as session:
        row = (await session.execute(_STATE_SQL, {"task": NIGHTLY_BACKUP})).one()
        if row.pending:
            return None
        if row.last_success is not None and moment - row.last_success <= timedelta(hours=settings.backup_stale_hours):
            return None
        if row.last_activity is not None and moment - row.last_activity < timedelta(
            minutes=settings.backup_catchup_retry_minutes
        ):
            return None
        job_id = await defer_in_tx(session, NIGHTLY_BACKUP, queue="system", timestamp=int(moment.timestamp()))
        await session.commit()
    log.warning(
        "backup_catchup_deferred",
        job_id=job_id,
        last_success=row.last_success.isoformat() if row.last_success else None,
    )
    return job_id
