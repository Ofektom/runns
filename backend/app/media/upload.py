"""Take a raw-body upload from an HTTP request as private media (shared by the order page and
the agent app). The body is checked by content (`media.validation`), never by its name."""

from __future__ import annotations

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.core.errors import ProblemError
from app.media.models import MediaRecord
from app.media.service import store_upload
from app.media.store import MediaKind, MediaStoreError
from app.media.validation import MediaRejected


async def upload_body(request: Request, session: AsyncSession, kind: MediaKind) -> MediaRecord:
    views = await load_settings(session)
    data = await request.body()
    if len(data) > views.get_int("parse.max_upload_bytes"):
        raise ProblemError(413, "File too large", "Send a file under 10 MB.", code="too_large")
    try:
        return await store_upload(session, data, kind, content_type=request.headers.get("content-type"))
    except MediaRejected as exc:
        raise ProblemError(415, "File not accepted", str(exc), code="unsupported") from None
    except MediaStoreError:
        raise ProblemError(503, "Can't take files right now", "Please try again shortly.", code="media_off") from None
