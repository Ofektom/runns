"""Cloudinary implementation of MediaStore.

Uploads are server-side and signed with the API secret (no unsigned presets). Private
kinds use type="authenticated" and are served through signed download URLs with an
`expires_at` at most 15 minutes ahead. The SDK is synchronous and imported lazily;
async callers run these methods in a thread.
"""

from __future__ import annotations

import hashlib
import io
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from app.core.config import MAX_SIGNED_URL_TTL_SECONDS, Settings
from app.core.ids import uuid7
from app.media.store import POLICIES, MediaKind, MediaStoreError, StoredMedia
from app.media.validation import validate_media

UPLOAD_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class CloudinaryCredentials:
    cloud_name: str
    api_key: str
    api_secret: str

    def as_options(self) -> dict[str, str]:
        return {"cloud_name": self.cloud_name, "api_key": self.api_key, "api_secret": self.api_secret}


def credentials_from(settings: Settings) -> CloudinaryCredentials | None:
    if settings.cloudinary_url is not None:
        parts = urlsplit(settings.cloudinary_url.get_secret_value())
        if parts.scheme != "cloudinary" or not (parts.hostname and parts.username and parts.password):
            raise MediaStoreError("CLOUDINARY_URL must look like cloudinary://<api_key>:<api_secret>@<cloud_name>")
        return CloudinaryCredentials(parts.hostname, unquote(parts.username), unquote(parts.password))
    if settings.cloudinary_cloud_name and settings.cloudinary_api_key and settings.cloudinary_api_secret:
        return CloudinaryCredentials(
            settings.cloudinary_cloud_name,
            settings.cloudinary_api_key,
            settings.cloudinary_api_secret.get_secret_value(),
        )
    return None


class CloudinaryMediaStore:
    def __init__(self, credentials: CloudinaryCredentials, *, folder: str, max_bytes: int, ttl_seconds: int) -> None:
        self._creds = credentials
        self._folder = folder.strip("/")
        self._max_bytes = max_bytes
        self._ttl = ttl_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> CloudinaryMediaStore:
        creds = credentials_from(settings)
        if creds is None:
            raise MediaStoreError(
                "Cloudinary is not configured: set CLOUDINARY_URL, or CLOUDINARY_CLOUD_NAME, "
                "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET"
            )
        return cls(
            creds,
            folder=settings.cloudinary_folder,
            max_bytes=settings.media_max_bytes,
            ttl_seconds=settings.media_signed_url_ttl_seconds,
        )

    def upload(self, data: bytes, kind: MediaKind, *, declared_type: str | None = None) -> StoredMedia:
        import cloudinary.exceptions
        import cloudinary.uploader

        sniffed = validate_media(data, kind, self._max_bytes, declared_type)
        policy = POLICIES[kind]
        public_id = str(uuid7())
        try:
            # Always a stream, never a str: the SDK treats strings as file paths or remote URLs.
            result: dict[str, Any] = cloudinary.uploader.upload(
                io.BytesIO(data),
                filename=f"{public_id}.{sniffed.format}",
                public_id=public_id,
                folder=f"{self._folder}/{policy.folder}",
                resource_type=policy.resource_type,
                type=policy.delivery_type,
                overwrite=False,  # a retried job can never replace an existing file
                unique_filename=False,
                use_filename=False,
                timeout=UPLOAD_TIMEOUT_SECONDS,
                **self._creds.as_options(),
            )
        except cloudinary.exceptions.Error as exc:
            raise MediaStoreError(f"Cloudinary upload failed: {exc}") from exc

        if result.get("type") != policy.delivery_type or result.get("resource_type") != policy.resource_type:
            raise MediaStoreError(
                f"Cloudinary stored {kind.value} as {result.get('resource_type')}/{result.get('type')}, "
                f"expected {policy.resource_type}/{policy.delivery_type}"
            )
        return StoredMedia(
            kind=kind,
            public_id=str(result["public_id"]),
            resource_type=policy.resource_type,
            delivery_type=policy.delivery_type,
            format=str(result.get("format") or sniffed.format),
            bytes=int(result.get("bytes") or len(data)),
            sha256=hashlib.sha256(data).hexdigest(),
            version=int(result["version"]) if result.get("version") is not None else None,
            width=result.get("width"),
            height=result.get("height"),
            duration=float(result["duration"]) if result.get("duration") is not None else None,
        )

    def url_for(self, media: StoredMedia, *, ttl_seconds: int | None = None) -> str:
        import cloudinary.utils

        if media.delivery_type == "upload":
            url, _ = cloudinary.utils.cloudinary_url(
                media.public_id,
                resource_type=media.resource_type,
                type="upload",
                format=media.format,
                version=media.version,
                secure=True,
                cloud_name=self._creds.cloud_name,
            )
            return str(url)

        ttl = self._ttl if ttl_seconds is None else ttl_seconds
        if not 1 <= ttl <= MAX_SIGNED_URL_TTL_SECONDS:
            raise ValueError(f"signed URLs for private media must expire within {MAX_SIGNED_URL_TTL_SECONDS} s")
        return str(
            cloudinary.utils.private_download_url(
                media.public_id,
                media.format,
                resource_type=media.resource_type,
                type="authenticated",
                expires_at=int(time.time()) + ttl,
                **self._creds.as_options(),
            )
        )

    def delete(self, media: StoredMedia) -> None:
        import cloudinary.exceptions
        import cloudinary.uploader

        try:
            cloudinary.uploader.destroy(
                media.public_id,
                resource_type=media.resource_type,
                type=media.delivery_type,
                invalidate=True,
                **self._creds.as_options(),
            )
        except cloudinary.exceptions.Error as exc:
            raise MediaStoreError(f"Cloudinary delete failed: {exc}") from exc
