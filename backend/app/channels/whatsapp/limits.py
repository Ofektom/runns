"""Meta's limits for Cloud API messages. The renderer raises on any breach, so a copy
change that would be rejected by Meta fails in tests instead of in production."""

from __future__ import annotations

TEXT_BODY = 4096
INTERACTIVE_BODY = 1024
HEADER = 60
FOOTER = 60
BUTTONS = 3
BUTTON_TITLE = 20
BUTTON_ID = 256
LIST_BUTTON = 20
LIST_ROWS = 10
ROW_TITLE = 24
ROW_DESCRIPTION = 72
ROW_ID = 200
TEMPLATE_PARAM = 1024


class LimitError(ValueError):
    pass


def check(value: str | None, limit: int, what: str) -> None:
    if value is not None and len(value) > limit:
        raise LimitError(f"{what} is {len(value)} characters; WhatsApp allows {limit}")


def require(value: str | None, what: str) -> str:
    if not value or not value.strip():
        raise LimitError(f"{what} must not be empty")
    return value
