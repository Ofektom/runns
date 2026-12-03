"""CLAUDE.md rule 19: no float assumed. Paystack credits collections the next working day, so
an order delivered today is allowed only while open tranche commitments plus this order fit
within `available_balance - float.safety_margin_kobo`.

Until Phase 3 no money moves (payment is a stub), so there is nothing to float: the gate is
open. Phase 3 replaces it with a gate that reads the Paystack balance.
"""

from __future__ import annotations

from typing import Protocol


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


_gate: FloatGate = NoPaymentsYetGate()


def float_gate() -> FloatGate:
    return _gate


def use_float_gate(gate: FloatGate | None) -> None:
    """Phase 3 (and tests) install the real gate."""
    global _gate
    _gate = gate or NoPaymentsYetGate()
