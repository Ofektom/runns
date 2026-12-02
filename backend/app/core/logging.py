"""Structured JSON logging with request ids, and masking helpers for personal data."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import orjson
import structlog

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_SECRET_KEYS = {"password", "password_hash", "totp_secret", "totp_secret_enc", "token", "secret", "authorization"}


def _add_request_id(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    rid = request_id_var.get()
    if rid and "request_id" not in event_dict:
        event_dict["request_id"] = rid
    return event_dict


# Nigerian phone numbers in any form (+234..., 234..., 0803...): only the last 4 digits are logged.
_PHONE = re.compile(r"(?<!\d)(?:\+?234|0)[789][01]\d{8}(?!\d)")


def mask_phones(text: str) -> str:
    return _PHONE.sub(lambda m: mask_tail(m.group(0)), text)


def _redact(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    for key in list(event_dict):
        if key.lower() in _SECRET_KEYS:
            event_dict[key] = "[redacted]"
        elif isinstance(event_dict[key], str):
            event_dict[key] = mask_phones(event_dict[key])
    return event_dict


def _orjson_dumps(obj: Any, default: Any = None) -> str:
    return orjson.dumps(obj, default=default).decode()


def configure_logging(level: str = "INFO", json: bool = True, stream: Any = None) -> None:
    out = stream or sys.stdout
    logging.basicConfig(format="%(message)s", stream=out, level=level.upper(), force=True)
    renderer: Any = (
        structlog.processors.JSONRenderer(serializer=_orjson_dumps) if json else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _add_request_id,
            _redact,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        logger_factory=structlog.PrintLoggerFactory(out),
        cache_logger_on_first_use=False,
    )


def mask_tail(value: str | None, keep: int = 4) -> str:
    """Mask everything but the last `keep` characters (phones, bank numbers)."""
    if not value:
        return ""
    return "*" * max(len(value) - keep, 0) + value[-keep:]


def mask_email(email: str | None) -> str:
    if not email or "@" not in email:
        return mask_tail(email)
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"
