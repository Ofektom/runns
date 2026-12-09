"""In-memory stand-ins for vendors used by the Phase 2.1 tests (no network)."""

from __future__ import annotations

import hashlib
import itertools
from typing import Any

from app.media.store import POLICIES, MediaKind, StoredMedia
from app.media.validation import validate_media

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
OPUS = b"OggS\x00\x02" + b"\x00" * 22 + b"OpusHead" + b"\x00" * 100


class FakeMediaStore:
    """Validates like the real store, keeps nothing, signs URLs with a fake host."""

    def __init__(self, voice_seconds: float = 12.0) -> None:
        self.voice_seconds = voice_seconds
        self.uploads: list[StoredMedia] = []
        self.deleted: list[str] = []
        self.fail_deletes = False
        self._ids = itertools.count(1)

    def upload(self, data: bytes, kind: MediaKind, *, declared_type: str | None = None) -> StoredMedia:
        found = validate_media(data, kind, 10 * 1024 * 1024, declared_type)
        policy = POLICIES[kind]
        media = StoredMedia(
            kind=kind,
            public_id=f"test/{policy.folder}/{next(self._ids)}",
            resource_type=policy.resource_type,
            delivery_type=policy.delivery_type,
            format=found.format,
            bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            duration=self.voice_seconds if policy.resource_type == "video" else None,
        )
        self.uploads.append(media)
        return media

    def url_for(self, media: StoredMedia, *, ttl_seconds: int | None = None) -> str:
        return f"https://media.test/{media.public_id}?expires={ttl_seconds}"

    def delete(self, media: StoredMedia) -> None:
        from app.media.store import MediaStoreError

        if self.fail_deletes:
            raise MediaStoreError("delete failed")
        self.deleted.append(media.public_id)


def deep_strings(value: Any) -> list[str]:
    """Every key and string value in a JSON-like structure."""
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (str(k), *deep_strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in deep_strings(v)]
    return [value] if isinstance(value, str) else []
