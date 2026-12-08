"""Raise an alert for ops (shown on admin Overview and Finance). One open alert per kind and
ref: raising it again while it is open does nothing, so retries don't flood the list."""

from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ops.models import Alert

log = structlog.get_logger(__name__)


async def raise_alert(
    session: AsyncSession, kind: str, message: str, *, ref: str | None = None, severity: str = "warning"
) -> Alert:
    existing = (
        await session.execute(
            select(Alert).where(Alert.kind == kind, Alert.ref == ref, Alert.status == "open").limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    alert = Alert(kind=kind, severity=severity, ref=ref, message=message)
    session.add(alert)
    await session.flush()
    log.warning("alert_raised", kind=kind, ref=ref, severity=severity)
    return alert
