"""Job tasks and periodic schedules.

Every task MUST be idempotent: the host can restart at any time, and a job left
running is retried (app.jobs.recovery), so it may run more than once. Each task says
why running it twice is safe.

Task names are explicit and stable: /readyz and cleanup query them, and renaming one
orphans its queued jobs.
"""

from __future__ import annotations

import asyncio

import structlog

from app.core.config import get_settings
from app.jobs.app import job_app

log = structlog.get_logger(__name__)

HEARTBEAT = "heartbeat"
NIGHTLY_BACKUP = "nightly_backup"
DAILY_MAINTENANCE = "daily_maintenance"
ECHO = "echo"


@job_app.periodic(cron="* * * * *", periodic_id=HEARTBEAT)
@job_app.task(name=HEARTBEAT, queue="system", pass_context=False)
async def heartbeat(timestamp: int) -> None:
    """Proves the worker executes jobs (read by /readyz), keeps Supabase active,
    retries jobs held by a stalled worker, and queues a backup missed during downtime.
    Idempotent: no state of its own, and the catch-up checks for a queued backup first."""
    from app.jobs.catchup import ensure_recent_backup
    from app.jobs.recovery import retry_stalled_jobs

    await retry_stalled_jobs()
    await ensure_recent_backup()


@job_app.periodic(cron="0 1 * * *", periodic_id=NIGHTLY_BACKUP)
@job_app.task(name=NIGHTLY_BACKUP, queue="system", retry=2)
async def nightly_backup(timestamp: int) -> None:
    """01:00 UTC: stream pg_dump -Fc | gzip to R2, then prune old backups.
    Idempotent: each run writes a new timestamped object and pruning is by age, so a
    repeat only adds one extra backup that retention later removes."""
    if not get_settings().backup_enabled:
        log.info("backup_skipped", reason="BACKUP_ENABLED is false")
        return
    from app.ops import backup  # boto3 is imported lazily, only when a backup runs

    await asyncio.to_thread(backup.run_backup)


@job_app.periodic(cron="0 4 * * *", periodic_id=DAILY_MAINTENANCE)
@job_app.task(name=DAILY_MAINTENANCE, queue="system")
async def daily_maintenance(timestamp: int) -> None:
    """04:00 UTC: log database size (warn above DB_SIZE_WARN_MB) and prune old rows.
    Idempotent: deletes by age only."""
    from app.ops import maintenance

    await maintenance.run()


@job_app.task(name=ECHO, queue="default")
async def echo(message: str) -> str:
    """Test and smoke-check task proving a job round trip. Idempotent: it only logs."""
    log.info("echo", message=message)
    return message


EXPIRE_QUOTE = "orders.expire_quote"
EXPIRE_PAYMENT = "orders.expire_payment"


@job_app.task(name=EXPIRE_QUOTE, queue="default", retry=3)
async def expire_quote(order_id: str, version: int) -> None:
    """Scheduled at a quote's expiry. Idempotent: it acts only while the order is still
    quoted on that version past its expiry, so a repeat (or a stale timer) is a no-op."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.orders.service import OrderService

    async with get_sessionmaker()() as session:
        expired = await OrderService(session).expire_quote(uuid.UUID(order_id), version)
        await session.commit()
    log.info("quote_timer", order_id=order_id, version=version, expired=expired)


@job_app.task(name=EXPIRE_PAYMENT, queue="default", retry=3)
async def expire_payment(order_id: str) -> None:
    """Scheduled at the end of the payment window. Idempotent: acts only while the order is
    still awaiting payment past its window."""
    import uuid

    from app.core.db import get_sessionmaker
    from app.orders.service import OrderService

    async with get_sessionmaker()() as session:
        expired = await OrderService(session).expire_payment(uuid.UUID(order_id))
        await session.commit()
    log.info("payment_timer", order_id=order_id, expired=expired)
