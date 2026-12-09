"""An in-memory `PaymentGateway` for tests and local development (PAYMENT_PROVIDER=fake).

It never touches the network. Tests drive it: `pay()` marks a checkout paid (the webhook is
then sent by the test), `fail_next_transfer()` and friends script refusals, and `calls`
records what Runns asked for.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from app.payments.gateway import (
    Bank,
    Charge,
    Checkout,
    DedicatedAccountResult,
    GatewayError,
    RefundResult,
    Settlement,
    TransferResult,
)

BANKS = [Bank("Test Bank", "001", 1), Bank("Access Bank", "044", 2), Bank("Opay", "999992", 3)]


@dataclass
class FakeGateway:
    public_key: str = "pk_test_fake"
    balance_kobo: int = 0
    account_names: dict[str, str] = field(default_factory=dict)  # account number -> name
    charges: dict[str, Charge] = field(default_factory=dict)
    sent: list[TransferResult] = field(default_factory=list)
    refunded: list[tuple[str, str, int]] = field(default_factory=list)
    settled: list[Settlement] = field(default_factory=list)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    transfer_status: str = "pending"
    refund_status: str = "pending"
    _fail_transfers: int = 0
    _fail_refunds: int = 0
    _ids: Any = field(default_factory=lambda: itertools.count(1))

    # ---- test controls ----

    def pay(
        self,
        reference: str,
        amount_kobo: int,
        *,
        channel: str = "card",
        fee_kobo: int | None = None,
        last4: str | None = "4081",
        customer_code: str | None = None,
    ) -> Charge:
        fee = fee_kobo if fee_kobo is not None else amount_kobo * 150 // 10_000 + 10_000
        charge = Charge(
            reference=reference,
            status="success",
            amount_kobo=amount_kobo,
            fee_kobo=min(fee, 200_000),
            channel=channel,
            paid_at=datetime.now(UTC),
            payer_last4=last4,
            payer_bank="Test Bank",
            customer_code=customer_code,
        )
        self.charges[reference] = charge
        return charge

    def fail_next_transfer(self, times: int = 1) -> None:
        self._fail_transfers = times

    def fail_next_refund(self, times: int = 1) -> None:
        self._fail_refunds = times

    # ---- PaymentGateway ----

    async def initialize(
        self,
        *,
        email: str,
        amount_kobo: int,
        reference: str,
        channels: list[str],
        metadata: dict[str, Any],
        callback_url: str,
    ) -> Checkout:
        self.calls.append(("initialize", {"amount": amount_kobo, "reference": reference, "metadata": metadata}))
        self.charges.setdefault(reference, Charge(reference, "pending", amount_kobo, 0, None, None, metadata=metadata))
        return Checkout(reference, f"ac_{reference}", f"https://checkout.test/{reference}")

    async def verify(self, reference: str) -> Charge:
        self.calls.append(("verify", {"reference": reference}))
        charge = self.charges.get(reference)
        if charge is None:
            raise GatewayError("Transaction reference not found", status=404, retryable=False)
        return charge

    async def create_recipient(self, *, name: str, account_number: str, bank_code: str) -> str:
        self.calls.append(("create_recipient", {"name": name, "bank_code": bank_code}))
        return f"RCP_{next(self._ids)}"

    async def transfer(self, *, amount_kobo: int, recipient_code: str, reference: str, reason: str) -> TransferResult:
        self.calls.append(("transfer", {"amount": amount_kobo, "reference": reference, "recipient": recipient_code}))
        if not re.fullmatch(r"[a-z0-9_-]{16,50}", reference):
            # Paystack's own rule (found in the 4A staging run): refuse like Paystack does.
            raise GatewayError("Your reference contains illegal special characters", status=400, retryable=False)
        if self._fail_transfers:
            self._fail_transfers -= 1
            raise GatewayError("Insufficient balance", status=400, retryable=False)
        result = TransferResult(reference, f"TRF_{next(self._ids)}", self.transfer_status)
        self.sent.append(result)
        self.balance_kobo -= amount_kobo
        return result

    async def refund(self, *, transaction_reference: str, amount_kobo: int) -> RefundResult:
        self.calls.append(("refund", {"transaction": transaction_reference, "amount": amount_kobo}))
        if self._fail_refunds:
            self._fail_refunds -= 1
            raise GatewayError("Refund window has passed", status=400, retryable=False)
        refund_id = str(next(self._ids))
        self.refunded.append((refund_id, self.refund_status, amount_kobo))
        return RefundResult(refund_id, self.refund_status)

    async def retry_refund(self, *, refund_id: str, account_number: str, bank_id: int) -> RefundResult:
        self.calls.append(("retry_refund", {"refund_id": refund_id, "bank_id": bank_id}))
        return RefundResult(refund_id, "processing")

    async def resolve_account(self, *, account_number: str, bank_code: str) -> str:
        self.calls.append(("resolve_account", {"bank_code": bank_code}))
        name = self.account_names.get(account_number)
        if name is None:
            raise GatewayError("Could not resolve account name", status=422, retryable=False)
        return name

    async def banks(self) -> list[Bank]:
        return list(BANKS)

    async def balance(self) -> int:
        self.calls.append(("balance", {}))
        return self.balance_kobo

    async def transactions(self, start: datetime, end: datetime) -> list[Charge]:
        return [c for c in self.charges.values() if c.paid_at is not None and start <= c.paid_at < end]

    async def transfers(self, start: datetime, end: datetime) -> list[TransferResult]:
        return list(self.sent)

    async def refunds(self, start: datetime, end: datetime) -> list[tuple[str, str, int]]:
        return list(self.refunded)

    async def settlements(self, start: datetime, end: datetime) -> list[Settlement]:
        return [s for s in self.settled if s.settled_at is None or start <= s.settled_at < end]

    async def dedicated_account(self, *, email: str, phone: str, name: str) -> DedicatedAccountResult:
        self.calls.append(("dedicated_account", {"name": name}))
        n = next(self._ids)
        return DedicatedAccountResult(f"CUS_{n}", f"99{n:08d}", "Test Bank", f"RUNNS/{name}", "active")

    def mark(self, reference: str, **changes: Any) -> None:
        """Change a recorded charge (tests: an underpaid or late transfer)."""
        self.charges[reference] = replace(self.charges[reference], **changes)
