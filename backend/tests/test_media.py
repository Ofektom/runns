"""MediaStore: validation, Cloudinary uploads (client mocked), signed URLs, remote ingest.

No network: cloudinary.uploader.upload/destroy are replaced by fakes, URL signing is pure,
and remote downloads go through respx.
"""

from __future__ import annotations

import time
from dataclasses import fields
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from pydantic import ValidationError

from app.core.config import Settings
from app.media.cloudinary_store import CloudinaryCredentials, CloudinaryMediaStore, credentials_from
from app.media.ingest import ingest_remote
from app.media.store import POLICIES, MediaKind, MediaStoreError, StoredMedia
from app.media.validation import MediaRejected, sniff, validate_media

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 100
OPUS = b"OggS\x00\x02" + b"\x00" * 22 + b"OpusHead" + b"\x00" * 100
VORBIS = b"OggS\x00\x02" + b"\x00" * 22 + b"\x01vorbis" + b"\x00" * 100
GIF = b"GIF89a" + b"\x00" * 100
PDF = b"%PDF-1.7" + b"\x00" * 100
MB = 1024 * 1024

CREDS = CloudinaryCredentials("runns-test", "1234567890", "test-secret")


class FakeUploader:
    """Stands in for cloudinary.uploader; records every call."""

    def __init__(self) -> None:
        self.uploads: list[dict[str, Any]] = []
        self.destroyed: list[dict[str, Any]] = []

    def upload(self, file: Any, **options: Any) -> dict[str, Any]:
        assert not isinstance(file, str), "the SDK must never get a str (it treats it as a path or URL)"
        data = file.read()
        self.uploads.append({"data": data, **options})
        result: dict[str, Any] = {
            "public_id": f"{options['folder']}/{options['public_id']}",
            "resource_type": options["resource_type"],
            "type": options["type"],
            "format": options["filename"].rsplit(".", 1)[1],
            "bytes": len(data),
            "version": 1700000000,
        }
        if options["resource_type"] == "video":
            result["duration"] = 4.2
        else:
            result.update(width=640, height=480)
        return result

    def destroy(self, public_id: str, **options: Any) -> dict[str, str]:
        self.destroyed.append({"public_id": public_id, **options})
        return {"result": "ok"}


@pytest.fixture
def uploader(monkeypatch: pytest.MonkeyPatch) -> FakeUploader:
    import cloudinary.uploader

    fake = FakeUploader()
    monkeypatch.setattr(cloudinary.uploader, "upload", fake.upload)
    monkeypatch.setattr(cloudinary.uploader, "destroy", fake.destroy)
    return fake


@pytest.fixture
def store() -> CloudinaryMediaStore:
    return CloudinaryMediaStore(CREDS, folder="runns/test", max_bytes=10 * MB, ttl_seconds=300)


# --- validation -----------------------------------------------------------------------


@pytest.mark.parametrize(("data", "fmt"), [(JPEG, "jpg"), (PNG, "png"), (WEBP, "webp"), (OPUS, "ogg")])
def test_sniff_accepted_formats(data: bytes, fmt: str) -> None:
    found = sniff(data)
    assert found is not None
    assert found.format == fmt


@pytest.mark.parametrize("data", [GIF, PDF, VORBIS, b"<svg xmlns='http://www.w3.org/2000/svg'/>"])
def test_unsupported_content_is_rejected(data: bytes) -> None:
    with pytest.raises(MediaRejected, match="unsupported"):
        validate_media(data, MediaKind.receipt, 10 * MB)


def test_size_limit_is_10_mb_by_default() -> None:
    assert Settings().media_max_bytes == 10 * MB
    validate_media(JPEG + b"\x00" * (10 * MB - len(JPEG)), MediaKind.receipt, 10 * MB)
    with pytest.raises(MediaRejected, match="limit"):
        validate_media(JPEG + b"\x00" * (10 * MB), MediaKind.receipt, 10 * MB)
    with pytest.raises(MediaRejected, match="empty"):
        validate_media(b"", MediaKind.receipt, 10 * MB)


def test_kind_must_match_content() -> None:
    with pytest.raises(MediaRejected, match="voice note"):
        validate_media(JPEG, MediaKind.voice_note, 10 * MB)
    with pytest.raises(MediaRejected, match="image"):
        validate_media(OPUS, MediaKind.proof_of_delivery, 10 * MB)


def test_declared_type_is_cross_checked_not_trusted() -> None:
    assert validate_media(OPUS, MediaKind.voice_note, 10 * MB, "audio/ogg; codecs=opus").format == "ogg"
    with pytest.raises(MediaRejected, match="does not match"):
        validate_media(PNG, MediaKind.receipt, 10 * MB, "image/jpeg")


# --- policies and records ---------------------------------------------------------------


