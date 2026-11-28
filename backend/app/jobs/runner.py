"""Run the procrastinate worker inside the API process (JOBS_MODE=inprocess)."""

from __future__ import annotations

import asyncio
import contextlib

import structlog

from app.core.config import Settings

log = structlog.get_logger(__name__)

RESTART_MIN_SECONDS = 5.0
RESTART_MAX_SECONDS = 60.0
# A worker that ran this long before failing gets the short delay again.
RESTART_RESET_AFTER_SECONDS = 300.0


def worker_options(settings: Settings, *, install_signal_handlers: bool) -> dict[str, object]:
    return {
        "name": "runns-api",
        "concurrency": settings.jobs_concurrency,
        "listen_notify": True,
        "fetch_job_polling_interval": 5.0,
        # On SIGTERM, running jobs get this long to finish before they are aborted (and later
        # retried: every job is idempotent). Fits inside the host's 30 s shutdown window.
        "shutdown_graceful_timeout": settings.jobs_shutdown_graceful_seconds,
        "install_signal_handlers": install_signal_handlers,
    }


class InProcessWorker:
    """Starts the worker as a background task on FastAPI startup and stops it on shutdown."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._task: asyncio.Task[None] | None = None
        self.restarts = 0

    async def start(self) -> None:
        from app.jobs.app import job_app

        await job_app.open_async()
        await self._recover()
        self._task = asyncio.create_task(self._run(), name="procrastinate-worker")

    async def _recover(self) -> None:
        """Retry jobs a previous instance left running (it was restarted or killed)."""
        from app.jobs.recovery import retry_stalled_jobs

        try:
            retried = await retry_stalled_jobs()
            if retried:
                log.warning("stalled_jobs_recovered_on_start", count=retried)
        except Exception:
            # Startup must not fail on this; the heartbeat task tries again every minute.
            log.exception("stalled_job_recovery_failed")

    async def _run(self) -> None:
        """Run the worker, restarting it with backoff if it fails (e.g. a database blip),
        so a transient error never leaves the API up with jobs silently stopped."""
        from app.jobs.app import job_app

        delay = RESTART_MIN_SECONDS
        while True:
            started = asyncio.get_running_loop().time()
            try:
                await job_app.run_worker_async(**worker_options(self._settings, install_signal_handlers=False))  # type: ignore[arg-type]
                return  # the worker stopped cleanly
            except asyncio.CancelledError:
                raise
            except Exception:
                self.restarts += 1
                if asyncio.get_running_loop().time() - started > RESTART_RESET_AFTER_SECONDS:
                    delay = RESTART_MIN_SECONDS
                log.exception("worker_crashed", restart_in_seconds=delay, restarts=self.restarts)
                await asyncio.sleep(delay)
                delay = min(delay * 2, RESTART_MAX_SECONDS)

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        """Graceful stop (FastAPI shutdown after SIGTERM): procrastinate stops fetching jobs,
        waits up to jobs_shutdown_graceful_seconds for running ones, then closes its pool."""
        from app.jobs.app import job_app

        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        await job_app.close_async()
