"""The procrastinate app: a Postgres job queue (no Redis).

The worker uses psycopg on JOBS_DATABASE_URL, which must be a direct or session-mode
connection because it LISTENs for new jobs.
"""

from __future__ import annotations

import procrastinate

from app.core.config import get_settings

_settings = get_settings()

job_app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(
        conninfo=_settings.jobs_database_url,
        min_size=1,
        max_size=_settings.jobs_pool_max,
    ),
    import_paths=["app.jobs.tasks"],
)
