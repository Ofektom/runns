"""CustomerNotifier: tells a customer about their order outside the chat they started in
(web push first, SMS after 2 minutes). Designed in Phase 2, built in Phase 4."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from app.orders.models import Order

NoticeKind = Literal["needs_ok", "out_for_delivery", "delivered"]


class CustomerNotifier(Protocol):
    async def notify(self, order: Order, kind: NoticeKind, data: dict[str, Any]) -> None: ...