def test_private_kinds_are_authenticated_and_public_kinds_are_not() -> None:
    private = {
        MediaKind.receipt,
        MediaKind.proof_of_delivery,
        MediaKind.kyc_document,
        MediaKind.kyc_selfie,
        MediaKind.voice_note,
        MediaKind.list_photo,
        MediaKind.chat_photo,
        MediaKind.chat_voice,
        MediaKind.selfie_live,
        MediaKind.dispute_photo,  # 4B Part C: evidence, private like receipts
    }
    for kind, policy in POLICIES.items():
        assert policy.delivery_type == ("authenticated" if kind in private else "upload"), kind
    assert POLICIES[MediaKind.voice_note].resource_type == "video"  # how Cloudinary stores audio


def test_stored_media_has_no_url() -> None:
    names = {f.name for f in fields(StoredMedia)}
    assert not {n for n in names if "url" in n}
    assert {"public_id", "resource_type", "delivery_type", "format", "bytes"} <= names


# --- Cloudinary uploads -------------------------------------------------------------------


@pytest.mark.parametrize("kind", [MediaKind.receipt, MediaKind.proof_of_delivery, MediaKind.kyc_document])
def test_private_images_upload_as_authenticated(
    store: CloudinaryMediaStore, uploader: FakeUploader, kind: MediaKind
) -> None:
    media = store.upload(JPEG, kind, declared_type="image/jpeg")
    call = uploader.uploads[-1]
    assert call["type"] == "authenticated"
    assert call["resource_type"] == "image"
    assert call["overwrite"] is False
    assert call["folder"].startswith("runns/test/private/")
    assert call["api_secret"] == "test-secret"  # signed server-side upload
    assert "upload_preset" not in call  # never an unsigned preset
    assert call["data"] == JPEG
    assert media.delivery_type == "authenticated"
    assert media.public_id.startswith("runns/test/private/")
    assert media.width == 640
    assert len(media.sha256) == 64


