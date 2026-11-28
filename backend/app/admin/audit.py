"""Audit log writer. Every admin write and sign-in event goes through `record()`."""

from __future__ import annotations

import ipaddress
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AuditLog
from app.core.logging import request_id_var

_STRIP = {"password", "password_hash", "totp_secret", "totp_secret_enc"}


def _clean(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    return {k: v for k, v in data.items() if k not in _STRIP}


def _valid_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return None
    return ip


def record(
    session: AsyncSession,
    action: str,
    *,
    actor_admin_id: uuid.UUID | None = None,
    actor_label: str | None = None,
    entity_type: str | None = None,
    entity_id: str | uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> AuditLog:
    """Add an audit row to the caller's transaction (committed with the change it records)."""
    row = AuditLog(
        actor_admin_id=actor_admin_id,
        actor_label=actor_label,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=_clean(before),
        after=_clean(after),
        ip=_valid_ip(ip),
        user_agent=(user_agent or None) and user_agent[:500],
        request_id=request_id_var.get(),
    )
    session.add(row)
    return row
