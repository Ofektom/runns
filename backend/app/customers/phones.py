"""Phone numbers: Nigerian mobiles only, stored as E.164 (+234...).

Refusing other countries and landlines blocks international SMS pumping on the
code endpoint. Logs show only the last 4 digits (see app.core.logging).
"""

from __future__ import annotations

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberType

_MOBILE = (PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE)


class InvalidPhone(ValueError):
    pass


def to_e164(raw: str) -> str:
    """'0803 123 4567', '+234 803 123 4567' or '2348031234567' -> '+2348031234567'."""
    text = (raw or "").strip()
    if text.startswith("234"):
        text = "+" + text
    try:
        number = phonenumbers.parse(text, "NG")
    except NumberParseException:
        raise InvalidPhone("not a phone number") from None
    if phonenumbers.region_code_for_number(number) != "NG" or not phonenumbers.is_valid_number(number):
        raise InvalidPhone("not a Nigerian phone number")
    if phonenumbers.number_type(number) not in _MOBILE:
        raise InvalidPhone("not a mobile number")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
