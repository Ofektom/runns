"""Store an upload as private media and hand out short-lived URLs (CLAUDE.md rule 10)."""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.media.models import MediaRecord
from app.media.store import MediaKind, get_media_store


async def store_upload(
    session: AsyncSession, data: bytes, kind: MediaKind, *, content_type: str | None = None
) -> MediaRecord:
    """Validate by content, upload, and add the `media` row. Raises MediaRejected or MediaStoreError."""
    store = get_media_store()
    stored = await asyncio.to_thread(store.upload, data, kind, declared_type=content_type)
    record = MediaRecord.from_stored(stored)
    session.add(record)
    await session.flush()
    return record


def signed_url(record: MediaRecord) -> str:
    """A signed URL that expires within `media_signed_url_ttl_seconds` (≤ 15 minutes)."""
    return get_media_store().url_for(record.to_stored(), ttl_seconds=get_settings().media_signed_url_ttl_seconds)
