"""Rules-first list parsing: no network, no cost. Lines the rules can't resolve go to the
LLM (only those lines), and anything still unresolved becomes "not priced".

Handles what Uyo lists look like: one item per line or comma-separated, bullets and
emojis, naira written as ₦1,000 / N1000 / #1000 / 1000naira / 1k, quantities and units
before or after the name ("2 custard garri", "garri 10 cups", "crayfish x2"), and local
names through the price-index aliases. Units are the city's market words: a line is priced in
the unit it names when the item is sold that way there, never converted from another unit.
A bare amount of ₦100 or more is a spend cap (Type A); a small bare number is a quantity (Type B).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Literal

from app.catalog.price_import import normalize
from app.catalog.price_index import UYO, PriceIndex

MAX_LINES = 60
MAX_LINE_CHARS = 160
MIN_CAP_NAIRA = 100  # a bare number at or above this is money, below it a quantity

Source = Literal["rules", "llm", "none"]

# Units people write anywhere, on top of the city's own unit words from the index (plurals are
# handled below). A unit the item isn't sold in is kept as written and needs a spend cap.
COMMON_UNITS = frozenset(
    {
        "custard", "custard bucket", "half custard", "paint", "paint rubber", "paint bucket", "bucket", "rubber",
        "mudu", "madu", "cup", "cups", "milk cup", "derica", "congo", "bunch", "bundle", "heap", "tuber", "piece",
        "pcs", "pc", "wrap", "kg", "kilo", "litre", "liter", "ltr", "l", "bottle", "pack", "packet", "sachet",
        "crate", "tin", "bag", "basin", "ball", "portion",
    }
)  # fmt: skip
FILLER = frozenset({"of", "for", "worth", "pls", "please", "abeg", "x", "and", "buy", "get", "me", "some", "naira"})
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "half": 0.5, "a": 1, "an": 1}
# Spoken amounts in voice transcripts: "two thousand five hundred" is ₦2,500.
_UNITS_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "a": 1,
}  # fmt: skip
_SCALES = {"hundred": 100, "thousand": 1000}

_BULLET = re.compile(r"^\s*(?:[-*•·+>]+|\d{1,2}[.)]|\(\d{1,2}\))\s*")
_MONEY = re.compile(
    r"(?:₦|\bngn\s*|\bn(?=\d)|#)\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\b"  # ₦1,000  N1000  #1000  ₦1.5k
    r"|\b(\d[\d,]*(?:\.\d+)?)\s*(k|naira|nair)\b",  # 1k  1000naira  1000 naira
    re.IGNORECASE,
)
_TIMES = re.compile(r"(?:\bx\s*(\d+(?:\.\d+)?)\b|\b(\d+(?:\.\d+)?)\s*x\b|\*\s*(\d+(?:\.\d+)?)\b)", re.IGNORECASE)
_FRACTION = re.compile(r"\b(\d+)\s*/\s*(\d+)\b")
_NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?![\w.])")
_GLUED_UNIT = re.compile(r"(\d)([a-z]{2,})\b")
_PHONE = re.compile(r"(?:\+?234[\s-]?|0)[789][01]\d[\s-]?\d{3}[\s-]?\d{4}|\b\d{7,}\b")
_SPLIT_COMMA = re.compile(r"[;\n]|,(?!\d{3}\b)")


@dataclass(frozen=True)
class ParsedRow:
    """One line of a customer's list, resolved or not. Maps onto the market `ItemRequest`."""

    line: str  # the original text of the line
    name: str  # catalog name when matched, else the cleaned text
    item_id: uuid.UUID | None = None
    quantity_milli: int | None = None
    unit: str | None = None
    cap_kobo: int | None = None
    source: Source = "none"
    score: float = 0.0
    # Why a recognised item is still not priced ("unit_mismatch": "rice 2 mudu" where Uyo sells
    # rice by the cup). Such lines keep their quantity and unit and need a spend cap, not an LLM call.
    reason: str | None = None

    @property
    def resolved(self) -> bool:
        return self.item_id is not None

    def to_item_request(self) -> dict[str, object]:
        # An unmatched line is shown by its cleaned name ("stockfish head", not "stockfish head 2500").
        return {
            "text": (self.line if self.resolved else self.name or self.line)[:MAX_LINE_CHARS],
            "item_id": str(self.item_id) if self.item_id else None,
            "quantity_milli": None if self.cap_kobo else self.quantity_milli,
            "unit": self.unit,
            "cap_kobo": self.cap_kobo,
        }


def mask_phone_numbers(text: str) -> str:
    return _PHONE.sub("[number]", text)


def _strip_symbols(text: str) -> str:
    """Drop emojis and pictographs but keep ₦, # and ordinary punctuation."""
    kept = []
    for ch in text:
        if ch in "₦#":
            kept.append(ch)
            continue
        category = unicodedata.category(ch)
        kept.append(" " if category.startswith("S") or category in ("Co", "Cn") else ch)
    return "".join(kept)


def split_lines(text: str) -> list[str]:
    """Lines and comma/semicolon-separated entries, bullets removed, empties dropped."""
    out: list[str] = []
    for raw in _SPLIT_COMMA.split(text.replace("\r", "\n")):
        line = _BULLET.sub("", raw).strip(" \t.-:")
        if line:
            out.append(line[:MAX_LINE_CHARS])
        if len(out) >= MAX_LINES:
            break
    return out


