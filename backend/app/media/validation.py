"""Checks every file passes before it is uploaded: size cap and content sniffing.

The declared content type (from WhatsApp or a form) is only cross-checked; the bytes
decide. Accepted: JPEG, PNG, WebP images, and Ogg/Opus audio for voice notes.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.media.store import POLICIES, MediaKind

IMAGE_FORMATS = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
AUDIO_FORMATS = {"ogg": "audio/ogg"}  # Opus in an Ogg container (WhatsApp voice notes)

# Declared types we accept as consistent with each sniffed format.
_DECLARED_ALIASES = {
    "jpg": {"image/jpeg", "image/jpg", "image/pjpeg"},
    "png": {"image/png"},
    "webp": {"image/webp"},
    "ogg": {"audio/ogg", "audio/opus", "application/ogg"},
}


class MediaRejected(ValueError):
    """The file is not accepted (too big, wrong type, or wrong kind)."""


@dataclass(frozen=True)
class Sniffed:
    format: str  # jpg | png | webp | ogg
    mime: str


def sniff(data: bytes) -> Sniffed | None:
    if data[:3] == b"\xff\xd8\xff":
        return Sniffed("jpg", IMAGE_FORMATS["jpg"])
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return Sniffed("png", IMAGE_FORMATS["png"])
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return Sniffed("webp", IMAGE_FORMATS["webp"])
    # Ogg page with an Opus identification header in the first page.
    if data[:4] == b"OggS" and b"OpusHead" in data[:512]:
        return Sniffed("ogg", AUDIO_FORMATS["ogg"])
    return None


def validate_media(data: bytes, kind: MediaKind, max_bytes: int, declared_type: str | None = None) -> Sniffed:
    """Return the sniffed format, or raise MediaRejected with a reason safe to log."""
    size = len(data)
    if size == 0:
        raise MediaRejected("empty file")
    if size > max_bytes:
        raise MediaRejected(f"file is {size} bytes; the limit is {max_bytes}")

    found = sniff(data)
    if found is None:
        raise MediaRejected("unsupported content: only JPEG, PNG, WebP images or Ogg/Opus voice notes")

    wants_audio = POLICIES[kind].resource_type == "video"
    if wants_audio and found.format not in AUDIO_FORMATS:
        raise MediaRejected("a voice note must be Ogg/Opus audio")
    if not wants_audio and found.format not in IMAGE_FORMATS:
        raise MediaRejected(f"{kind.value} must be a JPEG, PNG or WebP image")

    if declared_type:
        declared = declared_type.split(";", 1)[0].strip().lower()
        if declared not in _DECLARED_ALIASES[found.format]:
            raise MediaRejected(f"declared type {declared} does not match the file content ({found.mime})")
    return found
