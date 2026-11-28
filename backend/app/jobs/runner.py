"""Run the procrastinate worker inside the API process (JOBS_MODE=inprocess)."""

from __future__ import annotations

import asyncio
import contextlib

import structlog

from app.core.config import Settings

log = structlog.get_logger(__name__)


def worker_options(settings: Settings, *, install_signal_handlers: bool) -> dict[str, object]:
    return {
        "name": "runns-api",
        "concurrency": settings.jobs_concurrency,
        "listen_notify": True,
        "fetch_job_polling_interval": 5.0,
        "shutdown_graceful_timeout": 20.0,
        "install_signal_handlers": install_signal_handlers,
    }


class InProcessWorker:
    """Starts the worker as a background task on FastAPI startup and stops it on shutdown."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        from app.jobs.app import job_app

        await job_app.open_async()
        self._task = asyncio.create_task(self._run(), name="procrastinate-worker")

    async def _run(self) -> None:
        from app.jobs.app import job_app

        try:
            await job_app.run_worker_async(**worker_options(self._settings, install_signal_handlers=False))  # type: ignore[arg-type]
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("worker_crashed")
            raise

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        from app.jobs.app import job_app

        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        await job_app.close_async()