def test_voice_note_uploads_as_video_resource(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    media = store.upload(OPUS, MediaKind.voice_note, declared_type="audio/ogg")
    assert uploader.uploads[-1]["resource_type"] == "video"
    assert uploader.uploads[-1]["type"] == "authenticated"
    assert media.resource_type == "video"
    assert media.duration == 4.2


def test_public_item_image(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    media = store.upload(WEBP, MediaKind.item_image)
    assert uploader.uploads[-1]["type"] == "upload"
    assert media.delivery_type == "upload"


def test_rejected_files_never_reach_cloudinary(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    with pytest.raises(MediaRejected):
        store.upload(GIF, MediaKind.item_image)
    with pytest.raises(MediaRejected):
        store.upload(JPEG + b"\x00" * (10 * MB), MediaKind.receipt)
    assert uploader.uploads == []


def test_upload_errors_become_media_store_errors(store: CloudinaryMediaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    import cloudinary.exceptions
    import cloudinary.uploader

    def failing(*_: Any, **__: Any) -> None:
        raise cloudinary.exceptions.Error("Invalid Signature")

    monkeypatch.setattr(cloudinary.uploader, "upload", failing)
    with pytest.raises(MediaStoreError, match="upload failed"):
        store.upload(JPEG, MediaKind.receipt)


def test_unexpected_delivery_type_is_refused(store: CloudinaryMediaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    import cloudinary.uploader

    monkeypatch.setattr(
        cloudinary.uploader,
        "upload",
        lambda *_a, **o: {"public_id": "x", "resource_type": "image", "type": "upload", "format": "jpg"},
    )
    with pytest.raises(MediaStoreError, match="expected image/authenticated"):
        store.upload(JPEG, MediaKind.receipt)


def test_delete_targets_the_right_resource(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    media = store.upload(OPUS, MediaKind.voice_note)
    store.delete(media)
    assert uploader.destroyed[-1]["public_id"] == media.public_id
    assert uploader.destroyed[-1]["resource_type"] == "video"
    assert uploader.destroyed[-1]["type"] == "authenticated"


# --- URLs ---------------------------------------------------------------------------------


def _private(fmt: str = "jpg") -> StoredMedia:
    return StoredMedia(
        MediaKind.receipt, "runns/test/private/receipts/abc", "image", "authenticated", fmt, 10, "0" * 64
    )


def test_private_media_gets_a_signed_url_that_expires(store: CloudinaryMediaStore) -> None:
    before = int(time.time())
    url = store.url_for(_private())
    query = parse_qs(urlsplit(url).query)
    expires_at = int(query["expires_at"][0])
    assert before + 300 <= expires_at <= int(time.time()) + 300
    assert query["type"] == ["authenticated"]
    assert query["signature"]
    assert "test-secret" not in url


def test_signed_url_lifetime_is_capped_at_15_minutes(store: CloudinaryMediaStore) -> None:
    url = store.url_for(_private(), ttl_seconds=900)
    assert int(parse_qs(urlsplit(url).query)["expires_at"][0]) <= int(time.time()) + 900
    with pytest.raises(ValueError, match="900"):
        store.url_for(_private(), ttl_seconds=901)
    with pytest.raises(ValidationError, match="MEDIA_SIGNED_URL_TTL_SECONDS"):
        Settings(media_signed_url_ttl_seconds=901)


def test_public_media_gets_a_plain_delivery_url(store: CloudinaryMediaStore) -> None:
    media = StoredMedia(MediaKind.item_image, "runns/test/public/items/abc", "image", "upload", "webp", 10, "0" * 64, 1)
    url = store.url_for(media)
    assert url.startswith("https://res.cloudinary.com/runns-test/image/upload/")
    assert "expires_at" not in url


# --- configuration -----------------------------------------------------------------------


def test_credentials_from_url_or_parts() -> None:
    from_url = credentials_from(Settings(cloudinary_url="cloudinary://key:sec%2Fret@cloud"))
    assert from_url == CloudinaryCredentials("cloud", "key", "sec/ret")
    from_parts = credentials_from(
        Settings(cloudinary_cloud_name="cloud", cloudinary_api_key="key", cloudinary_api_secret="secret")
    )
    assert from_parts == CloudinaryCredentials("cloud", "key", "secret")
    assert credentials_from(Settings()) is None
    assert credentials_from(Settings(cloudinary_url="", cloudinary_api_secret="")) is None  # blank = unset
    with pytest.raises(MediaStoreError, match="cloudinary://"):
        credentials_from(Settings(cloudinary_url="https://example.com"))


def test_missing_configuration_is_a_clear_error() -> None:
    with pytest.raises(MediaStoreError, match="not configured"):
        CloudinaryMediaStore.from_settings(Settings())


# --- remote ingest (WhatsApp media) -----------------------------------------------------


@respx.mock
async def test_ingest_downloads_with_headers_and_uploads(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    route = respx.get("https://lookaside.example.net/media/1").mock(
        return_value=httpx.Response(200, content=OPUS, headers={"content-type": "audio/ogg; codecs=opus"})
    )
    media = await ingest_remote(
        "https://lookaside.example.net/media/1",
        MediaKind.voice_note,
        store=store,
        max_bytes=10 * MB,
        headers={"Authorization": "Bearer wa-token"},
    )
    assert route.calls.last.request.headers["authorization"] == "Bearer wa-token"
    assert media.resource_type == "video"
    assert uploader.uploads[-1]["data"] == OPUS


@respx.mock
async def test_ingest_refuses_declared_oversize_without_reading(
    store: CloudinaryMediaStore, uploader: FakeUploader
) -> None:
    respx.get("https://lookaside.example.net/big").mock(
        return_value=httpx.Response(200, content=JPEG, headers={"content-length": str(11 * MB)})
    )
    with pytest.raises(MediaRejected, match="limit"):
        await ingest_remote("https://lookaside.example.net/big", MediaKind.receipt, store=store, max_bytes=10 * MB)
    assert uploader.uploads == []


@respx.mock
async def test_ingest_stops_streaming_past_the_cap(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    def chunks() -> Any:
        yield JPEG
        for _ in range(20):
            yield b"\x00" * 64 * 1024

    respx.get("https://lookaside.example.net/stream").mock(
        return_value=httpx.Response(200, stream=httpx.ByteStream(b"".join(chunks())))
    )
    with pytest.raises(MediaRejected, match="limit"):
        await ingest_remote(
            "https://lookaside.example.net/stream", MediaKind.receipt, store=store, max_bytes=512 * 1024
        )
    assert uploader.uploads == []


async def test_ingest_requires_https(store: CloudinaryMediaStore) -> None:
    with pytest.raises(MediaRejected, match="https"):
        await ingest_remote("http://insecure.example.net/x", MediaKind.receipt, store=store, max_bytes=MB)


@respx.mock
async def test_plain_http_only_for_localhost_and_only_when_allowed() -> None:
    from app.media.ingest import download_capped

    respx.get("http://localhost:8099/media/1").mock(return_value=httpx.Response(200, content=b"OggS"))
    async with httpx.AsyncClient() as client:
        assert (await download_capped(client, "http://localhost:8099/media/1", MB, allow_local_http=True))[0] == b"OggS"
        with pytest.raises(MediaRejected, match="https"):
            await download_capped(client, "http://localhost:8099/media/1", MB)
        with pytest.raises(MediaRejected, match="https"):
            await download_capped(client, "http://insecure.example.net/x", MB, allow_local_http=True)


@respx.mock
async def test_ingest_download_failure_is_a_store_error(store: CloudinaryMediaStore) -> None:
    respx.get("https://lookaside.example.net/gone").mock(return_value=httpx.Response(404))
    with pytest.raises(MediaStoreError, match="download failed"):
        await ingest_remote("https://lookaside.example.net/gone", MediaKind.receipt, store=store, max_bytes=MB)


def test_record_round_trip_keeps_only_ids_and_metadata(store: CloudinaryMediaStore, uploader: FakeUploader) -> None:
    record = store.upload(PNG, MediaKind.kyc_document).to_record()
    assert record["kind"] == "kyc_document"
    assert not any(isinstance(v, str) and v.startswith("http") for v in record.values())
