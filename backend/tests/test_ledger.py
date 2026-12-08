"""Double-entry ledger: balanced journals, one per idempotency key, balances by SUM."""

from __future__ import annotations

import uuid

import psycopg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ledger.service import Ledger, LedgerError, acct, cr, dr
from tests.conftest import TEST_URL, db_exec


async def test_a_balanced_journal_posts_and_moves_balances(session: AsyncSession) -> None:
    ledger = Ledger(session)
    order = uuid.uuid4()
    funds = acct("customer_funds", order)
    journal = await ledger.post("collect:ref-1", "collect", [dr("paystack_clearing", 2_345_000), cr(funds, 2_345_000)])
    await session.commit()
    assert journal is not None
    assert await ledger.balance("paystack_clearing") == 2_345_000  # asset: debit-normal
    assert await ledger.balance(funds) == 2_345_000  # liability: credit-normal
    assert await ledger.balances("customer_funds") == {funds: 2_345_000}


async def test_the_same_key_posts_once(session: AsyncSession) -> None:
    ledger = Ledger(session)
    lines = [dr("provider_fees", 45_175), cr("paystack_clearing", 45_175)]
    first = await ledger.post("collect_fee:ref-1", "collect_fee", lines)
    second = await ledger.post("collect_fee:ref-1", "collect_fee", lines)
    await session.commit()
    assert first is not None
    assert second is None
    assert await ledger.balance("provider_fees") == 45_175
    assert db_exec("SELECT count(*) FROM ledger_journals")[0][0] == 1


async def test_an_unbalanced_journal_is_refused_before_writing(session: AsyncSession) -> None:
    with pytest.raises(LedgerError):
        await Ledger(session).post("bad", "collect", [dr("paystack_clearing", 100), cr("platform_revenue", 90)])
    with pytest.raises(LedgerError):
        await Ledger(session).post("neg", "collect", [dr("paystack_clearing", -5), cr("platform_revenue", -5)])


def test_the_database_refuses_an_unbalanced_journal_at_commit() -> None:
    """The deferred trigger catches anything that bypasses `Ledger.post`."""
    with psycopg.connect(TEST_URL) as conn:
        a, b, j = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        conn.execute(
            "INSERT INTO ledger_accounts (id, code, kind) VALUES (%s, 'paystack_balance', 'asset'), "
            "(%s, 'platform_revenue', 'revenue')",
            (a, b),
        )
        conn.execute(
            "INSERT INTO ledger_journals (id, idempotency_key, kind, posted_by) VALUES (%s, 'raw', 'test', 't')", (j,)
        )
        conn.execute(
            "INSERT INTO ledger_entries (id, journal_id, account_id, debit_kobo, credit_kobo) VALUES "
            "(gen_random_uuid(), %s, %s, 100, 0), (gen_random_uuid(), %s, %s, 0, 99)",
            (j, a, j, b),
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.commit()
    assert db_exec("SELECT count(*) FROM ledger_journals")[0][0] == 0


def test_an_entry_is_one_positive_side_only() -> None:
    with psycopg.connect(TEST_URL) as conn:
        a, j = uuid.uuid4(), uuid.uuid4()
        conn.execute("INSERT INTO ledger_accounts (id, code, kind) VALUES (%s, 'paystack_balance', 'asset')", (a,))
        conn.execute(
            "INSERT INTO ledger_journals (id, idempotency_key, kind, posted_by) VALUES (%s, 'raw', 'test', 't')", (j,)
        )
        both_sides = (
            "INSERT INTO ledger_entries (id, journal_id, account_id, debit_kobo, credit_kobo) "
            "VALUES (gen_random_uuid(), %s, %s, 100, 100)"
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(both_sides, (j, a))


def test_account_names_need_their_owner() -> None:
    with pytest.raises(LedgerError):
        acct("agent_float")
    with pytest.raises(LedgerError):
        acct("paystack_balance", uuid.uuid4())
    with pytest.raises(LedgerError):
        acct("petty_cash")
