"""Is there an agent for this order? Phase 2 always says yes; Phase 4 swaps in the real
check behind the same protocol (it is called at `confirm`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.orders.models import Order


@dataclass(frozen=True)
class SupplyResult:
    available: bool
    reason: str | None = None


class SupplyCheck(Protocol):
    async def check(self, order: Order) -> SupplyResult: ...


class StubSupplyCheck:
    async def check(self, order: Order) -> SupplyResult:
        return SupplyResult(available=True)
