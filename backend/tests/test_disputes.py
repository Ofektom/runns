"""Disputes (Phase 4B §3.9, §3.10, founder decisions of 11 Dec 2026): problems are reported
only at the gate, before the PIN; Runns refunds only an agent's mistake and the agent owes it,
kept from their later earnings (wallet and reserve never touched, nothing held); strikes and
suspension with a guarantor alert while owing; card-only customers; escalation; and the
customer / agent / admin API, with the ledger balanced throughout."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.agents import payouts
from app.agents.auth import issue
from app.agents.models import Agent, AgentEvent
from app.core.config import get_settings
from app.customers.models import Customer
from app.disputes import service as disputes
from app.disputes.models import Dispute
from app.escrow import service as escrow
from app.ledger.service import acct
from app.media import store as media_store
from app.media.models import MediaRecord
from app.orders.models import Order, OrderStatus
from app.orders.state_machine import Actor
from app.payments.fake import FakeGateway
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in
from tests.fakes import JPEG, FakeMediaStore
from tests.test_money import (  # noqa: F401  (fake is a fixture)
    _agent,
    _area,
    _balance,
    _bought,
    _order,
    _pay,
    _selfie,
    _transfer_webhooks,
    fake,
    run_jobs,
)


@pytest.fixture(autouse=True)
def media() -> Iterator[FakeMediaStore]:
    store = FakeMediaStore()
    media_store.use_media_store(store)
    yield store
    media_store.use_media_store(None)


def _disputes_on() -> None:
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.disputes'")


def _auth(agent: Agent) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue(agent, get_settings(), 30).access_token}"}


async def _delivered(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
    *,
    at_gate: bool = False,
    skip_pepper: bool = False,
    agent: Agent | None = None,
) -> tuple[Order, str, Agent]:
    """A paid order shopped by one agent: rice ₦9,600, fish ₦5,900, pepper ₦3,700 (unless
    skipped), at the gate, then completed unless `at_gate`."""
    order, token = await _order(session)
    await _pay(client, fake, token)
    if agent is None:
        agent = await _agent(session, "T0")
        agent.status, agent.is_sample = "active", False  # signs in to the agent app
    await escrow.assign(session, order.id, agent.id, Actor("system"))
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=12,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    await run_jobs()
    await _transfer_webhooks(client)
    rice = await _bought(session, order, "rice", 960_000)
    await escrow.record_proof(session, order.id, agent.id, [rice])
    await session.commit()
    await run_jobs()
    await _transfer_webhooks(client)
    bought = [await _bought(session, order, "fish", 590_000)]
    if not skip_pepper:
        bought.append(await _bought(session, order, "pepper", 370_000))
    await escrow.record_proof(session, order.id, agent.id, bought)
    await escrow.dispatch(session, order.id, agent.id)
    await escrow.arrive(session, order.id, agent.id)
    if not at_gate:
        await escrow.complete(session, order.id, Actor("customer"))
    await session.commit()
    await run_jobs()
    await session.refresh(order)
    return order, token, agent


async def _photo(session: AsyncSession, kind: str = "dispute_photo") -> uuid.UUID:
    media = MediaRecord(
        kind=kind, public_id=f"test/disputes/{uuid.uuid4()}", resource_type="image",
        delivery_type="authenticated", format="jpg", bytes=100, sha256="0" * 64,
    )  # fmt: skip
    session.add(media)
    await session.commit()
    return media.id


def _item(order: Order, name: str) -> str:
    return str(db_exec("SELECT id FROM order_items WHERE order_id = %s AND name ILIKE %s", order.id, f"{name}%")[0][0])


def _unbalanced() -> list[tuple[object, ...]]:
    return db_exec(
        "SELECT journal_id FROM ledger_entries GROUP BY journal_id HAVING sum(debit_kobo) <> sum(credit_kobo)"
    )


def _strike(agent_id: uuid.UUID, days_ago: int = 1) -> None:
    db_exec(
        "INSERT INTO agent_events (id, agent_id, kind, actor_type, actor_id, data, created_at) "
        "VALUES (gen_random_uuid(), %s, 'dispute_strike', 'admin', 'test', '{}'::jsonb, now() - %s * interval '1 day')",
        agent_id,
        days_ago,
    )


def _earned(order: Order, agent: Agent) -> int:
    """What the completion journal paid this agent's wallet for the order."""
    found = db_exec(
        "SELECT coalesce(sum(e.credit_kobo - e.debit_kobo), 0) FROM ledger_entries e "
        "JOIN ledger_journals j ON j.id = e.journal_id JOIN ledger_accounts a ON a.id = e.account_id "
        "WHERE j.idempotency_key = %s AND a.code = %s",
        f"complete:{order.id}",
        acct("agent_wallet", agent.id),
    )
    return int(str(found[0][0]))


