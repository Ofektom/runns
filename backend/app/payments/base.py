"""PaymentProvider. Phase 2 has no payments: `NotLiveProvider` says so. Phase 3 adds
Paystack (checkout on the web, a dedicated account on WhatsApp) behind this protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.orders.models import Order


@dataclass(frozen=True)
class PaymentStart:
    status: Literal["not_live", "redirect", "account"]
    message: str
    url: str | None = None


class PaymentProvider(Protocol):
    async def start_payment(self, order: Order) -> PaymentStart: ...


NOT_LIVE_MESSAGE = "Payment is not live yet. We'll message you when it is."


class NotLiveProvider:
    async def start_payment(self, order: Order) -> PaymentStart:
        return PaymentStart(status="not_live", message=NOT_LIVE_MESSAGE)
