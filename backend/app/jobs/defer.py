"""Defer a job inside the caller's SQLAlchemy transaction (CLAUDE.md rule 4).

procrastinate's own `defer_async` uses its psycopg pool, i.e. a separate transaction.
Webhooks must persist their payload and enqueue the job atomically, so this calls
procrastinate's defer SQL function on the session's own connection: the job exists
only if the transaction commits. The insert trigger NOTIFYs the worker on commit.

This relies on procrastinate's `procrastinate_defer_jobs_v2` function (procrastinate 3.x,
pinned in pyproject.toml); tests/test_jobs.py fails if a procrastinate upgrade changes it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import orjson
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_DEFER_SQL = text(
    """
    SELECT unnest(procrastinate_defer_jobs_v2(ARRAY[
        ROW(:queue, :task_name, :priority, :lock, :queueing_lock, CAST(:args AS jsonb), :scheduled_at, NULL)
        ::procrastinate_job_to_defer_v2
    ])) AS id
    """
)


async def defer_in_tx(
    session: AsyncSession,
    task_name: str,
    *,
    queue: str = "default",
    priority: int = 0,
    lock: str | None = None,
    queueing_lock: str | None = None,
    scheduled_at: datetime | None = None,
    **kwargs: Any,
) -> int:
    """Insert a job in the session's current transaction and return its id."""
    result = await session.execute(
        _DEFER_SQL,
        {
            "queue": queue,
            "task_name": task_name,
            "priority": priority,
            "lock": lock,
            "queueing_lock": queueing_lock,
            "args": orjson.dumps(kwargs).decode(),
            "scheduled_at": scheduled_at,
        },
    )
    return int(result.scalar_one())