def _wallet_effect(order: Order, agent: Agent, kinds: str = "%") -> int:
    """Everything the order's journals (of these kinds) did to the agent's wallet."""
    found = db_exec(
        "SELECT coalesce(sum(e.credit_kobo - e.debit_kobo), 0) FROM ledger_entries e "
        "JOIN ledger_journals j ON j.id = e.journal_id JOIN ledger_accounts a ON a.id = e.account_id "
        "WHERE j.order_id = %s AND a.code = %s AND j.kind LIKE %s",
        order.id,
        acct("agent_wallet", agent.id),
        kinds,
    )
    return int(str(found[0][0]))


async def _admins(client: httpx.AsyncClient, session: AsyncSession) -> tuple[Any, Any]:
    ops_email, owner_email = "disputes-ops@example.com", "disputes-owner@example.com"
    _, ops_secret = await make_admin(session, ops_email, AdminRole.ops)
    _, owner_secret = await make_admin(session, owner_email, AdminRole.owner)
    return await sign_in(client, ops_email, ops_secret), await sign_in(client, owner_email, owner_secret)


async def test_at_the_gate_an_at_fault_agent_owes_it_from_later_earnings_and_keeps_their_wallet(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    """The whole path through the API: report at the gate with a camera photo, the agent's side,
    an owner upholds with the shopper at fault. The agent is paid for the order in full, nothing
    is held or taken from their wallet or reserve; they owe the refund, and half of their
    earnings on the next order goes to it. The guarantor's payment clears the rest."""
    order, token, agent = await _delivered(client, fake, session, at_gate=True)
    _disputes_on()
    track = (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert (track["can_report"], track["has_report"]) == (True, False)
    options = (await client.get(f"/v1/orders/by-token/{token}/disputes/options")).json()
    assert options["stage"] == "at_gate"
    assert {i["name"].split(" ")[0].lower(): i["cost_kobo"] for i in options["items"]} == {
        "rice": 960_000, "fish": 590_000, "pepper": 370_000,
    }  # fmt: skip

    photo = await client.post(
        f"/v1/orders/by-token/{token}/disputes/media", content=JPEG, headers={"content-type": "image/jpeg"}
    )
    assert photo.status_code == 201, photo.text
    body = {
        "items": [{"item_id": _item(order, "pepper"), "reason": "spoiled"}],
        "photo_media_ids": [photo.json()["media_id"]],
        "note": "The pepper is soft and smells.",
    }
    r = await client.post(f"/v1/orders/by-token/{token}/disputes", json=body)
    assert r.status_code == 201, r.text
    reported = r.json()
    assert (reported["stage"], reported["status"], reported["claimed_kobo"]) == ("at_gate", "open", 370_000)
    again = await client.post(f"/v1/orders/by-token/{token}/disputes", json=body)
    assert again.json()["code"] == "not_reportable"  # the order is in review now
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("disputed",)]
    assert (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()["can_report"] is False

    # The agent is told, sees both sides' photos and replies once.
    assert db_exec("SELECT kind FROM notifications WHERE recipient = 'agent' AND kind = 'dispute_opened'")
    listed = await client.get("/v1/agent/disputes", headers=_auth(agent))
    assert listed.status_code == 200, listed.text
    mine = listed.json()
    assert [(d["code"], d["role"], d["can_reply"]) for d in mine] == [(reported["code"], "shopper", True)]
    dispute_id = reported["id"]
    replied = await client.post(f"/v1/agent/disputes/{dispute_id}/reply", json={"text": "It was fresh."},
                                headers=_auth(agent))  # fmt: skip
    assert replied.json()["my_reply"] == "It was fresh."
    twice = await client.post(f"/v1/agent/disputes/{dispute_id}/reply", json={"text": "Again"}, headers=_auth(agent))
    assert twice.json()["code"] == "already_replied"

    wallet_before = await _balance(acct("agent_wallet", agent.id))
    ops, owner = await _admins(client, session)
    assert (await client.get("/v1/admin/disputes", headers=ops.headers)).json()["open_count"] == 1
    detail = (await client.get(f"/v1/admin/disputes/{dispute_id}", headers=ops.headers)).json()
    assert detail["rule_check"] == {
        "reasons_ok": True,
        "bought_only": True,
        "photo_ok": True,
        "max_refund_kobo": 370_000,
    }
    assert detail["evidence"]["items"][0]["purchases"][0]["price_kobo"] == 370_000
    assert (await client.post(f"/v1/admin/disputes/{dispute_id}/escalate", headers=ops.headers)).status_code == 200
    decision = {"outcome": "upheld", "fault": "shopping_agent", "fault_cause": "selection",
                "note_to_customer": "Sorry: the pepper should have been fresh."}  # fmt: skip
    refused = await client.post(f"/v1/admin/disputes/{dispute_id}/decide", json=decision, headers=ops.headers)
    assert refused.json()["code"] == "owner_only"
    decided = await client.post(f"/v1/admin/disputes/{dispute_id}/decide", json=decision, headers=owner.headers)
    assert decided.status_code == 200, decided.text
    assert (decided.json()["row"]["status"], decided.json()["refund_kobo"]) == ("upheld", 370_000)

    # The order completed and paid the agent in full; the refund is Runns's, owed by the agent.
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("completed",)]
    earned = _earned(order, agent)
    assert earned > 0
    effect = _wallet_effect(order, agent)  # its fees, less unproven float netted (rule 15)
    assert await _balance(acct("agent_wallet", agent.id)) == wallet_before + effect
    assert db_exec(
        "SELECT count(*) FROM ledger_entries e JOIN ledger_journals j ON j.id = e.journal_id "
        "JOIN ledger_accounts a ON a.id = e.account_id WHERE j.kind LIKE 'dispute%%' "
        "AND (a.code LIKE 'agent_wallet:%%' OR a.code LIKE 'agent_reserve:%%')"
    ) == [(0,)]  # no dispute journal touches an agent's wallet or reserve
    assert db_exec("SELECT reason, amount_kobo FROM refunds WHERE reason = 'dispute'") == [("dispute", 370_000)]
    assert await _balance(acct("agent_debt", agent.id)) == 370_000
    assert await _balance(acct("dispute_losses")) == 0
    assert decided.json()["recoverable_kobo"] == 370_000
    shown = (await client.get("/v1/agent/wallet", headers=_auth(agent))).json()
    assert (shown["owed_kobo"], shown["owed_share_bp"]) == (370_000, 5_000)
    assert shown["available_kobo"] == wallet_before + effect
    assert db_exec("SELECT count(*) FROM agent_events WHERE kind = 'dispute_strike'") == [(1,)]
    assert db_exec("SELECT kind FROM notifications WHERE recipient = 'customer' AND kind = 'dispute_decided'")
    assert db_exec("SELECT action FROM audit_log WHERE action LIKE 'dispute.%%' ORDER BY created_at") == [
        ("dispute.escalated",), ("dispute.decided",),
    ]  # fmt: skip
    seen = (await client.get(f"/v1/orders/by-token/{token}/disputes/current")).json()
    assert (seen["status"], seen["note_to_customer"]) == ("upheld", "Sorry: the pepper should have been fresh.")
    recon = (await client.get("/v1/admin/finance/recon", headers=owner.headers)).json()
    assert (recon["dispute_losses_kobo"], recon["dispute_open_recovery_kobo"]) == (0, 370_000)

    # The daily payout pays the whole wallet: nothing is held.
    batch = await payouts.build_batch(session, datetime(2026, 1, 1, tzinfo=UTC).date())
    await session.commit()
    assert batch is not None
    assert db_exec("SELECT gross_kobo FROM payout_lines WHERE owner_id = %s", agent.id) == [(wallet_before + effect,)]

    # The next order (same basket, same earnings): half goes to the debt, half to the wallet.
    wallet_now = await _balance(acct("agent_wallet", agent.id))
    nxt, _, _ = await _delivered(client, fake, session, agent=agent)
    kept = 370_000 - await _balance(acct("agent_debt", agent.id))
    assert kept == earned * 5_000 // 10_000
    assert _earned(nxt, agent) == earned - kept
    assert await _balance(acct("agent_wallet", agent.id)) >= wallet_now  # never reduced for the debt
    owed = 370_000 - kept

    # The guarantor pays the rest: never more than is owed.
    recovery = f"/v1/admin/disputes/{dispute_id}/guarantor-recovery"
    over = await client.post(recovery, json={"amount_kobo": owed + 1, "note": "too much"}, headers=owner.headers)
    assert over.json()["code"] == "bad_amount"
    cleared = await client.post(recovery, json={"amount_kobo": owed, "note": "guarantor paid"}, headers=owner.headers)
    assert cleared.json()["recoverable_kobo"] == 0
    assert await _balance(acct("agent_debt", agent.id)) == 0
    assert _unbalanced() == []


async def test_no_fault_is_never_refunded_and_a_partial_refund_is_capped(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _, agent = await _delivered(client, fake, session, at_gate=True)
    _disputes_on()
    dispute = await disputes.report(
        session, order.id, items=[{"item_id": _item(order, "fish"), "reason": "wrong_item"}],
        photo_media_ids=[await _photo(session)], note=None,
    )  # fmt: skip
    await session.commit()
    dispute_id, agent_id, order_id = dispute.id, agent.id, order.id  # the rollbacks below expire these

    async def refused(**kwargs: Any) -> str:
        with pytest.raises(disputes.DisputeError) as err:
            await disputes.decide(session, dispute_id, note=None, by="ops", by_owner=False, **kwargs)
        await session.rollback()
        return err.value.code

    # Runns doesn't sell goods: a trader's or the produce's fault gets no refund.
    assert await refused(outcome="upheld", fault="none", fault_cause="trader") == "no_fault_no_refund"
    assert await refused(outcome="partial", fault="none", fault_cause="produce", refund_kobo=1) == "no_fault_no_refund"
    assert await refused(outcome="upheld", fault="rider", fault_cause="handling") == "no_such_agent"  # no hand-off
    assert await refused(outcome="partial", fault="shopping_agent", fault_cause="selection",
                         refund_kobo=590_001) == "bad_amount"  # fmt: skip
    await disputes.decide(session, dispute_id, outcome="partial", fault="shopping_agent", fault_cause="selection",
                          note="Half back for the wrong fish.", by="ops", by_owner=False,
                          refund_kobo=300_000)  # fmt: skip
    await session.commit()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order_id) == [("completed",)]
    assert db_exec("SELECT amount_kobo FROM refunds WHERE reason = 'dispute'") == [(300_000,)]
    assert await _balance(acct("agent_debt", agent_id)) == 300_000
    assert await _balance(acct("dispute_losses")) == 0
    assert _unbalanced() == []


async def test_only_at_the_gate_and_card_only_after_three_rejected(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _, agent = await _delivered(client, fake, session, at_gate=True, skip_pepper=True)
    order_id, customer_id, agent_id = order.id, order.customer_id, agent.id  # rollbacks below expire these
    photo = await _photo(session)
    pepper = {"item_id": _item(order, "pepper"), "reason": "spoiled"}
    rice = {"item_id": _item(order, "rice"), "reason": "short_quantity"}

    async def refused(items: list[dict[str, str]], photos: list[uuid.UUID]) -> str:
        with pytest.raises(disputes.DisputeError) as err:
            await disputes.report(session, order_id, items=items, photo_media_ids=photos, note=None)
        await session.rollback()
        return err.value.code

    assert await refused([rice], [photo]) == "not_reportable"  # features.disputes is off
    _disputes_on()
    assert await refused([pepper], [photo]) == "not_bought"  # skipped: its money came back
    assert await refused([{**rice, "reason": "too_expensive"}], [photo]) == "bad_reason"
    assert await refused([rice], []) == "photo_needed"
    assert await refused([rice], [await _selfie(session)]) == "photo_needed"  # not a camera report photo

    # Two rejected reports in the last 90 days already; a third makes the customer card-only.
    assert customer_id is not None
    for _ in range(2):
        session.add(
            Dispute(
                order_id=order_id,
                customer_id=customer_id,
                stage="at_gate",
                items=[],
                photo_media_ids=[],
                reply_due_at=datetime.now(UTC),
                decide_due_at=datetime.now(UTC),
                status="rejected",
                decided_at=datetime.now(UTC) - timedelta(days=10),
            )
        )
    await session.commit()
    dispute = await disputes.report(session, order_id, items=[rice], photo_media_ids=[photo], note=None)
    await session.commit()
    await disputes.decide(session, dispute.id, outcome="rejected", fault="none", fault_cause="produce",
                          note="The rice was the full quantity.", by="ops", by_owner=False)  # fmt: skip
    await session.commit()
    customer = await session.get_one(Customer, customer_id)
    await session.refresh(customer)
    assert customer.payment_restriction == "card_only"
    assert db_exec("SELECT count(*) FROM refunds WHERE reason = 'dispute'") == [(0,)]
    assert await _balance(acct("agent_debt", agent_id)) == 0

    # Once the PIN is given (the order is delivered), the items are the customer's.
    delivered = await session.get_one(Order, order_id)
    await session.refresh(delivered)
    assert delivered.status == OrderStatus.completed
    from app.catalog.config_store import load_settings

    assert disputes.reportable(delivered, await load_settings(session)).stage is None


async def test_third_at_fault_dispute_suspends_and_alerts_the_guarantor_while_owing(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _, agent = await _delivered(client, fake, session, at_gate=True)
    _disputes_on()
    _strike(agent.id, days_ago=3)
    _strike(agent.id, days_ago=20)
    _strike(agent.id, days_ago=40)  # outside the 30 days: doesn't count
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'refunds.credit_enabled'")
    from app.ledger.service import Ledger, cr, dr

    await Ledger(session).post(
        "test_reserve", "test", [dr(acct("paystack_balance"), 500_000), cr(acct("agent_reserve", agent.id), 500_000)]
    )
    await session.commit()
    dispute = await disputes.report(
        session, order.id, items=[{"item_id": _item(order, "rice"), "reason": "spoiled"}],
        photo_media_ids=[await _photo(session)], note=None,
    )  # fmt: skip
    await disputes.set_refund_to(session, dispute, "credit")
    await session.commit()
    await disputes.decide(session, dispute.id, outcome="upheld", fault="shopping_agent", fault_cause="handling",
                          note=None, by="ops", by_owner=False)  # fmt: skip
    await session.commit()
    # Runns credit: no bank refund; the customer's credit account holds it.
    assert db_exec("SELECT count(*) FROM refunds WHERE reason = 'dispute'") == [(0,)]
    assert await _balance(acct("customer_credit", order.customer_id)) == 960_000
    assert await _balance(acct("agent_reserve", agent.id)) == 500_000  # the reserve is never used
    assert await _balance(acct("agent_debt", agent.id)) == 960_000
    refreshed = await session.get_one(Agent, agent.id)
    await session.refresh(refreshed)
    assert refreshed.status == "suspended"
    found = await session.execute(select(AgentEvent).where(AgentEvent.agent_id == agent.id))
    assert "suspended" in [e.kind for e in found.scalars()]
    assert db_exec("SELECT kind FROM notifications WHERE recipient = 'agent' AND kind = 'suspended'")
    assert db_exec("SELECT severity FROM alerts WHERE kind = 'dispute_guarantor'") == [("critical",)]
    assert _unbalanced() == []


def test_the_review_clock_counts_only_dispute_hours() -> None:
    lagos = disputes.LAGOS
    evening = datetime(2026, 12, 10, 18, 50, tzinfo=lagos)
    assert disputes.due_inside_hours(evening, 30, "07:00-19:00") == datetime(2026, 12, 11, 7, 20, tzinfo=lagos)
    night = datetime(2026, 12, 10, 23, 0, tzinfo=lagos)
    assert disputes.due_inside_hours(night, 30, "07:00-19:00") == datetime(2026, 12, 11, 7, 30, tzinfo=lagos)
    noon = datetime(2026, 12, 10, 12, 0, tzinfo=lagos)
    assert disputes.due_inside_hours(noon, 30, "07:00-19:00") == datetime(2026, 12, 10, 12, 30, tzinfo=lagos)
    assert disputes.inside_hours(noon, "07:00-19:00")
    assert not disputes.inside_hours(night, "07:00-19:00")
