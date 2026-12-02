"""Bring remote media (WhatsApp, later others) into the MediaStore.

The backend downloads the file itself (WhatsApp media URLs need the bearer token and
expire), holding it in memory: nothing touches disk. The size cap is enforced twice:
against a declared Content-Length, and while streaming, so an oversized file is never
fully downloaded. Then the bytes are validated and uploaded.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import httpx

from app.media.store import MediaKind, MediaStore, MediaStoreError, StoredMedia
from app.media.validation import MediaRejected

DOWNLOAD_TIMEOUT_SECONDS = 30.0


LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})


async def download_capped(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    headers: dict[str, str] | None = None,
    *,
    allow_local_http: bool = False,
) -> tuple[bytes, str | None]:
    """`allow_local_http` is for development only (the wa-simulate fake Graph on localhost)."""
    parts = urlsplit(url)
    local_http = allow_local_http and parts.scheme == "http" and parts.hostname in LOCAL_HOSTS
    if parts.scheme != "https" and not local_http:
        raise MediaRejected("media must be fetched over https")
    try:
        async with client.stream("GET", url, headers=headers, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            response.raise_for_status()
            declared_length = response.headers.get("content-length")
            if declared_length and declared_length.isdigit() and int(declared_length) > max_bytes:
                raise MediaRejected(f"file is {declared_length} bytes; the limit is {max_bytes}")
            buf = bytearray()
            async for chunk in response.aiter_bytes():
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise MediaRejected(f"file exceeds the {max_bytes}-byte limit")
            return bytes(buf), response.headers.get("content-type")
    except httpx.HTTPError as exc:
        raise MediaStoreError(f"media download failed: {type(exc).__name__}") from exc


async def ingest_remote(
    url: str,
    kind: MediaKind,
    *,
    store: MediaStore,
    max_bytes: int,
    headers: dict[str, str] | None = None,
    client: httpx.AsyncClient | None = None,
) -> StoredMedia:
    """Download `url` (with e.g. the WhatsApp bearer token in `headers`), validate, upload."""
    if client is None:
        async with httpx.AsyncClient(follow_redirects=True) as own:
            data, content_type = await download_capped(own, url, max_bytes, headers)
    else:
        data, content_type = await download_capped(client, url, max_bytes, headers)
    return await asyncio.to_thread(store.upload, data, kind, declared_type=content_type)
