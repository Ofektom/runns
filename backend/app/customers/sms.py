"""Sending SMS: `SmsSender` (Termii, or a fake in tests and development) and the
`OtpProvider` that sends one-time codes through it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

import httpx
import structlog

from app.core.config import Settings
from app.core.logging import mask_tail

log = structlog.get_logger(__name__)

Category = Literal["otp", "transactional"]
OtpPurpose = Literal["checkout", "find_order", "agent_login"]
SMS_MAX_CHARS = 160

OTP_TEXT = "Your Runns code is {code}. It expires in {minutes} minutes. Don't share it with anyone."


class SmsSendError(Exception):
    pass


@dataclass(frozen=True)
class SmsReceipt:
    provider: str
    message_id: str | None


class SmsSender(Protocol):
    provider: str

    async def send(self, phone_e164: str, text: str, category: Category) -> SmsReceipt: ...


class TermiiSms:
    """Termii: POST {base}/api/sms/send, on the DND route by default (codes reach DND numbers)."""

    provider = "termii"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        sender_id: str,
        timeout: float,
        client: httpx.AsyncClient | None = None,
        channel: str = "dnd",
    ) -> None:
        self._url = base_url.rstrip("/") + "/api/sms/send"
        self._api_key = api_key
        self._sender = sender_id
        self._timeout = timeout
        self._client = client
        self._channel = channel

    async def send(self, phone_e164: str, text: str, category: Category) -> SmsReceipt:
        body = {
            "to": phone_e164.lstrip("+"),
            "from": self._sender,
            "sms": text,
            "type": "plain",
            "channel": self._channel,
            "api_key": self._api_key,
        }
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.post(self._url, json=body)
        except httpx.HTTPError as exc:
            log.warning("sms_send_failed", provider=self.provider, reason=type(exc).__name__)
            raise SmsSendError(type(exc).__name__) from exc
        finally:
            if self._client is None:
                await client.aclose()
        data = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        if response.status_code // 100 != 2 or data.get("code") != "ok":
            log.warning("sms_send_failed", provider=self.provider, status=response.status_code)
            raise SmsSendError(f"status_{response.status_code}")
        message_id = data.get("message_id_str") or data.get("message_id")
        log.info("sms_sent", provider=self.provider, category=category, to=mask_tail(phone_e164))
        return SmsReceipt(self.provider, str(message_id) if message_id is not None else None)


@dataclass
class FakeSms:
    """Keeps sent messages in memory. Prints the text (with any code) only in development."""

    show_text: bool = False
    fail: bool = False
    sent: list[tuple[str, str, Category]] = field(default_factory=list)
    provider: str = "fake"

    async def send(self, phone_e164: str, text: str, category: Category) -> SmsReceipt:
        if self.fail:
            raise SmsSendError("fake failure")
        self.sent.append((phone_e164, text, category))
        if self.show_text:
            log.info("fake_sms", to=mask_tail(phone_e164), text=text)
        return SmsReceipt(self.provider, f"fake-{len(self.sent)}")


class OtpProvider(Protocol):
    async def send(self, phone_e164: str, code: str, purpose: OtpPurpose, ttl_minutes: int) -> None: ...


class SmsOtpProvider:
    def __init__(self, sms: SmsSender) -> None:
        self.sms = sms

    async def send(self, phone_e164: str, code: str, purpose: OtpPurpose, ttl_minutes: int) -> None:
        await self.sms.send(phone_e164, OTP_TEXT.format(code=code, minutes=ttl_minutes), "otp")


def sms_from_settings(settings: Settings) -> SmsSender:
    if settings.sms_provider == "termii":
        if settings.termii_api_key is None or settings.termii_base_url is None or settings.termii_sender_id is None:
            raise RuntimeError("TERMII_API_KEY, TERMII_BASE_URL and TERMII_FROM must be set")
        return TermiiSms(
            settings.termii_base_url,
            settings.termii_api_key.get_secret_value(),
            settings.termii_sender_id,
            settings.sms_timeout_seconds,
            channel=settings.termii_channel,
        )
    return FakeSms(show_text=settings.app_env == "dev")


_override: SmsSender | None = None


def get_sms(settings: Settings) -> SmsSender:
    """The configured SMS sender (tests swap in a fake through `use_sms`)."""
    return _override or sms_from_settings(settings)


def use_sms(sender: SmsSender | None) -> None:
    global _override
    _override = sender
