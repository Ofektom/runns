"""The payment gateway interface (CLAUDE.md rule 8). Paystack implements it over HTTP
(`app.payments.paystack`); `app.payments.fake` implements it in memory for tests and
development. Domain code (collections, tranches, refunds, payouts, reconciliation) talks
only to this protocol.

Amounts are integer kobo. Every call that moves money takes our own `reference`, which the
provider treats as an idempotency key (CLAUDE.md rule 3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


class GatewayError(Exception):
    """The provider refused or failed. `retryable` is False for a definite refusal."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


@dataclass(frozen=True)
class Checkout:
    reference: str
    access_code: str
    authorization_url: str


@dataclass(frozen=True)
class Charge:
    """A transaction as the provider reports it (verify, list, or the charge.success webhook)."""

    reference: str
    status: str  # success | failed | abandoned | pending | ...
    amount_kobo: int
    fee_kobo: int
    channel: str | None  # card | bank_transfer | ussd | dedicated_nuban | ...
    paid_at: datetime | None
    payer_last4: str | None = None
    payer_bank: str | None = None
    customer_code: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TransferResult:
    reference: str
    transfer_code: str | None
    status: str  # pending | success | failed | reversed | otp
    fee_kobo: int | None = None


@dataclass(frozen=True)
class RefundResult:
    refund_id: str
    status: str  # pending | processing | needs-attention | processed | failed


@dataclass(frozen=True)
class Bank:
    name: str
    code: str
    id: int


@dataclass(frozen=True)
class Settlement:
    id: str
    amount_kobo: int  # credited to the balance (or bank) after fees
    settled_at: datetime | None
    references: tuple[str, ...]


@dataclass(frozen=True)
class DedicatedAccountResult:
    customer_code: str
    account_number: str | None
    bank_name: str | None
    account_name: str | None
    status: str  # pending | active


class PaymentGateway(Protocol):
    public_key: str

    async def initialize(
        self,
        *,
        email: str,
        amount_kobo: int,
        reference: str,
        channels: list[str],
        metadata: dict[str, Any],
        callback_url: str,
    ) -> Checkout: ...

    async def verify(self, reference: str) -> Charge: ...

    async def create_recipient(self, *, name: str, account_number: str, bank_code: str) -> str: ...

    async def transfer(
        self, *, amount_kobo: int, recipient_code: str, reference: str, reason: str
    ) -> TransferResult: ...

    async def refund(self, *, transaction_reference: str, amount_kobo: int) -> RefundResult: ...

    async def retry_refund(self, *, refund_id: str, account_number: str, bank_id: int) -> RefundResult: ...

    async def resolve_account(self, *, account_number: str, bank_code: str) -> str: ...

    async def banks(self) -> list[Bank]: ...

    async def balance(self) -> int: ...

    async def transactions(self, start: datetime, end: datetime) -> list[Charge]: ...

    async def transfers(self, start: datetime, end: datetime) -> list[TransferResult]: ...

    async def refunds(self, start: datetime, end: datetime) -> list[tuple[str, str, int]]: ...

    async def settlements(self, start: datetime, end: datetime) -> list[Settlement]: ...

    async def dedicated_account(self, *, email: str, phone: str, name: str) -> DedicatedAccountResult: ...
