"""procrastinate round trip, in-transaction defer, periodic tasks and maintenance."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.app import job_app
from app.jobs.defer import defer_in_tx
from app.jobs.tasks import DAILY_MAINTENANCE, ECHO, HEARTBEAT, NIGHTLY_BACKUP
from tests.conftest import db_exec


async def _run_worker_once() -> None:
    async with job_app.open_async():
        await job_app.run_worker_async(wait=False, install_signal_handlers=False, listen_notify=False)


async def test_defer_in_tx_runs_after_commit(session: AsyncSession) -> None:
    job_id = await defer_in_tx(session, ECHO, message="hello")
    await session.commit()
    assert db_exec("SELECT status FROM procrastinate_jobs WHERE id = %s", job_id) == [("todo",)]

    await _run_worker_once()
    assert db_exec("SELECT status FROM procrastinate_jobs WHERE id = %s", job_id) == [("succeeded",)]


async def test_defer_in_tx_disappears_on_rollback(session: AsyncSession) -> None:
    await defer_in_tx(session, ECHO, message="never")
    await session.rollback()
    assert db_exec("SELECT count(*) FROM procrastinate_jobs") == [(0,)]


async def test_defer_through_procrastinate_api_round_trip() -> None:
    from app.jobs.tasks import echo

    async with job_app.open_async():
        job_id = await echo.defer_async(message="direct")
        await job_app.run_worker_async(wait=False, install_signal_handlers=False, listen_notify=False)
    assert db_exec("SELECT status FROM procrastinate_jobs WHERE id = %s", job_id) == [("succeeded",)]


def test_periodic_schedules() -> None:
    schedules = {p.task.name: p.cron for p in job_app.periodic_registry.periodic_tasks.values()}
    assert schedules == {HEARTBEAT: "* * * * *", NIGHTLY_BACKUP: "0 1 * * *", DAILY_MAINTENANCE: "0 4 * * *"}


async def test_nightly_backup_is_a_noop_when_disabled(session: AsyncSession) -> None:
    job_id = await defer_in_tx(session, NIGHTLY_BACKUP, queue="system", timestamp=0)
    await session.commit()
    await _run_worker_once()
    assert db_exec("SELECT status FROM procrastinate_jobs WHERE id = %s", job_id) == [("succeeded",)]


async def test_daily_maintenance_prunes_old_finished_jobs() -> None:
    from app.ops import maintenance

    for queue, age in (("system", "3 days"), ("system", "1 hour"), ("default", "8 days"), ("default", "2 days")):
        job = db_exec(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, status) VALUES (%s, 'x', 'succeeded') RETURNING id",
            queue,
        )[0][0]
        db_exec(
            "INSERT INTO procrastinate_events (job_id, type, at) VALUES (%s, 'succeeded', now() - %s::interval)",
            job,
            age,
        )
    async with job_app.open_async():
        result = await maintenance.run()
    assert result.db_size_bytes > 0
    assert not result.over_threshold
    remaining = db_exec("SELECT queue_name FROM procrastinate_jobs ORDER BY queue_name")
    assert remaining == [("default",), ("system",)]


async def test_in_process_worker_restarts_after_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from app.core.config import get_settings
    from app.jobs import runner

    calls = 0

    async def flaky_worker(**_: object) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database blip")
        await asyncio.sleep(3600)

    monkeypatch.setattr(runner, "RESTART_MIN_SECONDS", 0.01)
    monkeypatch.setattr(job_app, "run_worker_async", flaky_worker)
    monkeypatch.setattr(job_app, "open_async", lambda: _noop())
    monkeypatch.setattr(job_app, "close_async", _noop)

    worker = runner.InProcessWorker(get_settings())
    await worker.start()
    for _ in range(100):
        if calls >= 2:
            break
        await asyncio.sleep(0.01)
    assert calls == 2
    assert worker.restarts == 1
    assert worker.running
    await worker.stop()
    assert not worker.running


async def _noop() -> None:
    return None
