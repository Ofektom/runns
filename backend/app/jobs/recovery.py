"""Recover jobs left `doing` by a worker that died (a restart, a sleep, an OOM kill).

procrastinate marks a worker stalled when it stops heartbeating. Its jobs are retried
here on worker start and on every `heartbeat` task. That is safe only because every
job is idempotent (CLAUDE.md): running one twice must have the same effect as once.
"""

from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)

# Matches procrastinate's default stalled-worker detection (heartbeat every 10 s).
STALLED_AFTER_SECONDS = 30.0


async def retry_stalled_jobs() -> int:
    """Retry every job held by a stalled worker. Returns how many were retried."""
    from app.jobs.app import job_app

    manager = job_app.job_manager
    stalled = list(await manager.get_stalled_jobs(seconds_since_heartbeat=STALLED_AFTER_SECONDS))
    for job in stalled:
        await manager.retry_job(job)
        log.warning("stalled_job_retried", job_id=job.id, task_name=job.task_name, attempts=job.attempts)
    return len(stalled)
