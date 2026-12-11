"""Post balanced journals and read balances (CLAUDE.md rules 2 and 3).

    await Ledger(session).post(
        "collect:RNP-RN-1001-1-1", "collect",
        [dr("paystack_clearing", 2_345_000), cr(f"customer_funds:{order.id}", 2_345_000)],
        order_id=order.id,
    )

A journal is written once per idempotency key: posting the same key again returns the first
journal and writes nothing. Lines are checked here (Σ debit = Σ credit, amounts > 0) and again
by the database trigger at commit. Balances are SUM queries; there is no balance column.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.ledger.models import LedgerAccount, LedgerEntry, LedgerJournal

log = structlog.get_logger(__name__)

# Account prefix -> (kind, owner type). Accounts are named `prefix` or `prefix:{uuid}`.
ACCOUNTS: dict[str, tuple[str, str | None]] = {
    "paystack_clearing": ("asset", None),  # collected by Paystack, not yet in the transfer balance
    "paystack_balance": ("asset", None),  # the Paystack transfer balance (the float)
    "customer_funds": ("liability", "order"),  # money received for one order until it settles
    "agent_float": ("asset", "agent"),  # item money released, owed by the agent until proven
    "agent_wallet": ("liability", "agent"),  # earned fees waiting for payout
    "rider_wallet": ("liability", "rider"),
    "agent_reserve": ("liability", "agent"),  # trust reserve held back from payouts
    "refunds_payable": ("liability", None),  # refunds approved and not yet paid out
    "customer_credit": ("liability", "customer"),  # only when refunds.credit_enabled
    "unmatched_receipts": ("liability", None),  # money we can't match to an order yet
    "owner_funding": ("liability", None),  # the owner's own money added to the float (top-ups)
    "adjustments": ("expense", None),  # money Runns carries after a correction (e.g. change over-refunded)
    "platform_revenue": ("revenue", None),
    "provider_fees": ("expense", None),  # Paystack collection and transfer fees, stamp duty
    "dispute_losses": ("expense", None),  # dispute refunds Runns paid (4B §3.10); at fault: moved to agent_debt
    "agent_debt": ("asset", "agent"),  # what an agent owes Runns, kept from later earnings (decision 6)
}
DEBIT_NORMAL = {"asset", "expense"}


class LedgerError(Exception):
    pass


@dataclass(frozen=True)
class Line:
    account: str
    debit_kobo: int = 0
    credit_kobo: int = 0


def dr(account: str, kobo: int) -> Line:
    return Line(account, debit_kobo=kobo)


def cr(account: str, kobo: int) -> Line:
    return Line(account, credit_kobo=kobo)


def acct(prefix: str, owner: uuid.UUID | str | None = None) -> str:
    if prefix not in ACCOUNTS:
        raise LedgerError(f"unknown ledger account {prefix}")
    needs_owner = ACCOUNTS[prefix][1] is not None
    if needs_owner != (owner is not None):
        raise LedgerError(f"account {prefix} {'needs' if needs_owner else 'takes no'} owner")
    return prefix if owner is None else f"{prefix}:{owner}"


def _parse(code: str) -> tuple[str, str, uuid.UUID | None]:
    prefix, _, owner = code.partition(":")
    if prefix not in ACCOUNTS:
        raise LedgerError(f"unknown ledger account {code}")
    kind, owner_type = ACCOUNTS[prefix]
    if (owner_type is None) != (owner == ""):
        raise LedgerError(f"bad ledger account name {code}")
    return kind, owner_type or "", uuid.UUID(owner) if owner else None


class Ledger:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._ids: dict[str, uuid.UUID] = {}

    async def account_id(self, code: str) -> uuid.UUID:
        if code in self._ids:
            return self._ids[code]
        kind, owner_type, owner_id = _parse(code)
        await self.session.execute(
            insert(LedgerAccount)
            .values(id=uuid7(), code=code, kind=kind, owner_type=owner_type or None, owner_id=owner_id)
            .on_conflict_do_nothing(index_elements=["code"])
        )
        found = (await self.session.execute(select(LedgerAccount.id).where(LedgerAccount.code == code))).scalar_one()
        self._ids[code] = found
        return found

    async def posted(self, key: str) -> bool:
        stmt = select(LedgerJournal.id).where(LedgerJournal.idempotency_key == key)
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None

    async def post(
        self,
        key: str,
        kind: str,
        lines: Sequence[Line],
        *,
        order_id: uuid.UUID | None = None,
        memo: str | None = None,
        by: str = "system",
    ) -> uuid.UUID | None:
        """Write one balanced journal. Returns its id, or None when the key was already posted
        (or every line is zero). The caller owns the transaction."""
        kept = [line for line in lines if line.debit_kobo or line.credit_kobo]
        for line in kept:
            if line.debit_kobo < 0 or line.credit_kobo < 0 or (line.debit_kobo and line.credit_kobo):
                raise LedgerError(f"journal {key}: each line is one positive debit or credit")
        if sum(x.debit_kobo for x in kept) != sum(x.credit_kobo for x in kept):
            raise LedgerError(f"journal {key} is not balanced")
        if not kept:
            return None
        journal_id = (
            await self.session.execute(
                insert(LedgerJournal)
                .values(id=uuid7(), idempotency_key=key, kind=kind, order_id=order_id, memo=memo, posted_by=by)
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(LedgerJournal.id)
            )
        ).scalar_one_or_none()
        if journal_id is None:
            log.info("journal_already_posted", key=key)
            return None
        for line in kept:
            self.session.add(
                LedgerEntry(
                    journal_id=journal_id,
                    account_id=await self.account_id(line.account),
                    debit_kobo=line.debit_kobo,
                    credit_kobo=line.credit_kobo,
                )
            )
        await self.session.flush()
        log.info("journal_posted", key=key, kind=kind, amount=sum(x.debit_kobo for x in kept))
        return journal_id

    async def balance(self, code: str) -> int:
        """The account's balance on its normal side (assets and expenses: debits − credits)."""
        kind, _, _ = _parse(code)
        stmt = (
            select(
                func.coalesce(func.sum(LedgerEntry.debit_kobo), 0) - func.coalesce(func.sum(LedgerEntry.credit_kobo), 0)
            )
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerAccount.code == code)
        )
        net = int((await self.session.execute(stmt)).scalar_one())
        return net if kind in DEBIT_NORMAL else -net

    async def balances(self, prefix: str) -> dict[str, int]:
        """Every account with this prefix and a non-zero balance (e.g. all agent wallets)."""
        kind, _ = ACCOUNTS[prefix]
        stmt = (
            select(LedgerAccount.code, func.sum(LedgerEntry.debit_kobo) - func.sum(LedgerEntry.credit_kobo))
            .join(LedgerEntry, LedgerEntry.account_id == LedgerAccount.id)
            .where(LedgerAccount.code.like(f"{prefix}:%") | (LedgerAccount.code == prefix))
            .group_by(LedgerAccount.code)
        )
        sign = 1 if kind in DEBIT_NORMAL else -1
        return {code: sign * int(net) for code, net in (await self.session.execute(stmt)).all() if net}

    async def credited(self, code: str, kind: str | None = None) -> int:
        """Total credits to an account, optionally only from journals of one kind."""
        stmt = (
            select(func.coalesce(func.sum(LedgerEntry.credit_kobo), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
            .where(LedgerAccount.code == code)
        )
        if kind is not None:
            stmt = stmt.where(LedgerJournal.kind == kind)
        return int((await self.session.execute(stmt)).scalar_one())

    async def debited(self, code: str, kind: str | None = None) -> int:
        stmt = (
            select(func.coalesce(func.sum(LedgerEntry.debit_kobo), 0))
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
            .where(LedgerAccount.code == code)
        )
        if kind is not None:
            stmt = stmt.where(LedgerJournal.kind == kind)
        return int((await self.session.execute(stmt)).scalar_one())