def _naira_to_kobo(number: str, thousands: bool) -> int | None:
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    if thousands:
        value *= 1000
    return round(value * 100) if value > 0 else None


@dataclass
class _Pieces:
    text: str
    cap_kobo: int | None = None
    quantity: float | None = None
    unit: str | None = None


def _spoken_amount(words: list[str]) -> tuple[int, int, int] | None:
    """Find a spoken amount with "hundred" or "thousand": (start, end, naira) or None."""
    for start in range(len(words)):
        total = current = 0
        end = start
        seen_scale = False
        while end < len(words):
            word = words[end]
            if word in _UNITS_WORDS:
                current += _UNITS_WORDS[word]
            elif word in _SCALES:
                current = max(current, 1) * _SCALES[word]
                if _SCALES[word] == 1000:
                    total, current = total + current, 0
                seen_scale = True
            elif word == "and" and seen_scale:
                pass
            else:
                break
            end += 1
        if seen_scale and total + current >= MIN_CAP_NAIRA:
            return start, end, total + current
    return None


def _extract(line: str, unit_words: frozenset[str]) -> _Pieces:
    text = mask_phone_numbers(_strip_symbols(line)).lower()
    pieces = _Pieces(text=text)

    words = text.split()
    spoken = _spoken_amount(words)
    if spoken:
        start, end, naira = spoken
        pieces.cap_kobo = naira * 100
        text = " ".join(words[:start] + words[end:])

    money = _MONEY.search(text) if pieces.cap_kobo is None else None
    if money:
        number = money.group(1) or money.group(3)
        suffix = (money.group(2) or money.group(4) or "").lower()
        pieces.cap_kobo = _naira_to_kobo(number, suffix == "k")
        text = text[: money.start()] + " " + text[money.end() :]

    text = _GLUED_UNIT.sub(r"\1 \2", text)  # "2kg" -> "2 kg" (money like "1k" is already out)
    times = _TIMES.search(text)
    if times:
        pieces.quantity = float(next(g for g in times.groups() if g))
        text = text[: times.start()] + " " + text[times.end() :]

    fraction = _FRACTION.search(text)
    if fraction and pieces.quantity is None and int(fraction.group(2)) > 0:
        pieces.quantity = int(fraction.group(1)) / int(fraction.group(2))
        text = text[: fraction.start()] + " " + text[fraction.end() :]

    for number in _NUMBER.finditer(text):
        value = float(number.group(1).replace(",", ""))
        if pieces.cap_kobo is None and value >= MIN_CAP_NAIRA:
            pieces.cap_kobo = round(value * 100)
        elif pieces.quantity is None and 0 < value < MIN_CAP_NAIRA:
            pieces.quantity = value
        else:
            continue
        text = text[: number.start()] + " " * (number.end() - number.start()) + text[number.end() :]

    words = normalize(text).split()
    # Units: the longest unit phrase first ("paint rubber" before "paint").
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            phrase = " ".join(words[i : i + size])
            singular = " ".join(w[:-1] if w.endswith("s") and len(w) > 2 else w for w in phrase.split())
            unit = phrase if phrase in unit_words else singular if singular in unit_words else None
            if unit is not None and pieces.unit is None and len(words) > size:
                pieces.unit = unit
                words = words[:i] + words[i + size :]
                break
    if pieces.quantity is None and len(words) > 1:
        for i, word in enumerate(words):
            if word in WORD_NUMBERS and (i == 0 or word not in ("a", "an")):
                pieces.quantity = float(WORD_NUMBERS[word])
                words = words[:i] + words[i + 1 :]
                break
    pieces.text = " ".join(w for w in words if w not in FILLER)
    return pieces


class RulesParser:
    def __init__(self, index: PriceIndex, threshold: float, city: str = UYO) -> None:
        self.index = index
        self.threshold = threshold
        self.city = city
        self.unit_words = frozenset(COMMON_UNITS | index.unit_words.get(city, set()))

    def parse_line(self, line: str) -> ParsedRow:
        pieces = _extract(line, self.unit_words)
        quantity_milli = round(pieces.quantity * 1000) if pieces.quantity else None
        match = self.index.match(pieces.text, self.threshold) if pieces.text else None
        if match is not None and len(set(pieces.text.split()) - set(match.matched.split())) > 1:
            match = None  # "small fish for pepper soup" is not pepper: let the LLM decide
        if match is None:
            return ParsedRow(
                line=line,
                name=pieces.text or line.strip(),
                quantity_milli=quantity_milli,
                unit=pieces.unit,
                cap_kobo=pieces.cap_kobo,
            )
        unit = match.item.unit(self.city, pieces.unit)
        if unit is None and pieces.cap_kobo is None:
            return ParsedRow(
                line=line,
                name=match.item.name,
                quantity_milli=quantity_milli,
                unit=pieces.unit,
                source="rules",
                score=match.score,
                reason="unit_mismatch",
            )
        return ParsedRow(
            line=line,
            name=match.item.name,
            item_id=match.item.id,
            quantity_milli=None if pieces.cap_kobo else quantity_milli,
            unit=unit.name if unit else pieces.unit,
            cap_kobo=pieces.cap_kobo,
            source="rules",
            score=match.score,
        )

    def parse(self, text: str) -> list[ParsedRow]:
        return [self.parse_line(line) for line in split_lines(text)]
