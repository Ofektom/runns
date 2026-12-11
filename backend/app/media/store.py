"""Media storage interface. Cloudinary is the implementation today; the interface lets it
be swapped without touching domain code.

Rules (CLAUDE.md rule 10):
- uploads are server-side only and signed; browsers never upload directly;
- receipts, proof-of-delivery photos, KYC/ID images and voice notes are private
  ("authenticated") and are delivered only through signed URLs that expire in at most
  15 minutes; product and item images may be public;
- the database stores only the public id and metadata (StoredMedia), never a URL.
"""

from __future__ import annotations

import enum
from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol

DeliveryType = Literal["upload", "authenticated"]  # Cloudinary's "type": public or private
ResourceType = Literal["image", "video"]  # audio is stored as "video" on Cloudinary


class MediaKind(enum.StrEnum):
    product_image = "product_image"
    item_image = "item_image"
    receipt = "receipt"
    proof_of_delivery = "proof_of_delivery"
    kyc_document = "kyc_document"
    voice_note = "voice_note"
    list_photo = "list_photo"
    chat_photo = "chat_photo"
    chat_voice = "chat_voice"
    selfie_live = "selfie_live"  # the agent's market check-in (M1)
    kyc_selfie = "kyc_selfie"  # the agent's sign-up selfie, compared with the NIN photo
    dispute_photo = "dispute_photo"  # the customer's camera photo of a problem (4B §3.9)


@dataclass(frozen=True)
class KindPolicy:
    delivery_type: DeliveryType
    resource_type: ResourceType
    folder: str  # under the environment prefix, e.g. runns/private/receipts


POLICIES: dict[MediaKind, KindPolicy] = {
    MediaKind.product_image: KindPolicy("upload", "image", "public/products"),
    MediaKind.item_image: KindPolicy("upload", "image", "public/items"),
    MediaKind.receipt: KindPolicy("authenticated", "image", "private/receipts"),
    MediaKind.proof_of_delivery: KindPolicy("authenticated", "image", "private/delivery"),
    MediaKind.kyc_document: KindPolicy("authenticated", "image", "private/kyc"),
    MediaKind.voice_note: KindPolicy("authenticated", "video", "private/voice"),
    MediaKind.list_photo: KindPolicy("authenticated", "image", "private/lists"),
    MediaKind.chat_photo: KindPolicy("authenticated", "image", "private/chat"),
    MediaKind.chat_voice: KindPolicy("authenticated", "video", "private/chat"),
    MediaKind.selfie_live: KindPolicy("authenticated", "image", "private/checkin"),
    MediaKind.kyc_selfie: KindPolicy("authenticated", "image", "private/kyc"),
    MediaKind.dispute_photo: KindPolicy("authenticated", "image", "private/disputes"),
}


@dataclass(frozen=True)
class StoredMedia:
    """Everything the database may keep about a stored file. Deliberately has no URL:
    URLs are built on demand (signed and short-lived for private media)."""

    kind: MediaKind
    public_id: str
    resource_type: ResourceType
    delivery_type: DeliveryType
    format: str
    bytes: int
    sha256: str
    version: int | None = None
    width: int | None = None
    height: int | None = None
    duration: float | None = None

    def to_record(self) -> dict[str, Any]:
        """Column values for a future `media` row."""
        record = asdict(self)
        record["kind"] = self.kind.value
        return record


class MediaStoreError(RuntimeError):
    """The media provider failed or is not configured."""


class MediaStore(Protocol):
    def upload(self, data: bytes, kind: MediaKind, *, declared_type: str | None = None) -> StoredMedia:
        """Validate and upload. Raises MediaRejected (validation) or MediaStoreError."""
        ...

    def url_for(self, media: StoredMedia, *, ttl_seconds: int | None = None) -> str:
        """A delivery URL: public for public kinds, signed and expiring for private ones."""
        ...

    def delete(self, media: StoredMedia) -> None: ...


_override: MediaStore | None = None


def use_media_store(store: MediaStore | None) -> None:
    """Swap the store (tests use an in-memory one); None restores the configured store."""
    global _override
    _override = store


def get_media_store() -> MediaStore:
    """The configured store. Raises MediaStoreError if Cloudinary is not configured."""
    if _override is not None:
        return _override
    from app.core.config import get_settings
    from app.media.cloudinary_store import CloudinaryMediaStore

    return CloudinaryMediaStore.from_settings(get_settings())
