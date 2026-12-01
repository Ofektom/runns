# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools==4.69.1", "resvg-py==0.5.0"]
# ///
"""Build the Runns icons from Gluten 700 glyph outlines (docs/wireframes/BRAND.md).

Icons never contain <text>: favicons and app icons cannot load web fonts, so every letter is
an SVG <path> traced from the font. PNGs are rasterised from those SVGs with resvg.

Run from the repo root:  uv run scripts/brand/build_icons.py
The outputs are committed; builds never run this script. Re-running it is deterministic.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import resvg_py
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parents[2]
FONT = Path(__file__).resolve().parent / "fonts" / "Gluten[slnt,wght].ttf"
WEB = ROOT / "web"

PRIMARY = "#075E54"
CREAM = "#FBF8F0"
ACCENT_ON_DARK = "#25D366"

# Letter, CSS rotate (deg, clockwise), CSS translateY (px at the 24px reference size).
# Same table as BRAND.md and web/components/brand/letters.ts.
LETTERS = [("r", -8, 1), ("u", 6, -2), ("n", -4, 2), ("n", 7, -1), ("s", -6, 1)]
ACCENT_INDEX = 3
LETTER_SPACING_EM = 0.03
REFERENCE_PX = 24

Matrix = tuple[float, float, float, float, float, float]  # SVG/fontTools affine (a, b, c, d, e, f)


def mul(m: Matrix, n: Matrix) -> Matrix:
    """m ∘ n: apply n first, then m."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + c * b2,
        b * a2 + d * b2,
        a * c2 + c * d2,
        b * c2 + d * d2,
        a * e2 + c * f2 + e,
        b * e2 + d * f2 + f,
    )


def translate(x: float, y: float) -> Matrix:
    return (1, 0, 0, 1, x, y)


def rotate(deg: float) -> Matrix:
    """Clockwise on screen (y down), like CSS and SVG rotate()."""
    t = math.radians(deg)
    return (math.cos(t), math.sin(t), -math.sin(t), math.cos(t), 0, 0)


def scale(sx: float, sy: float) -> Matrix:
    return (sx, 0, 0, sy, 0, 0)


@dataclass
class Shape:
    d: str
    fill: str
    bounds: tuple[float, float, float, float]  # xMin, yMin, xMax, yMax (screen coords)


