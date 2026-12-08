"""Daily maintenance: database size check and pruning to stay under Supabase's 500 MB.

Pruned here (CLAUDE.md rule 21): raw webhook payloads after 30 days, rate-limit counters,
one-time codes and parse jobs after a day or two, and anonymous web drafts (never checked
out, so no customer) after a week. Phase 2.1 adds masked chat originals after
`chat.retention_days` (kept while the order is disputed) and purchase GPS points after
30 days (kept while the order is disputed or has an open flag). Later phases add rider
breadcrumbs.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.ops import procstats

log = structlog.get_logger(__name__)

# Heartbeats run every minute, so the `system` queue is pruned sooner than other jobs.
# Two days still keeps the last nightly_backup success that /readyz reports.
SYSTEM_QUEUE_HOURS = 48
OTHER_JOBS_HOURS = 24 * 7


@dataclass(frozen=True)
class MaintenanceResult:
    db_size_bytes: int
    over_threshold: bool
    pruned: dict[str, int]


# (name, SQL deleting old rows; :days is the retention in days)
PRUNE_STATEMENTS: tuple[tuple[str, str], ...] = (
    ("wa_webhook_events", "DELETE FROM wa_webhook_events WHERE received_at < now() - make_interval(days => :raw_days)"),
    (
        "provider_events",
        "DELETE FROM provider_events WHERE received_at < now() - make_interval(days => :raw_days) "
        "AND processed_at IS NOT NULL",
    ),
    ("rate_limits", "DELETE FROM rate_limits WHERE window_start < now() - interval '2 days'"),
    ("otp_challenges", "DELETE FROM otp_challenges WHERE created_at < now() - interval '1 day'"),
    ("parse_jobs", "DELETE FROM parse_jobs WHERE created_at < now() - interval '1 day'"),
    (
        "chat_originals",
        "DELETE FROM order_messages_raw r USING order_messages m, orders o "
        "WHERE r.message_id = m.id AND o.id = m.order_id AND o.status <> 'disputed' "
        "AND m.created_at < now() - make_interval(days => "
        "(SELECT (value #>> '{}')::int FROM settings WHERE key = 'chat.retention_days'))",
    ),
    (
        "purchase_points",
        "UPDATE order_purchases p SET point = NULL, accuracy_m = NULL FROM orders o "
        "WHERE o.id = p.order_id AND p.point IS NOT NULL AND o.status <> 'disputed' "
        "AND p.recorded_at < now() - interval '30 days' "
        "AND NOT EXISTS (SELECT 1 FROM order_flags f WHERE f.order_id = o.id AND f.status = 'open')",
    ),
    (
        "rider_positions",
        "DELETE FROM rider_positions WHERE at < now() - make_interval(days => "
        "(SELECT (value #>> '{}')::int FROM settings WHERE key = 'location.retention_days'))",
    ),
    (
        "order_push_subscriptions",
        "DELETE FROM push_subscriptions s USING orders o WHERE s.owner_type = 'order' AND o.id = s.owner_id "
        "AND o.status IN ('completed', 'settled', 'refunded', 'cancelled', 'expired')",
    ),
    (
        # NDPA: KYC details of rejected applicants and of agents who left are deleted after
        # kyc.retention_days_rejected / kyc.retention_days_after_exit (the row and its last-4s stay).
        "agent_kyc",
        "UPDATE agent_kyc k SET nin_enc = NULL, nin_name = NULL, selfie_media_id = NULL, id_doc_media_id = NULL, "
        "provider_result = '{}'::jsonb, account_number_enc = NULL, resolved_name = NULL, guarantor_name = NULL, "
        "guarantor_phone_enc = NULL, purged_at = now() FROM agents a "
        "WHERE a.id = k.agent_id AND k.purged_at IS NULL AND a.left_at IS NOT NULL AND a.left_at < now() - "
        "make_interval(days => (SELECT (value #>> '{}')::int FROM settings WHERE key = CASE a.status "
        "WHEN 'rejected' THEN 'kyc.retention_days_rejected' ELSE 'kyc.retention_days_after_exit' END))",
    ),
    (
        "anonymous_drafts",
        "DELETE FROM orders WHERE customer_id IS NULL "
        "AND status IN ('draft', 'quoted', 'expired', 'cancelled') "
        "AND updated_at < now() - make_interval(days => :draft_days)",
    ),
)


async def prune_rows(settings: Settings) -> dict[str, int]:
    """Delete by age only, so running twice is harmless."""
    params = {"raw_days": settings.raw_webhook_retention_days, "draft_days": settings.anonymous_draft_retention_days}
    pruned: dict[str, int] = {}
    async with get_sessionmaker()() as session:
        for name, sql in PRUNE_STATEMENTS:
            stmt = text(sql)
            used = {k: v for k, v in params.items() if f":{k}" in sql}
            result = await session.execute(stmt, used)
            pruned[name] = int(result.rowcount or 0)  # type: ignore[attr-defined]
        await session.commit()
    return pruned


async def database_size_bytes() -> int:
    async with get_sessionmaker()() as session:
        return int((await session.execute(text("SELECT pg_database_size(current_database())"))).scalar_one())


async def prune_jobs() -> None:
    from app.jobs.app import job_app

    manager = job_app.job_manager
    await manager.delete_old_jobs(
        nb_hours=SYSTEM_QUEUE_HOURS, queue="system", include_failed=True, include_cancelled=True, include_aborted=True
    )
    await manager.delete_old_jobs(
        nb_hours=OTHER_JOBS_HOURS, include_failed=True, include_cancelled=True, include_aborted=True
    )


async def run(settings: Settings | None = None) -> MaintenanceResult:
    s = settings or get_settings()
    await prune_jobs()
    pruned = await prune_rows(s)
    log.info("rows_pruned", **pruned)
    size = await database_size_bytes()
    over = size > s.db_size_warn_mb * 1024 * 1024
    if over:
        log.warning("db_size_over_threshold", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    else:
        log.info("db_size", db_size_mb=round(size / 1048576, 1), threshold_mb=s.db_size_warn_mb)
    log.info("process_stats", **procstats.snapshot())  # idle figures at 04:00 UTC
    return MaintenanceResult(db_size_bytes=size, over_threshold=over, pruned=pruned)
