"""Alembic environment (async, psycopg driver).

Migrations use psycopg rather than asyncpg because procrastinate's schema is a
multi-statement SQL script, which asyncpg's prepared statements cannot run. A Postgres
advisory lock serialises concurrent runs (RUN_MIGRATIONS_ON_START on every boot).
"""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.admin.models
import app.agents.models
import app.catalog.models
import app.channels.whatsapp.models
import app.chat.models
import app.conversation.models
import app.customers.models
import app.dispatch.models
import app.disputes.models
import app.escrow.models
import app.ledger.models
import app.media.models
import app.notify.models
import app.ops.models
import app.orders.models
import app.parsing.models
import app.payments.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base

target_metadata = Base.metadata
MIGRATION_LOCK_ID = 7_406_215_001  # arbitrary, unique to Runns migrations


def migration_url() -> str:
    configured = context.config.get_main_option("sqlalchemy.url")
    url = configured or get_settings().jobs_database_url
    return "postgresql+psycopg://" + url.split("://", 1)[1]


def include_object(obj: object, name: str | None, type_: str, reflected: bool, compare_to: object) -> bool:
    # procrastinate and PostGIS own their tables; autogenerate must not touch them.
    return not (type_ == "table" and name and (name.startswith("procrastinate_") or name == "spatial_ref_sys"))


def run_offline() -> None:
    context.configure(
        url=migration_url(), target_metadata=target_metadata, literal_binds=True, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": MIGRATION_LOCK_ID})
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=include_object, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = create_async_engine(migration_url(), poolclass=pool.NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