class Glyphs:
    def __init__(self) -> None:
        font = TTFont(FONT)
        self.font = instantiateVariableFont(font, {"wght": 700, "slnt": 0})
        self.upm: int = self.font["head"].unitsPerEm
        self.glyph_set = self.font.getGlyphSet()
        self.cmap = self.font.getBestCmap()
        hhea = self.font["hhea"]
        # With line-height: 1 the CSS line box is 1em tall and centred on the content area,
        # so its centre sits at (ascender + descender) / 2 above the baseline.
        self.box_centre_y = (hhea.ascent + hhea.descent) / 2

    def name(self, ch: str) -> str:
        return self.cmap[ord(ch)]

    def advance(self, ch: str) -> float:
        return float(self.font["hmtx"][self.name(ch)][0])

    def shape(self, ch: str, matrix: Matrix, fill: str) -> Shape:
        """The glyph's outline with `matrix` (font units, y up → screen) baked into the path."""
        glyph = self.glyph_set[self.name(ch)]
        svg = SVGPathPen(self.glyph_set, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
        glyph.draw(TransformPen(svg, matrix))
        bounds = BoundsPen(self.glyph_set)
        glyph.draw(TransformPen(bounds, matrix))
        assert bounds.bounds is not None
        return Shape(svg.getCommands(), fill, bounds.bounds)


def wordmark(g: Glyphs, base: str, accent: str) -> list[Shape]:
    """The five letters laid out as the CSS wordmark does, at 1 unit = 1 font unit."""
    shapes: list[Shape] = []
    x = 0.0
    spacing = LETTER_SPACING_EM * g.upm
    for i, (ch, deg, ty_px) in enumerate(LETTERS):
        box_w = g.advance(ch) + spacing
        # Screen coords: baseline at y = 0, y grows downwards.
        cx, cy = x + box_w / 2, -g.box_centre_y
        ty = ty_px / REFERENCE_PX * g.upm
        # CSS `rotate(deg) translateY(ty)` about the box centre, applied to the glyph
        # placed at x on the baseline (font y-up flipped to screen y-down).
        m = translate(cx, cy)
        m = mul(m, rotate(deg))
        m = mul(m, translate(0, ty))
        m = mul(m, translate(-cx, -cy))
        m = mul(m, translate(x, 0))
        m = mul(m, scale(1, -1))
        shapes.append(g.shape(ch, m, accent if i == ACCENT_INDEX else base))
        x += box_w
    return shapes


def accent_n(g: Glyphs) -> list[Shape]:
    """The accent n alone, rotated 7deg about its own box centre."""
    ch = "n"
    cx, cy = g.advance(ch) / 2, -g.box_centre_y
    m = mul(translate(cx, cy), mul(rotate(7), mul(translate(-cx, -cy), scale(1, -1))))
    return [g.shape(ch, m, ACCENT_ON_DARK)]


def union(shapes: list[Shape]) -> tuple[float, float, float, float]:
    return (
        min(s.bounds[0] for s in shapes),
        min(s.bounds[1] for s in shapes),
        max(s.bounds[2] for s in shapes),
        max(s.bounds[3] for s in shapes),
    )


def place(shapes: list[Shape], edge: float, *, width: float | None = None, radius: float | None = None) -> str:
    """Scale and centre the shapes on an edge×edge canvas.

    width: the artwork's width as a fraction of the edge.
    radius: fit the artwork's bounding box inside a centred circle of this fraction of the edge.
    """
    x0, y0, x1, y1 = union(shapes)
    w, h = x1 - x0, y1 - y0
    if width is not None:
        k = width * edge / w
    else:
        assert radius is not None
        k = radius * edge / math.hypot(w / 2, h / 2)
    tx = edge / 2 - k * (x0 + w / 2)
    ty = edge / 2 - k * (y0 + h / 2)
    paths = "".join(f'<path fill="{s.fill}" d="{s.d}"/>' for s in shapes)
    return f'<g transform="matrix({k:.6f} 0 0 {k:.6f} {tx:.3f} {ty:.3f})">{paths}</g>'


def svg(edge: int, body: str, *, corner: float | None) -> str:
    rx = f' rx="{corner * edge:.2f}"' if corner else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {edge} {edge}" width="{edge}" height="{edge}">'
        f'<rect width="{edge}" height="{edge}"{rx} fill="{PRIMARY}"/>{body}</svg>\n'
    )


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data)
    else:
        path.write_bytes(data)
    print(f"wrote {path.relative_to(ROOT)}")


def png(svg_text: str, size: int) -> bytes:
    return bytes(resvg_py.svg_to_bytes(svg_string=svg_text, width=size, height=size, skip_system_fonts=True))


def main() -> None:
    g = Glyphs()
    dark = wordmark(g, CREAM, ACCENT_ON_DARK)
    edge = 512

    # App / PWA icon: rounded square, wordmark centred.
    app_icon = svg(edge, place(dark, edge, width=0.8), corner=0.22)
    write(WEB / "public/icons/icon.svg", app_icon)
    write(WEB / "public/icons/icon-192.png", png(app_icon, 192))
    write(WEB / "public/icons/icon-512.png", png(app_icon, 512))

    # Maskable: full bleed, artwork inside the 80% safe-zone circle (radius 0.4) with a margin.
    maskable = svg(edge, place(dark, edge, radius=0.37), corner=None)
    write(WEB / "public/icons/icon-maskable-512.png", png(maskable, 512))

    # Apple touch icon: full bleed; iOS rounds the corners itself.
    write(WEB / "app/apple-icon.png", png(svg(edge, place(dark, edge, width=0.78), corner=None), 180))

    # Favicon: the accent n alone on a rounded tile.
    favicon = svg(edge, place(accent_n(g), edge, width=0.62), corner=0.22)
    write(WEB / "app/icon.svg", favicon)
    write(WEB / "app/icon1.png", png(favicon, 32))
    write(WEB / "app/icon2.png", png(favicon, 16))

    # WhatsApp Business profile photo: full bleed, wordmark inside the circle crop with a margin.
    whatsapp = svg(640, place(dark, 640, radius=0.42), corner=None)
    write(ROOT / "docs/brand/whatsapp-profile.png", png(whatsapp, 640))


if __name__ == "__main__":
    main()
