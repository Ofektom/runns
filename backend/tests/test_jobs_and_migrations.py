"""procrastinate round trip, in-transaction defer, periodic tasks and maintenance."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.app import job_app
from app.jobs.defer import defer_in_tx
from app.jobs.tasks import DAILY_MAINTENANCE, ECHO, EXPIRE_APPROVALS, HEARTBEAT, NIGHTLY_BACKUP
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
    assert schedules == {
        HEARTBEAT: "* * * * *",
        NIGHTLY_BACKUP: "0 1 * * *",
        DAILY_MAINTENANCE: "0 4 * * *",
        EXPIRE_APPROVALS: "* * * * *",
        "payouts.daily": "*/15 * * * *",
        "recon.nightly": "7 * * * *",
        "agents.go_offline_stale": "* * * * *",
        "agents.unassign_silent": "* * * * *",
    }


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


async def test_daily_maintenance_prunes_old_rows_only() -> None:
    from app.ops import maintenance

    for age in ("31 days", "29 days"):
        db_exec(
            "INSERT INTO wa_webhook_events (id, raw, received_at) "
            "VALUES (gen_random_uuid(), '{}', now() - %s::interval)",
            age,
        )
    db_exec("INSERT INTO rate_limits (bucket, window_start, count) VALUES ('old', now() - '3 days'::interval, 1)")
    db_exec("INSERT INTO rate_limits (bucket, window_start, count) VALUES ('new', now(), 1)")
    customer = db_exec(
        "INSERT INTO customers (id, phone_e164, first_channel) "
        "VALUES (gen_random_uuid(), '+2348030000001', 'web') RETURNING id"
    )[0][0]
    for customer_id, age in ((None, "8 days"), (None, "1 day"), (customer, "30 days")):
        db_exec(
            "INSERT INTO orders (id, run_type, details, details_version, channel, status, customer_id, updated_at) "
            "VALUES (gen_random_uuid(), 'market', '{}', 1, 'web', 'quoted', %s, now() - %s::interval)",
            customer_id,
            age,
        )
    async with job_app.open_async():
        result = await maintenance.run()
    assert result.pruned["wa_webhook_events"] == 1
    assert result.pruned["rate_limits"] == 1
    assert result.pruned["anonymous_drafts"] == 1
    assert (result.pruned["chat_originals"], result.pruned["purchase_points"]) == (0, 0)
    assert db_exec("SELECT count(*) FROM wa_webhook_events")[0][0] == 1
    assert db_exec("SELECT count(*) FROM orders")[0][0] == 2  # the recent draft and the customer's order stay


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


async def test_stalled_jobs_are_retried_and_live_ones_are_not() -> None:
    from app.jobs.recovery import retry_stalled_jobs

    dead = db_exec(
        "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() - interval '5 minutes') RETURNING id"
    )[0][0]
    # Dated ahead so a slow machine can't age it past the 30 s stall threshold mid-test.
    alive = db_exec(
        "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now() + interval '1 hour') RETURNING id"
    )[0][0]
    stalled_job = db_exec(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, status, worker_id) "
        "VALUES ('default', 'echo', 'doing', %s) RETURNING id",
        dead,
    )[0][0]
    running_job = db_exec(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, status, worker_id) "
        "VALUES ('default', 'echo', 'doing', %s) RETURNING id",
        alive,
    )[0][0]

    async with job_app.open_async():
        assert await retry_stalled_jobs() == 1
    statuses = dict(db_exec("SELECT id, status FROM procrastinate_jobs"))
    assert statuses[stalled_job] == "todo"
    assert statuses[running_job] == "doing"


async def test_worker_start_retries_stalled_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.jobs import recovery, runner

    calls: list[str] = []

    async def fake_retry() -> int:
        calls.append("retry")
        return 2

    async def idle_worker(**_: object) -> None:
        calls.append("worker")

    monkeypatch.setattr(recovery, "retry_stalled_jobs", fake_retry)
    monkeypatch.setattr(job_app, "run_worker_async", idle_worker)
    monkeypatch.setattr(job_app, "open_async", lambda: _noop())
    monkeypatch.setattr(job_app, "close_async", _noop)

    worker = runner.InProcessWorker(get_settings())
    await worker.start()
    await worker.stop()
    assert calls[0] == "retry"  # recovery runs before the worker starts fetching jobs


def test_heartbeat_task_runs_recovery() -> None:
    import inspect

    from app.jobs import tasks

    source = inspect.getsource(tasks.heartbeat.func)
    assert "retry_stalled_jobs" in source
    assert "ensure_recent_backup" in source


def _backup_job(status: str, event: str, age: str) -> None:
    job = db_exec(
        "INSERT INTO procrastinate_jobs (queue_name, task_name, status) VALUES ('system', %s, %s) RETURNING id",
        NIGHTLY_BACKUP,
        status,
    )[0][0]
    db_exec(
        "INSERT INTO procrastinate_events (job_id, type, at) VALUES (%s, %s, now() - %s::interval)", job, event, age
    )


@pytest.fixture
def backups_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings
    from app.jobs import catchup

    monkeypatch.setattr(catchup, "get_settings", lambda: Settings(backup_enabled=True, jobs_mode="off"))


def _queued_backups() -> int:
    return int(
        db_exec(  # type: ignore[call-overload]
            "SELECT count(*) FROM procrastinate_jobs WHERE task_name = %s AND status = 'todo'", NIGHTLY_BACKUP
        )[0][0]
    )


@pytest.mark.usefixtures("backups_on")
async def test_missed_backup_is_queued_once() -> None:
    from app.jobs.catchup import ensure_recent_backup

    _backup_job("succeeded", "succeeded", "30 hours")  # older than BACKUP_STALE_HOURS (26)
    assert await ensure_recent_backup() is not None
    assert await ensure_recent_backup() is None  # one already queued
    assert _queued_backups() == 1


@pytest.mark.usefixtures("backups_on")
async def test_no_catch_up_after_a_recent_backup() -> None:
    from app.jobs.catchup import ensure_recent_backup

    _backup_job("succeeded", "succeeded", "2 hours")
    assert await ensure_recent_backup() is None
    assert _queued_backups() == 0


@pytest.mark.usefixtures("backups_on")
async def test_failed_catch_up_waits_for_the_retry_window() -> None:
    from app.jobs.catchup import ensure_recent_backup

    _backup_job("failed", "failed", "10 minutes")  # never succeeded, failed recently
    assert await ensure_recent_backup() is None
    db_exec("UPDATE procrastinate_events SET at = now() - interval '61 minutes'")
    assert await ensure_recent_backup() is not None


async def test_no_catch_up_when_backups_are_disabled() -> None:
    from app.jobs.catchup import ensure_recent_backup

    assert await ensure_recent_backup() is None  # BACKUP_ENABLED is false in tests
    assert _queued_backups() == 0


def test_shutdown_timeout_fits_the_hosts_window() -> None:
    from app.core.config import get_settings
    from app.jobs.runner import worker_options

    opts = worker_options(get_settings(), install_signal_handlers=False)
    # uvicorn drains requests for 10 s, then jobs get this long: together under 30 s.
    assert 10 + float(opts["shutdown_graceful_timeout"]) < 30  # type: ignore[arg-type]
