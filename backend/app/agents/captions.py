"""Read a WhatsApp item photo's caption ("pepper 1500", "Rice 2 cups 9,600", "ugwu 1.5k")
into an amount and the order item it names (4B Part D). Pure: tested without a database."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

_AMOUNT = re.compile(r"(?:₦|\bn)?\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?\b", re.IGNORECASE)
_WORD = re.compile(r"[a-z]+")


@dataclass(frozen=True)
class Caption:
    item_id: uuid.UUID | None  # None: no single item matched
    price_kobo: int | None  # None: no amount


def amount_kobo(text: str) -> int | None:
    """The last amount in the text, in kobo (naira, "1,500", "1.5k")."""
    found = list(_AMOUNT.finditer(text))
    if not found:
        return None
    number, thousand = found[-1].group(1).replace(",", ""), found[-1].group(2)
    naira = float(number) * (1000 if thousand else 1)
    return round(naira * 100) if naira > 0 else None


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) >= 3}


def match_item(text: str, items: Sequence[tuple[uuid.UUID, str]]) -> uuid.UUID | None:
    """The one item whose name shares the most words (or word starts) with the text."""
    said = _words(text)
    if not said:
        return None
    scores: list[tuple[int, uuid.UUID]] = []
    for item_id, name in items:
        named = _words(name)
        score = sum(1 for w in said if any(n.startswith(w) or w.startswith(n) for n in named))
        if score:
            scores.append((score, item_id))
    if not scores:
        return None
    scores.sort(key=lambda s: -s[0])
    if len(scores) > 1 and scores[0][0] == scores[1][0]:
        return None  # two items fit equally: ask
    return scores[0][1]


def read(text: str, items: Sequence[tuple[uuid.UUID, str]]) -> Caption:
    return Caption(match_item(_AMOUNT.sub(" ", text), items), amount_kobo(text))
