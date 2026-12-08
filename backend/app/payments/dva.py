"""WhatsApp customers pay into their own dedicated bank account (behind `features.whatsapp_dva`,
off until Meta verification). One account per customer, created on their first confirm and
reused for every order. Incoming transfers are matched in `collect.apply_charge`."""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import encrypt_field
from app.customers.models import Customer
from app.payments.gateway import GatewayError, PaymentGateway
from app.payments.models import DedicatedAccount

log = structlog.get_logger(__name__)


async def ensure_account(
    session: AsyncSession, customer: Customer, gateway: PaymentGateway, settings: Settings
) -> DedicatedAccount | None:
    account = (
        await session.execute(select(DedicatedAccount).where(DedicatedAccount.customer_id == customer.id))
    ).scalar_one_or_none()
    if account is not None and account.status == "active":
        return account
    try:
        result = await gateway.dedicated_account(
            email=f"c-{customer.id}@{settings.paystack_customer_email_domain}",
            phone=customer.phone_e164,
            name=(customer.name or customer.wa_name or "Runns customer")[:60],
        )
    except GatewayError as exc:
        log.warning("dva_create_failed", error=str(exc)[:200])
        return None
    if account is None:
        account = DedicatedAccount(customer_id=customer.id, paystack_customer_code=result.customer_code)
        session.add(account)
    _fill(account, result.account_number, result.bank_name, result.account_name, result.status)
    await session.flush()
    return account


def _fill(account: DedicatedAccount, number: str | None, bank: str | None, name: str | None, status: str) -> None:
    if number:
        account.account_number_enc = encrypt_field(number)
        account.account_last4 = number[-4:]
    account.bank_name = bank or account.bank_name
    account.account_name = name or account.account_name
    account.status = status


async def on_assign_event(session: AsyncSession, event: str, data: dict[str, Any]) -> str:
    code = (data.get("customer") or {}).get("customer_code")
    if not code:
        return "ignored"
    account = (
        await session.execute(select(DedicatedAccount).where(DedicatedAccount.paystack_customer_code == code))
    ).scalar_one_or_none()
    if account is None:
        return "unknown_customer"
    if event.endswith(".success"):
        dedicated = data.get("dedicated_account") or {}
        _fill(
            account,
            dedicated.get("account_number"),
            (dedicated.get("bank") or {}).get("name"),
            dedicated.get("account_name"),
            "active",
        )
    else:
        account.status = "failed"
    return account.status
