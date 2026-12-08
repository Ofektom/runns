"""Does the bank account's name match the NIN name? (Phase 4A KYC.)

Names are normalised (case, accents and punctuation dropped, tokens sorted) and compared as
token sets. A missing middle name is allowed: when every token of the shorter name is in the
longer one and they share at least two, the match is full. Otherwise the score is the share
of tokens in common (Jaccard), in basis points. A score below `kyc.name_match_min_bp` goes
to admin review; nothing is ever approved automatically.
"""

from __future__ import annotations

import re
import unicodedata

_NOT_LETTERS = re.compile(r"[^a-z ]+")
# Titles banks sometimes put on account names.
_TITLES = frozenset({"mr", "mrs", "miss", "ms", "dr", "chief", "alhaji", "alhaja", "pastor", "engr"})


def tokens(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    words = _NOT_LETTERS.sub(" ", plain).split()
    return sorted(w for w in words if w not in _TITLES and len(w) > 1)


def match_bp(nin_name: str, account_name: str) -> int:
    a, b = set(tokens(nin_name)), set(tokens(account_name))
    if not a or not b:
        return 0
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if shorter <= longer and len(shorter) >= 2:
        return 10_000
    return len(a & b) * 10_000 // len(a | b)
