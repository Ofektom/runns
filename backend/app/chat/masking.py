"""Hide phone numbers, bank account numbers and requests to pay outside Runns in chat text.

Both directions, on write. The original is kept apart (admins and disputes only). Prices
("₦2,900", "2900"), quantities ("2 mudu", "3 paint") and order codes ("RN-2046") are left
alone: the rules only fire on long digit runs or on clear payment phrases.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MASK = "•••"
NOTE = "For your safety we hid a number. Pay only through Runns."

# A Nigerian mobile number: +234 / 234 / 0, then 7/8/9, then 0/1, then 8 digits; separators allowed.
_SEP = r"[\s.\-()]*"
_PHONE = re.compile(
    r"(?<![\w₦])(?:\+?234" + _SEP + r"|0)[789]" + _SEP + r"[01]" + "".join(_SEP + r"\d" for _ in range(8)) + r"(?!\d)"
)
# Any run of 10+ digits (with spaces or dashes) is treated as an account or phone number.
_LONG_DIGITS = re.compile(r"(?<![\w₦])\d(?:[\s\-]?\d){9,}(?!\d)")
_PAY_OUTSIDE = re.compile(
    r"\b(?:send|transfer|pay)\b[^.?!\n]{0,40}\b(?:my|this|the)?\s*(?:account|acct|acc|opay|palmpay|moniepoint|kuda|bank|number)\b"
    r"|\bpay\s+me\s+(?:directly|direct|outside|cash)\b"
    r"|\b(?:account|acct)\s*(?:no|number|num)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Masked:
    text: str
    masked: bool


def mask(text: str) -> Masked:
    out = _PHONE.sub(MASK, text)
    out = _LONG_DIGITS.sub(MASK, out)
    out = _PAY_OUTSIDE.sub(MASK, out)
    return Masked(out, out != text)


def looks_like_contact(line: str) -> bool:
    """True when a line read from a list photo is a phone or account number, not an item."""
    return mask(line).masked
