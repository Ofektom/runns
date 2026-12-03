"""Photos and files of shopping lists, made safe and small before anyone reads them.

Accepts JPEG, PNG, WebP, HEIC/HEIF and PDF (sniffed by content, never by name). HEIC is
converted and PDF pages are rendered (first `parse.pdf_max_pages`, 150 dpi), so only JPEG
pages are ever stored (CLAUDE.md rule 10's image types). EXIF is applied for rotation and
then dropped (phones put GPS in it). Every page is downscaled to `parse.image_max_edge_px`
on its long edge. Images over MAX_PIXELS are refused before decoding (512 MB host).
"""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image as PilImage

MAX_PIXELS = 40_000_000
PDF_DPI = 150
JPEG_QUALITY = 82

# One heavy decode at a time on the small host.
_decode_lock = asyncio.Lock()


class ImageRejected(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # unsupported | too_large | too_many_pixels | unreadable


@dataclass(frozen=True)
class Page:
    jpeg: bytes
    width: int
    height: int


def sniff_list_file(data: bytes) -> str | None:
    """jpeg | png | webp | heic | pdf, or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:5] == b"%PDF-":
        return "pdf"
    if (
        len(data) >= 12
        and data[4:8] == b"ftyp"
        and data[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1")
    ):
        return "heic"
    return None


def _downscale(img: PilImage, max_edge: int) -> Page:
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(img) or img
    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, "white")
        rgba = img.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    elif img.mode == "L":
        img = img.convert("RGB")
    img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)  # no exif= : metadata is dropped
    return Page(out.getvalue(), img.width, img.height)


def _image_pages(data: bytes, kind: str, max_edge: int) -> list[Page]:
    from PIL import Image

    if kind == "heic":
        from pillow_heif import register_heif_opener

        register_heif_opener()
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.width * img.height > MAX_PIXELS:
                raise ImageRejected("too_many_pixels", "that picture is too large to read")
            img.load()
            return [_downscale(img, max_edge)]
    except ImageRejected:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageRejected("too_many_pixels", "that picture is too large to read") from None
    except Exception as exc:  # corrupt or truncated files
        raise ImageRejected("unreadable", "we couldn't open that picture") from exc


def _pdf_pages(data: bytes, max_pages: int, max_edge: int) -> list[Page]:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:
        raise ImageRejected("unreadable", "we couldn't open that PDF") from exc
    pages: list[Page] = []
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            width, height = page.get_size()  # points
            scale = PDF_DPI / 72
            if width * height * scale * scale > MAX_PIXELS:
                scale = (MAX_PIXELS / (width * height)) ** 0.5
            bitmap = page.render(scale=scale)
            pages.append(_downscale(bitmap.to_pil(), max_edge))
            page.close()
    finally:
        pdf.close()
    if not pages:
        raise ImageRejected("unreadable", "that PDF has no pages")
    return pages


def normalise_sync(data: bytes, *, max_bytes: int, max_edge: int, max_pages: int) -> tuple[str, list[Page]]:
    if len(data) > max_bytes:
        raise ImageRejected("too_large", "send a file under 10 MB")
    kind = sniff_list_file(data)
    if kind is None:
        raise ImageRejected("unsupported", "send a photo (JPEG, PNG, WebP or HEIC) or a PDF")
    if kind == "pdf":
        return kind, _pdf_pages(data, max_pages, max_edge)
    return kind, _image_pages(data, kind, max_edge)


async def normalise(data: bytes, *, max_bytes: int, max_edge: int, max_pages: int) -> tuple[str, list[Page]]:
    async with _decode_lock:
        return await asyncio.to_thread(
            normalise_sync, data, max_bytes=max_bytes, max_edge=max_edge, max_pages=max_pages
        )
