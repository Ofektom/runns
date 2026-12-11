"""Reading list photos and files: downscaling, EXIF removal, HEIC and PDF, limits, the
vision read, contact lines dropped, low confidence, private storage and cost per read."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.price_index import invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.media import store as media_store
from app.parsing import images
from app.parsing import router as parsing_router
from app.parsing.llm import FakeParser
from tests.conftest import db_exec
from tests.fakes import FakeMediaStore

MAX_BYTES = 10 * 1024 * 1024


def _jpeg(width: int, height: int, *, gps: bool = False, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (width, height), "white")
    exif = Image.Exif()
    if gps:
        exif[0x8825] = {2: (5.0, 2.0, 0.0), 4: (7.0, 55.0, 0.0)}  # GPSInfo: lat/lng
    if orientation:
        exif[0x0112] = orientation
    out = io.BytesIO()
    img.save(out, "JPEG", exif=exif.tobytes())
    return out.getvalue()


def _norm(data: bytes, **kw: int) -> tuple[str, list[images.Page]]:
    return images.normalise_sync(
        data,
        max_bytes=kw.get("max_bytes", MAX_BYTES),
        max_edge=kw.get("max_edge", 1568),
        max_pages=kw.get("max_pages", 3),
    )


def test_big_photo_is_downscaled_to_1568_and_loses_its_gps() -> None:
    kind, [page] = _norm(_jpeg(4000, 3000, gps=True))
    assert kind == "jpeg"
    assert (page.width, page.height) == (1568, 1176)
    out = Image.open(io.BytesIO(page.jpeg))
    assert out.format == "JPEG"
    assert not out.getexif()  # no GPS, no metadata at all


def test_rotation_from_exif_is_applied_before_dropping_it() -> None:
    _, [page] = _norm(_jpeg(400, 200, orientation=6))  # "rotate 90°"
    assert (page.width, page.height) == (200, 400)


def test_png_with_transparency_becomes_a_white_jpeg() -> None:
    img = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    out = io.BytesIO()
    img.save(out, "PNG")
    kind, [page] = _norm(out.getvalue())
    assert kind == "png"
    assert Image.open(io.BytesIO(page.jpeg)).getpixel((10, 10)) == (255, 255, 255)


def test_heic_is_converted() -> None:
    pillow_heif = pytest.importorskip("pillow_heif")
    heif = pillow_heif.from_pillow(Image.new("RGB", (2000, 1000), "white"))
    out = io.BytesIO()
    heif.save(out, quality=50)
    kind, [page] = _norm(out.getvalue())
    assert kind == "heic"
    assert page.width == 1568
    assert page.jpeg[:3] == b"\xff\xd8\xff"


def test_pdf_reads_only_the_first_three_pages() -> None:
    pages = [Image.new("RGB", (1240, 1754), "white") for _ in range(5)]
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:])
    kind, read = _norm(out.getvalue())
    assert kind == "pdf"
    assert len(read) == 3
    assert all(max(p.width, p.height) <= 1568 for p in read)


def test_limits_and_unsupported_files(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(images.ImageRejected) as err:
        _norm(b"\xff\xd8\xff" + b"0" * 2_000, max_bytes=1_000)
    assert err.value.code == "too_large"
    with pytest.raises(images.ImageRejected) as err:
        _norm(b"GIF89a" + b"0" * 100)
    assert err.value.code == "unsupported"
    with pytest.raises(images.ImageRejected) as err:
        _norm(b"\xff\xd8\xff\xe0" + b"broken" * 20)
    assert err.value.code == "unreadable"
    monkeypatch.setattr(images, "MAX_PIXELS", 1_000_000)
    with pytest.raises(images.ImageRejected) as err:
        _norm(_jpeg(1200, 1000))
    assert err.value.code == "too_many_pixels"


# ---- the endpoint ----


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
def media() -> Iterator[FakeMediaStore]:
    fake = FakeMediaStore()
    media_store.use_media_store(fake)
    yield fake
    media_store.use_media_store(None)


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> FakeParser:
    fake = FakeParser(
        provider="groq", read_lines=("Market list", "Garri 2 paint", "Ugwu - 1000", "Tomatoes 2k", "0803 123 4567")
    )
    monkeypatch.setattr(parsing_router, "parser_from_settings", lambda settings: fake)
    return fake


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver") as c:
        yield c


async def test_photo_list_is_stored_privately_read_matched_and_costed(
    web: httpx.AsyncClient, media: FakeMediaStore, reader: FakeParser
) -> None:
    r = await web.post("/v1/parse/image", params={"lat": 5.0377, "lng": 7.9128}, content=_jpeg(3000, 4000, gps=True))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["source"], body["pages"]) == ("photo", 1)
    lines = [row["line"] for row in body["rows"]]
    assert "0803 123 4567" not in " ".join(lines)  # phone numbers never become items
    assert [row["slug"] for row in body["rows"] if row["matched"]][:2] == ["garri-white", "ugwu"]
    (stored,) = media.uploads
    assert (stored.kind.value, stored.delivery_type, stored.format) == ("list_photo", "authenticated", "jpg")
    assert reader.pages_read == [1]
    ((purpose, tokens_in, cost),) = db_exec("SELECT purpose, input_tokens, cost_kobo FROM ai_usage")
    assert (purpose, tokens_in) == ("vision", 2_500)
    assert cost == 0  # free tier; the price arithmetic is tested in tests/parsing/test_parsing.py


async def test_pdf_list_reads_three_pages(web: httpx.AsyncClient, media: FakeMediaStore, reader: FakeParser) -> None:
    pages = [Image.new("RGB", (600, 800), "white") for _ in range(4)]
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:])
    r = await web.post("/v1/parse/image", content=out.getvalue())
    assert r.status_code == 200, r.text
    assert (r.json()["source"], r.json()["pages"]) == ("pdf", 3)
    assert reader.pages_read == [3]
    assert len(media.uploads) == 3


async def test_unclear_photo_asks_to_retake_or_type(
    web: httpx.AsyncClient, media: FakeMediaStore, reader: FakeParser
) -> None:
    reader.read_confidence = 0.4
    r = await web.post("/v1/parse/image", content=_jpeg(800, 600))
    assert r.status_code == 422
    assert (r.json()["title"], r.json()["reason"]) == ("We couldn't read this clearly", "unclear")
    reader.read_confidence = 0.95
    reader.read_lines = ("0803 123 4567",)  # nothing but a phone number
    assert (await web.post("/v1/parse/image", content=_jpeg(800, 600))).json()["reason"] == "unclear"


async def test_wrong_files_are_refused(web: httpx.AsyncClient, media: FakeMediaStore, reader: FakeParser) -> None:
    r = await web.post("/v1/parse/image", content=b"GIF89a" + b"0" * 100)
    assert (r.status_code, r.json()["reason"]) == (415, "unsupported")
    assert media.uploads == []
    assert reader.pages_read == []


async def test_photo_reading_is_off_without_a_parser(web: httpx.AsyncClient) -> None:
    r = await web.post("/v1/parse/image", content=_jpeg(100, 100))
    assert r.status_code == 503
