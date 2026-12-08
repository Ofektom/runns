"""Paystack over HTTP (test mode in Phase 3). Implements `PaymentGateway`.

The secret key travels only in the Authorization header and is never logged. Webhook
signatures are HMAC-SHA512 of the raw body with the same secret key (CLAUDE.md rule 5).
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from typing import Any

import httpx
import structlog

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

log = structlog.get_logger(__name__)

PAGE_SIZE = 100
MAX_PAGES = 50


def signature_ok(secret: str, body: bytes, header: str | None) -> bool:
    if not header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def charge_from(data: dict[str, Any]) -> Charge:
    """A transaction object from verify, list or the `charge.success` webhook."""
    auth = data.get("authorization") or {}
    customer = data.get("customer") or {}
    metadata = data.get("metadata")
    channel = data.get("channel") or auth.get("channel")
    last4 = auth.get("last4") or None
    bank = auth.get("bank") or None
    sender = auth.get("sender_bank_account_number")
    if channel in ("bank_transfer", "dedicated_nuban") and isinstance(sender, str) and sender:
        last4 = sender[-4:]
        bank = auth.get("sender_bank") or bank
    return Charge(
        reference=str(data.get("reference") or ""),
        status=str(data.get("status") or ""),
        amount_kobo=_int(data.get("amount")),
        fee_kobo=_int(data.get("fees")),
        channel=channel,
        paid_at=_when(data.get("paid_at") or data.get("paidAt")),
        payer_last4=last4,
        payer_bank=bank,
        customer_code=customer.get("customer_code"),
        metadata=metadata if isinstance(metadata, dict) else {},
    )


def transfer_from(data: dict[str, Any]) -> TransferResult:
    fee = data.get("fee_charged", data.get("fee"))
    return TransferResult(
        reference=str(data.get("reference") or ""),
        transfer_code=data.get("transfer_code"),
        status=str(data.get("status") or ""),
        fee_kobo=None if fee is None else _int(fee),
    )


class PaystackClient:
    def __init__(
        self,
        secret_key: str,
        public_key: str,
        *,
        base_url: str = "https://api.paystack.co",
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.public_key = public_key
        self._secret = secret_key
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport

    async def _call(
        self, method: str, path: str, *, json: dict[str, Any] | None = None, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._secret}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.request(method, self._base + path, json=json, params=params, headers=headers)
        except httpx.HTTPError as exc:
            log.warning("paystack_unreachable", path=path, error=type(exc).__name__)
            raise GatewayError(f"Paystack unreachable: {type(exc).__name__}") from None
        try:
            parsed = response.json()
        except ValueError:
            parsed = {}
        body: dict[str, Any] = parsed if isinstance(parsed, dict) else {}
        if response.status_code >= 400 or not body.get("status", False):
            message = str(body.get("message") or f"HTTP {response.status_code}")
            log.warning("paystack_refused", path=path, http=response.status_code, message=message)
            raise GatewayError(message, status=response.status_code, retryable=response.status_code >= 500)
        return body

    async def _pages(self, path: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            params = {"from": start.isoformat(), "to": end.isoformat(), "perPage": PAGE_SIZE, "page": page}
            body = await self._call("GET", path, params=params)
            data = body.get("data") or []
            rows.extend(d for d in data if isinstance(d, dict))
            if len(data) < PAGE_SIZE:
                break
        return rows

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
        body = await self._call(
            "POST",
            "/transaction/initialize",
            json={
                "email": email,
                "amount": amount_kobo,
                "currency": "NGN",
                "reference": reference,
                "channels": channels,
                "metadata": metadata,
                "callback_url": callback_url,
            },
        )
        data = body["data"]
        return Checkout(str(data["reference"]), str(data["access_code"]), str(data["authorization_url"]))

    async def verify(self, reference: str) -> Charge:
        body = await self._call("GET", f"/transaction/verify/{reference}")
        return charge_from(body["data"])

    async def create_recipient(self, *, name: str, account_number: str, bank_code: str) -> str:
        body = await self._call(
            "POST",
            "/transferrecipient",
            json={
                "type": "nuban",
                "name": name,
                "account_number": account_number,
                "bank_code": bank_code,
                "currency": "NGN",
            },
        )
        return str(body["data"]["recipient_code"])

    async def transfer(self, *, amount_kobo: int, recipient_code: str, reference: str, reason: str) -> TransferResult:
        body = await self._call(
            "POST",
            "/transfer",
            json={
                "source": "balance",
                "amount": amount_kobo,
                "recipient": recipient_code,
                "reference": reference,
                "reason": reason,
                "currency": "NGN",
            },
        )
        return transfer_from(body["data"])

    async def refund(self, *, transaction_reference: str, amount_kobo: int) -> RefundResult:
        body = await self._call("POST", "/refund", json={"transaction": transaction_reference, "amount": amount_kobo})
        data = body["data"]
        return RefundResult(str(data.get("id") or ""), str(data.get("status") or "pending"))

    async def retry_refund(self, *, refund_id: str, account_number: str, bank_id: int) -> RefundResult:
        body = await self._call(
            "POST",
            f"/refund/retry_with_customer_details/{refund_id}",
            json={"refund_account_details": {"currency": "NGN", "account_number": account_number, "bank_id": bank_id}},
        )
        data = body.get("data") or {}
        return RefundResult(str(data.get("id") or refund_id), str(data.get("status") or "processing"))

    async def resolve_account(self, *, account_number: str, bank_code: str) -> str:
        body = await self._call(
            "GET", "/bank/resolve", params={"account_number": account_number, "bank_code": bank_code}
        )
        return str(body["data"]["account_name"])

    async def banks(self) -> list[Bank]:
        body = await self._call("GET", "/bank", params={"country": "nigeria", "currency": "NGN", "perPage": 100})
        return [
            Bank(str(b["name"]), str(b["code"]), int(b["id"]))
            for b in body.get("data") or []
            if b.get("active", True) and not b.get("is_deleted", False)
        ]

    async def balance(self) -> int:
        body = await self._call("GET", "/balance")
        for row in body.get("data") or []:
            if row.get("currency") == "NGN":
                return _int(row.get("balance"))
        return 0

    async def transactions(self, start: datetime, end: datetime) -> list[Charge]:
        return [charge_from(d) for d in await self._pages("/transaction", start, end)]

    async def transfers(self, start: datetime, end: datetime) -> list[TransferResult]:
        return [transfer_from(d) for d in await self._pages("/transfer", start, end)]

    async def refunds(self, start: datetime, end: datetime) -> list[tuple[str, str, int]]:
        """(refund id, status, amount) for each refund in the window."""
        return [
            (str(d.get("id")), str(d.get("status")), _int(d.get("amount")))
            for d in await self._pages("/refund", start, end)
        ]

    async def settlements(self, start: datetime, end: datetime) -> list[Settlement]:
        out: list[Settlement] = []
        for row in await self._pages("/settlement", start, end):
            sid = str(row.get("id"))
            body = await self._call("GET", f"/settlement/{sid}/transactions")
            refs = tuple(str(t.get("reference")) for t in body.get("data") or [] if t.get("reference"))
            out.append(
                Settlement(
                    sid,
                    _int(row.get("total_amount") or row.get("effective_amount")),
                    _when(row.get("settlement_date")),
                    refs,
                )
            )
        return out

    async def dedicated_account(self, *, email: str, phone: str, name: str) -> DedicatedAccountResult:
        customer = await self._call("POST", "/customer", json={"email": email, "phone": phone, "first_name": name})
        code = str(customer["data"]["customer_code"])
        body = await self._call("POST", "/dedicated_account", json={"customer": code})
        data = body.get("data") or {}
        bank = data.get("bank") or {}
        return DedicatedAccountResult(
            customer_code=code,
            account_number=data.get("account_number"),
            bank_name=bank.get("name"),
            account_name=data.get("account_name"),
            status="active" if data.get("active") else "pending",
        )
