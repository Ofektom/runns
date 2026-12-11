"""Daily maintenance: database size check and pruning to stay under Supabase's 500 MB.

Pruned here (CLAUDE.md rule 21): raw webhook payloads after 30 days, rate-limit counters,
one-time codes and parse jobs after a day or two, and anonymous web drafts (never checked
out, so no customer) after a week. Phase 2.1 adds masked chat originals after
`chat.retention_days` (kept while the order is disputed or has an open dispute) and purchase GPS points after
30 days (kept while the order is disputed or has an open flag). Later phases add rider
breadcrumbs. List parse stats (admin AI usage) go after `ai.stats_keep_days`.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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
        "AND NOT EXISTS (SELECT 1 FROM disputes d WHERE d.order_id = o.id AND d.status = 'open') "
        "AND m.created_at < now() - make_interval(days => "
        "(SELECT (value #>> '{}')::int FROM settings WHERE key = 'chat.retention_days'))",
    ),
    (
        "purchase_points",
        "UPDATE order_purchases p SET point = NULL, accuracy_m = NULL FROM orders o "
        "WHERE o.id = p.order_id AND p.point IS NOT NULL AND o.status <> 'disputed' "
        "AND NOT EXISTS (SELECT 1 FROM disputes d WHERE d.order_id = o.id AND d.status = 'open') "
        "AND p.recorded_at < now() - interval '30 days' "
        "AND NOT EXISTS (SELECT 1 FROM order_flags f WHERE f.order_id = o.id AND f.status = 'open')",
    ),
    (
        "list_parses",
        "DELETE FROM list_parses WHERE created_at < now() - make_interval(days => "
        "COALESCE((SELECT (value #>> '{}')::int FROM settings WHERE key = 'ai.stats_keep_days'), 90))",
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
        "anonymous_drafts",
        "DELETE FROM orders WHERE customer_id IS NULL "
        "AND status IN ('draft', 'quoted', 'expired', 'cancelled') "
        "AND updated_at < now() - make_interval(days => :draft_days)",
    ),
)


# NDPA: KYC details of rejected applicants and of agents who left are deleted after
# kyc.retention_days_rejected / kyc.retention_days_after_exit (the row and its last-4s stay).
_KYC_DUE = text(
    "SELECT k.agent_id, k.selfie_media_id, k.id_doc_media_id, "
    "COALESCE((k.provider_result ->> 'purge_failures')::int, 0) AS failures FROM agent_kyc k JOIN agents a "
    "ON a.id = k.agent_id WHERE k.purged_at IS NULL AND a.left_at IS NOT NULL AND a.left_at < now() - "
    "make_interval(days => (SELECT (value #>> '{}')::int FROM settings WHERE key = CASE a.status "
    "WHEN 'rejected' THEN 'kyc.retention_days_rejected' ELSE 'kyc.retention_days_after_exit' END))"
)
_KYC_CLEAR = text(
    "UPDATE agent_kyc SET nin_enc = NULL, nin_name = NULL, selfie_media_id = NULL, id_doc_media_id = NULL, "
    "provider_result = '{}'::jsonb, account_number_enc = NULL, resolved_name = NULL, guarantor_name = NULL, "
    "guarantor_phone_enc = NULL, purged_at = now() WHERE agent_id = :agent"
)
_KYC_FAILED = text(
    "UPDATE agent_kyc SET provider_result = provider_result || jsonb_build_object('purge_failures', CAST(:n AS int)) "
    "WHERE agent_id = :agent"
)
KYC_PURGE_ALERT_AFTER = 3  # failed runs before ops is told


async def purge_kyc(session: AsyncSession) -> int:
    """Delete the selfie and ID document from the media store (Cloudinary destroy), then clear the
    row (4B Part A). A failed delete leaves the row for the next run; three failures raise an alert."""
    from app.media.models import MediaRecord
    from app.media.store import MediaStoreError, get_media_store
    from app.ops.alerts import raise_alert

    purged = 0
    for agent_id, selfie, id_doc, failures in (await session.execute(_KYC_DUE)).all():
        ids: list[uuid.UUID] = [m for m in (selfie, id_doc) if m is not None]
        records = [r for r in [await session.get(MediaRecord, m) for m in ids] if r is not None]
        try:
            if records:
                store = get_media_store()
                for record in records:
                    await asyncio.to_thread(store.delete, record.to_stored())
        except MediaStoreError:
            log.warning("kyc_purge_media_failed", agent_id=str(agent_id), failures=failures + 1, exc_info=True)
            await session.execute(_KYC_FAILED, {"n": failures + 1, "agent": agent_id})
            if failures + 1 >= KYC_PURGE_ALERT_AFTER:
                await raise_alert(
                    session, "kyc_purge_failed", "KYC photos couldn't be deleted from media storage",
                    ref=str(agent_id),
                )  # fmt: skip
            continue
        await session.execute(_KYC_CLEAR, {"agent": agent_id})
        # The selfie is also the profile photo: it goes with the rest.
        await session.execute(
            text("UPDATE agents SET photo_media_id = NULL WHERE id = :agent AND photo_media_id = ANY(:ids)"),
            {"agent": agent_id, "ids": ids},
        )
        for record in records:
            await session.delete(record)
        purged += 1
    return purged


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
        pruned["agent_kyc"] = await purge_kyc(session)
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
