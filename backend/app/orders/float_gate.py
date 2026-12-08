"""CLAUDE.md rule 19: no float assumed. Paystack credits collections the next working day, so
an order delivered today is allowed only while open tranche commitments plus this order fit
within `available_balance - float.safety_margin_kobo`.

While payments are off (PAYMENT_PROVIDER=off) no money moves, so there is nothing to float
and the gate is open. Once they are live, `same_day_ok` builds a `BalanceGate` from the
Paystack balance and the open commitments (`app.payments.float_check`).
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings


class FloatGate(Protocol):
    def allows_same_day(self, total_kobo: int | None = None) -> bool: ...


class NoPaymentsYetGate:
    """Payment isn't live (Phase 2.1): no collections and no tranches, so no float risk."""

    def allows_same_day(self, total_kobo: int | None = None) -> bool:
        return True


class BalanceGate:
    """Phase 3 shape: commitments + this order must fit in the balance minus the safety margin."""

    def __init__(self, available_kobo: int, committed_kobo: int, safety_margin_kobo: int) -> None:
        self.available, self.committed, self.margin = available_kobo, committed_kobo, safety_margin_kobo

    def allows_same_day(self, total_kobo: int | None = None) -> bool:
        return self.committed + (total_kobo or 0) <= self.available - self.margin


_override: FloatGate | None = None


def use_float_gate(gate: FloatGate | None) -> None:
    """Tests install a fixed gate; None goes back to the configured behaviour."""
    global _override
    _override = gate


async def same_day_ok(session: AsyncSession, total_kobo: int | None = None) -> bool:
    """May an order (of this basket) be delivered today? Fails closed when unsure."""
    if _override is not None:
        return _override.allows_same_day(total_kobo)
    if not get_settings().payments_live:
        return NoPaymentsYetGate().allows_same_day(total_kobo)
    from app.payments.float_check import balance_gate

    return (await balance_gate(session)).allows_same_day(total_kobo)
