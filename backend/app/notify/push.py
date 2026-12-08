"""Web push (VAPID) behind a small interface; tests use `FakePush`.

Android Chrome and installed iOS 16.4+ web apps receive these. A 404 or 410 from the push
service means the subscription is gone: it is deleted and the caller falls back to SMS.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

from app.core.config import Settings, get_settings

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class PushTarget:
    endpoint: str
    p256dh: str
    auth: str


@dataclass(frozen=True)
class PushResult:
    ok: bool
    gone: bool = False


class PushSender(Protocol):
    enabled: bool

    async def send(self, target: PushTarget, payload: dict[str, Any]) -> PushResult: ...


class NoPush:
    enabled = False

    async def send(self, target: PushTarget, payload: dict[str, Any]) -> PushResult:
        return PushResult(ok=False)


class VapidPush:
    enabled = True

    def __init__(self, settings: Settings) -> None:
        assert settings.vapid_private_key is not None
        self._private = settings.vapid_private_key.get_secret_value()
        self._subject = settings.vapid_subject

    def _send(self, target: PushTarget, payload: dict[str, Any]) -> PushResult:
        from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]

        try:
            webpush(
                subscription_info={"endpoint": target.endpoint, "keys": {"p256dh": target.p256dh, "auth": target.auth}},
                data=json.dumps(payload),
                vapid_private_key=self._private,
                vapid_claims={"sub": self._subject},
                ttl=300,
                timeout=10,
            )
            return PushResult(ok=True)
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else None
            log.info("push_failed", status=status)
            return PushResult(ok=False, gone=status in (404, 410))
        except Exception:  # network trouble: not gone, just failed this time
            log.warning("push_error", exc_info=True)
            return PushResult(ok=False)

    async def send(self, target: PushTarget, payload: dict[str, Any]) -> PushResult:
        return await asyncio.to_thread(self._send, target, payload)


@dataclass
class FakePush:
    enabled: bool = True
    gone_endpoints: set[str] = field(default_factory=set)
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def send(self, target: PushTarget, payload: dict[str, Any]) -> PushResult:
        if target.endpoint in self.gone_endpoints:
            return PushResult(ok=False, gone=True)
        self.sent.append((target.endpoint, payload))
        return PushResult(ok=True)


_override: PushSender | None = None


def use_push(sender: PushSender | None) -> None:
    global _override
    _override = sender


def get_push(settings: Settings | None = None) -> PushSender:
    if _override is not None:
        return _override
    s = settings or get_settings()
    return VapidPush(s) if s.push_enabled else NoPush()
