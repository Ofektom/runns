"""Phase 3 money: collection, the ledger, Split-Milestone Escrow, completion, refunds,
payouts, the float gate and reconciliation, against a real database and a fake Paystack."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import orjson
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import payouts
from app.agents.models import Agent, PayoutLine
from app.catalog.config_store import default_settings
from app.catalog.price_index import invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import encrypt_field
from app.customers.models import Customer
from app.escrow import service as escrow
from app.escrow.models import Tranche
from app.jobs import tasks
from app.ledger.recon import run_recon
from app.ledger.service import Ledger, acct
from app.media.models import MediaRecord
from app.orders import cancel as cancellation
from app.orders.float_gate import same_day_ok, use_float_gate
from app.orders.models import Order, OrderApproval, OrderItem, OrderPurchase, OrderQuote, OrderStatus
from app.orders.service import OrderService
from app.orders.slots import LAGOS
from app.orders.state_machine import Actor
from app.payments import float_check, transfers
from app.payments.fake import FakeGateway
from app.payments.gateway import GatewayError, Settlement
from app.payments.models import Payment, Refund, Transfer, TransferRecipient
from app.payments.provider import use_gateway
from tests.conftest import db_exec

SECRET = "sk_test_runns_secret"
PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Near the church"}
CUSTOMER = Actor("customer")
ITEMS = [
    {"text": "rice 10000", "cap_kobo": 1_000_000},
    {"text": "fish 6000", "cap_kobo": 600_000},
    {"text": "pepper 4000", "cap_kobo": 400_000},
]


@pytest.fixture
async def fake(monkeypatch: pytest.MonkeyPatch, session: AsyncSession) -> AsyncIterator[FakeGateway]:
    monkeypatch.setenv("PAYMENT_PROVIDER", "fake")
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()
    gateway = FakeGateway(balance_kobo=10_000_000)
    use_gateway(gateway)
    float_check.reset_cache()
    use_float_gate(None)
    yield gateway
    use_gateway(None)
    float_check.reset_cache()
    get_settings.cache_clear()


# ---- helpers ----


def _sign(body: bytes) -> str:
    return hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()


async def _webhook(client: httpx.AsyncClient, event: str, data: dict[str, Any]) -> httpx.Response:
    body = orjson.dumps({"event": event, "data": data})
    return await client.post(
        "/v1/webhooks/paystack",
        content=body,
        headers={"x-paystack-signature": _sign(body), "content-type": "application/json"},
    )


TASKS = {
    tasks.PAY_PROCESS_EVENT: tasks.pay_process_event,
    tasks.PAY_APPLY_CHARGE: tasks.pay_apply_charge,
    tasks.PAY_SEND_TRANSFER: tasks.pay_send_transfer,
    tasks.PAY_SEND_REFUND: tasks.pay_send_refund,
    tasks.LEDGER_TRY_SETTLE: tasks.ledger_try_settle,
    tasks.DISPATCH_RIDER_OFFER_NEXT: tasks.dispatch_rider_offer_next,  # 4B split orders
}


async def run_jobs(*, include_future: bool = False) -> list[str]:
    """Run queued money jobs in order until none are left (the worker is off in tests)."""
    ran: list[str] = []
    for _ in range(50):
        rows = db_exec(
            "SELECT id, task_name, args FROM procrastinate_jobs WHERE status = 'todo' AND task_name = ANY(%s) "
            "AND (%s OR scheduled_at IS NULL OR scheduled_at <= now()) ORDER BY id LIMIT 1",
            list(TASKS),
            include_future,
        )
        if not rows:
            return ran
        job_id, name, args = rows[0]
        db_exec("UPDATE procrastinate_jobs SET status = 'doing' WHERE id = %s", job_id)
        await TASKS[str(name)](**args)  # type: ignore[operator]
        db_exec("UPDATE procrastinate_jobs SET status = 'succeeded' WHERE id = %s", job_id)
        ran.append(str(name))
    raise AssertionError("jobs keep coming")


async def _order(session: AsyncSession, items: list[dict[str, Any]] | None = None) -> tuple[Order, str]:
    svc = OrderService(session)
    details = {"market": "itam", "delivery": PIN, "items": items or ITEMS, "slot": "morning"}
    created = await svc.create("market", details, "web", CUSTOMER)
    customer = Customer(phone_e164=f"+23480{uuid.uuid4().int % 10**8:08d}", first_channel="web")
    session.add(customer)
    await session.flush()
    result = await svc.confirm(created.order.id, CUSTOMER, customer_id=customer.id, vehicle="bicycle")
    await session.commit()
    assert result.order_token
    return result.order, result.order_token


async def _pay(client: httpx.AsyncClient, fake: FakeGateway, token: str, *, amount: int | None = None) -> str:
    r = await client.post(f"/v1/orders/by-token/{token}/pay")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "checkout"
    assert body["access_code"]
    reference = body["reference"]
    charge = fake.pay(reference, amount if amount is not None else body["amount_kobo"])
    r = await _webhook(client, "charge.success", _charge_data(charge.reference, charge.amount_kobo, charge.fee_kobo))
    assert r.status_code == 200
    await run_jobs()
    return str(reference)


def _charge_data(reference: str, amount: int, fee: int, channel: str = "card", **extra: Any) -> dict[str, Any]:
    return {
        "reference": reference,
        "status": "success",
        "amount": amount,
        "fees": fee,
        "channel": channel,
        "paid_at": datetime.now(UTC).isoformat(),
        "authorization": {"last4": "4081", "bank": "Test Bank", "channel": channel},
        **extra,
    }


async def _agent(session: AsyncSession, tier: str = "T0", channel: str = "pwa") -> Agent:
    agent = Agent(display_name="Sample A.", tier=tier, transport_mode="bicycle", channel=channel, is_sample=True)
    session.add(agent)
    await session.flush()
    session.add(
        TransferRecipient(
            owner_type="agent",
            owner_id=agent.id,
            bank_code="001",
            account_last4="0000",
            account_number_enc=encrypt_field("0000000000"),
            account_name="SAMPLE AGENT",
            recipient_code=f"RCP_{agent.id.hex[:8]}",
        )
    )
    await session.commit()
    return agent


async def _selfie(session: AsyncSession) -> uuid.UUID:
    media = MediaRecord(
        kind="selfie_live", public_id=f"test/checkin/{uuid.uuid4()}", resource_type="image",
        delivery_type="authenticated", format="jpg", bytes=100, sha256="0" * 64,
    )  # fmt: skip
    session.add(media)
    await session.commit()
    return media.id


async def _area(session: AsyncSession, order: Order) -> tuple[float, float]:
    """Where the agent shops in these tests: Itam Market, ~1.5 km from PIN. There is no
    shopping area any more (4B §3.17), only the vehicle's distance limit."""
    return 5.0450, 7.9010


async def _bought(session: AsyncSession, order: Order, name: str, price: int) -> uuid.UUID:
    item = (
        await session.execute(select(OrderItem).where(OrderItem.order_id == order.id, OrderItem.name.ilike(f"{name}%")))
    ).scalar_one()
    purchase = OrderPurchase(order_id=order.id, order_item_id=item.id, price_kobo=price)
    session.add(purchase)
    await session.commit()
    return purchase.id


def _transfer_fee(amount: int) -> int:
    """Paystack's transfer fee tiers plus ₦50 stamp duty from ₦10,000 (as seeded)."""
    fee = 1_000 if amount <= 500_000 else 2_500 if amount <= 5_000_000 else 5_000
    return fee + (5_000 if amount >= 1_000_000 else 0)


async def _transfer_webhooks(client: httpx.AsyncClient, event: str = "transfer.success") -> int:
    """Answer every pending transfer with a webhook (fee from the fee rules, duty included)."""
    rows = db_exec("SELECT reference, amount_kobo FROM transfers WHERE status = 'pending' ORDER BY created_at")
    for reference, amount in rows:
        fee = _transfer_fee(int(amount))  # type: ignore[call-overload]
        r = await _webhook(client, event, {"reference": reference, "status": event.split(".")[1], "fee_charged": fee,
                                           "transfer_code": "TRF_x", "amount": amount})  # fmt: skip
        assert r.status_code == 200
    await run_jobs()
    return len(rows)


async def _balance(code: str) -> int:
    async with get_sessionmaker()() as s:
        return await Ledger(s).balance(code)


# ---- webhooks ----


@pytest.mark.parametrize(
    "key",
    [
        f"tranche:{uuid.uuid4()}:r1",
        f"tranche:{uuid.uuid4()}:r12",
        f"payout:{uuid.uuid4()}",
        f"refund:{uuid.uuid4()}",
        "x",
    ],
)
def test_transfer_references_follow_paystacks_rule(key: str) -> None:
    """Paystack refused `tranche:{id}:r1-a1` in the 4A staging run ("illegal special characters"):
    only a-z, 0-9, - and _, 16 to 50 characters. The same key and attempt give the same reference."""
    for attempt in (1, 3, 12):
        ref = transfers.reference_for(key, attempt)
        assert transfers.REFERENCE_RE.fullmatch(ref), ref
        assert ref == transfers.reference_for(key, attempt)
    assert transfers.reference_for(key, 1) != transfers.reference_for(key, 2)


async def test_a_bad_signature_is_refused_and_nothing_is_stored(client: httpx.AsyncClient, fake: FakeGateway) -> None:
    body = orjson.dumps({"event": "charge.success", "data": {"reference": "x"}})
    r = await client.post("/v1/webhooks/paystack", content=body, headers={"x-paystack-signature": "0" * 128})
    assert r.status_code == 401
    r = await client.post("/v1/webhooks/paystack", content=body)
    assert r.status_code == 401
    assert db_exec("SELECT count(*) FROM provider_events") == [(0,)]


async def test_payments_off_answers_503(client: httpx.AsyncClient) -> None:
    r = await client.post("/v1/webhooks/paystack", content=b"{}")
    assert r.status_code == 503


async def test_web_pay_funds_only_from_the_webhook_and_a_duplicate_funds_once(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session)
    r = await client.post(f"/v1/orders/by-token/{token}/pay")
    body = r.json()
    again = (await client.post(f"/v1/orders/by-token/{token}/pay")).json()
    assert again["reference"] == body["reference"]  # a double tap reuses the same checkout
    assert (await client.get(f"/v1/orders/by-token/{token}/payment")).json()["funded"] is False

    charge = fake.pay(body["reference"], body["amount_kobo"])
    data = _charge_data(charge.reference, charge.amount_kobo, charge.fee_kobo)
    assert (await _webhook(client, "charge.success", data)).status_code == 200
    assert (await _webhook(client, "charge.success", data)).status_code == 200  # Paystack retries
    assert db_exec("SELECT count(*) FROM provider_events") == [(1,)]
    await run_jobs()
    assert db_exec("SELECT status::text, paid_at IS NOT NULL FROM orders WHERE id = %s", order.id) == [("funded", True)]
    assert (await client.get(f"/v1/orders/by-token/{token}/payment")).json()["funded"] is True
    assert await _balance(acct("customer_funds", order.id)) == order.total_kobo
    assert await _balance(acct("paystack_clearing")) == charge.amount_kobo - charge.fee_kobo
    assert db_exec("SELECT channel, payer_account_last4 FROM payments") == [("card", "4081")]

    # A second, separate payment for the same order is refunded in full.
    second = fake.pay("RNP-other-1", order.total_kobo or 0)
    db_exec(
        "INSERT INTO payments (id, order_id, provider, kind, reference, quote_version, amount_kobo, status) "
        "VALUES (gen_random_uuid(), %s, 'paystack', 'checkout', %s, %s, %s, 'pending')",
        order.id, second.reference, order.quote_version, order.total_kobo,
    )  # fmt: skip
    await _webhook(client, "charge.success", _charge_data(second.reference, second.amount_kobo, second.fee_kobo))
    await run_jobs()
    assert db_exec("SELECT status FROM payments WHERE reference = %s", second.reference) == [("duplicate",)]
    assert db_exec("SELECT reason, amount_kobo FROM refunds") == [("duplicate", order.total_kobo)]
    assert fake.calls[-1] == ("refund", {"transaction": second.reference, "amount": order.total_kobo})


async def test_the_verify_fallback_funds_through_the_same_job(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session)
    body = (await client.post(f"/v1/orders/by-token/{token}/pay")).json()
    fake.pay(body["reference"], body["amount_kobo"])
    db_exec("UPDATE payments SET created_at = now() - interval '1 minute'")
    await client.get(f"/v1/orders/by-token/{token}/payment")  # no webhook yet: ask Paystack once
    assert ("verify", {"reference": body["reference"]}) in fake.calls
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("funded",)]


async def test_a_payment_after_the_order_expired_is_refunded_in_full(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session)
    body = (await client.post(f"/v1/orders/by-token/{token}/pay")).json()
    db_exec("UPDATE orders SET payment_expires_at = now() - interval '1 minute' WHERE id = %s", order.id)
    await tasks.expire_payment(str(order.id))
    charge = fake.pay(body["reference"], body["amount_kobo"])
    await _webhook(client, "charge.success", _charge_data(charge.reference, charge.amount_kobo, charge.fee_kobo))
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("expired",)]
    assert db_exec("SELECT status FROM payments") == [("late",)]
    assert db_exec("SELECT reason, amount_kobo, status FROM refunds") == [("late_payment", order.total_kobo, "pending")]
    refunds = (await client.get(f"/v1/orders/by-token/{token}/refunds")).json()
    assert refunds[0]["reason"] == "Payment after the order closed"


async def test_an_unknown_reference_is_kept_and_raises_an_alert(client: httpx.AsyncClient, fake: FakeGateway) -> None:
    await _webhook(client, "charge.success", _charge_data("NOT-OURS", 500_000, 8_500))
    await run_jobs()
    assert await _balance(acct("unmatched_receipts")) == 500_000
    assert db_exec("SELECT kind, severity FROM alerts") == [("payment_unmatched", "critical")]


async def test_an_underpaid_dva_transfer_is_held_and_the_rest_funds_it(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    db_exec("UPDATE settings SET value = 'true' WHERE key = 'features.whatsapp_dva'")
    svc = OrderService(session)
    created = await svc.create("market", {"market": "itam", "delivery": PIN, "items": ITEMS}, "whatsapp", CUSTOMER)
    customer = Customer(phone_e164="+2348030009999", first_channel="whatsapp")
    session.add(customer)
    await session.flush()
    result = await svc.confirm(created.order.id, CUSTOMER, customer_id=customer.id, vehicle="bicycle")
    start = await svc.start_payment(result.order.id)
    await session.commit()
    assert start.status == "account"
    assert "Test Bank" in start.message
    code = db_exec("SELECT paystack_customer_code FROM dedicated_accounts")[0][0]
    total = result.order.total_kobo or 0
    await _webhook(client, "charge.success", _charge_data("DVA-1", total - 50_000, 1_000, "dedicated_nuban",
                                                          customer={"customer_code": code}))  # fmt: skip
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", result.order.id) == [("awaiting_payment",)]
    assert db_exec("SELECT data->>'remaining_kobo' FROM order_events WHERE event = 'payment_short'") == [("50000",)]
    await _webhook(client, "charge.success", _charge_data("DVA-2", 60_000, 600, "dedicated_nuban",
                                                          customer={"customer_code": code}))  # fmt: skip
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", result.order.id) == [("funded",)]
    assert db_exec("SELECT reason, amount_kobo FROM refunds") == [("overpaid", 10_000)]


# ---- the happy path, Funded to Settled ----


async def test_an_order_runs_from_funded_to_settled_with_a_balanced_ledger_and_200_profit(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session)
    quote = await session.get_one(OrderQuote, order.current_quote_id)
    option = next(o for o in quote.options if o["vehicle"] == "bicycle")
    assert order.basket_kobo == 2_000_000
    await _pay(client, fake, token)

    agent = await _agent(session, "T0")
    planned = await escrow.assign(session, order.id, agent.id, Actor("system"))
    await session.commit()
    assert [t.amount_kobo for t in planned] == [1_000_000, 1_000_000]

    # M1: inside the area with a fresh live selfie -> tranche 1 out, shopping starts.
    lat, lng = await _area(session, order)
    m1 = await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=12,
                               selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    assert m1.passed
    await run_jobs()
    assert await _transfer_webhooks(client) == 1
    assert db_exec("SELECT fee_kobo, stamp_duty_kobo FROM transfers") == [(2_500, 5_000)]  # ₦25 + ₦50 duty
    track = (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert (track["held_kobo"], track["released_kobo"]) == (order.total_kobo, 1_000_000)

    # M2: rice proven at ₦9,600 (96% of ₦10,000 released) -> tranche 2.
    rice = await _bought(session, order, "rice", 960_000)
    nxt = await escrow.record_proof(session, order.id, agent.id, [rice])
    await session.commit()
    assert nxt is not None
    assert nxt.amount_kobo == 1_000_000
    await run_jobs()
    await _transfer_webhooks(client)

    # Fish costs ₦400 more; the customer approves; the extra is its own tranche.
    fish_item = db_exec("SELECT id FROM order_items WHERE order_id = %s AND name ILIKE 'fish%%'", order.id)[0][0]
    approval = OrderApproval(order_id=order.id, kind="price_over", order_item_id=fish_item, delta_kobo=40_000,
                             status="approved")  # fmt: skip
    session.add(approval)
    await session.commit()
    extra = await escrow.approve_extra(session, order.id, approval.id)
    await session.commit()
    assert (extra.kind, extra.amount_kobo) == ("extra", 40_000)
    await run_jobs()
    await _transfer_webhooks(client)

    fish = await _bought(session, order, "fish", 640_000)
    pepper = await _bought(session, order, "pepper", 370_000)
    await escrow.record_proof(session, order.id, agent.id, [fish, pepper])
    await escrow.dispatch(session, order.id, agent.id)
    await escrow.arrive(session, order.id, agent.id)
    await escrow.complete(session, order.id, Actor("customer"))
    await session.commit()

    # Change: ₦20,000 − ₦19,700 proven − ₦10 for the extra transfer = ₦290.
    assert db_exec("SELECT reason, amount_kobo FROM refunds") == [("change", 29_000)]
    await run_jobs()
    refund_id = fake.refunded[-1][0]
    await _webhook(client, "refund.processed", {"id": refund_id, "status": "processed", "amount": 29_000})
    await run_jobs()

    assert db_exec("SELECT status::text, settled_at IS NOT NULL FROM orders WHERE id = %s", order.id) == [
        ("settled", True)
    ]
    assert await _balance(acct("customer_funds", order.id)) == 0
    assert await _balance(acct("agent_float", agent.id)) == 0
    shop_deliver = option["shopping_fee_kobo"] + option["delivery_fee_kobo"]
    assert await _balance(acct("agent_wallet", agent.id)) == shop_deliver - option["costs"]["commission"] - 70_000

    # The 18:00 payout: 10% to the reserve, the rest to the agent.
    today = datetime.now(UTC).date()
    async with get_sessionmaker()() as s:
        batch = await payouts.build_batch(s, today)
        assert batch is not None
        assert batch.status == "pending_approval"
        await payouts.approve(s, batch, by="test")
        await s.commit()
    await run_jobs()
    await _transfer_webhooks(client)
    line = db_exec("SELECT gross_kobo, reserve_kobo, net_kobo, status FROM payout_lines")[0]
    assert line[1] == line[0] // 10
    assert line[3] == "sent"
    assert await _balance(acct("agent_wallet", agent.id)) == 0
    assert await _balance(acct("agent_reserve", agent.id)) == line[1]

    # Every journal balanced, and Runns earned what the quote planned (₦200 ± ₦10).
    assert db_exec(
        "SELECT count(*) FROM (SELECT journal_id FROM ledger_entries GROUP BY journal_id "
        "HAVING sum(debit_kobo) <> sum(credit_kobo)) x"
    ) == [(0,)]
    outside = option["costs"]["comms"] + option["costs"]["ai"] + option["costs"]["maps"]
    profit = await _balance(acct("platform_revenue")) - await _balance(acct("provider_fees")) - outside
    # Priced for 2 earners (any order may split, §3.8); unsplit, one payout share is kept.
    one_payout = default_settings().get_int("pricing.payout_share_kobo")
    assert profit == option["costs"]["profit"] + one_payout
    assert 19_000 <= option["costs"]["profit"] <= 21_000


# ---- tranches ----


async def _funded_and_assigned(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession, tier: str = "T0"
) -> tuple[Order, Agent]:
    order, token = await _order(session)
    await _pay(client, fake, token)
    agent = await _agent(session, tier)
    await escrow.assign(session, order.id, agent.id, Actor("system"))
    await session.commit()
    return order, agent


async def test_the_dispatch_rule_refuses_a_low_tier_for_a_big_basket(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session, [{"text": "rice", "cap_kobo": 2_500_000}])
    await _pay(client, fake, token)
    order_id = order.id
    t0 = await _agent(session, "T0")
    with pytest.raises(escrow.EscrowError) as err:
        await escrow.assign(session, order_id, t0.id, Actor("system"))
    assert err.value.code == "tier_too_low"
    await session.rollback()
    t1 = await _agent(session, "T1")
    planned = await escrow.assign(session, order_id, t1.id, Actor("system"))
    assert [t.amount_kobo for t in planned] == [2_500_000]
    whatsapp_t2 = Agent(display_name="W", tier="T2", transport_mode="walker", channel="whatsapp")
    assert escrow.effective_tier(whatsapp_t2) == "T1"  # CLAUDE.md rule 18


async def test_m1_needs_only_a_fresh_selfie_wherever_the_agent_shops(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    """Founder, 10 Dec 2026: a market or any shop; the location is recorded, not judged."""
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    shop = (lat + 0.05, lng)  # ~5.5 km from the market, rough GPS
    none = await escrow.check_in(session, order.id, agent.id, lat=shop[0], lng=shop[1], accuracy_m=80,
                                 selfie_media_id=None)  # fmt: skip
    assert (none.passed, none.reason) == (False, "selfie_missing")
    old = await _selfie(session)
    db_exec("UPDATE media SET created_at = now() - interval '10 minutes' WHERE id = %s", old)
    stale = await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10, selfie_media_id=old)
    assert stale.reason == "selfie_stale"
    assert db_exec("SELECT count(*) FROM transfers") == [(0,)]
    ok = await escrow.check_in(session, order.id, agent.id, lat=shop[0], lng=shop[1], accuracy_m=80,
                               selfie_media_id=await _selfie(session))  # fmt: skip
    assert ok.passed
    assert (ok.evidence["lat"], ok.evidence["accuracy_m"]) == (shop[0], 80)  # kept for tracking and disputes
    await session.commit()
    assert await _balance(acct("agent_float", agent.id)) > 0  # the first tranche went out


async def test_a_failed_tranche_is_retried_then_alerts_and_a_reversal_recredits_the_float(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    assert await _balance(acct("agent_float", agent.id)) == 1_000_000
    await run_jobs()
    for attempt in (1, 2, 3):
        await _transfer_webhooks(client, "transfer.failed")
        if attempt < 3:
            # The retry waits for its backoff.
            assert db_exec("SELECT count(*) FROM transfers WHERE status = 'queued'") == [(1,)]
            await run_jobs(include_future=True)
    assert db_exec("SELECT attempt, status FROM transfers ORDER BY attempt") == [
        (1, "failed"), (2, "failed"), (3, "failed")
    ]  # fmt: skip
    assert db_exec("SELECT kind FROM alerts") == [("transfer_failed",)]
    assert db_exec("SELECT status FROM tranches WHERE seq = 1") == [("failed",)]
    assert await _balance(acct("agent_float", agent.id)) == 0  # the money never left

    # An admin retries it; it lands, then the bank reverses it: float back, sent again.
    tranche_id = db_exec("SELECT id FROM tranches WHERE seq = 1")[0][0]
    await escrow.retry_tranche(session, tranche_id)  # type: ignore[arg-type]
    await session.commit()
    await run_jobs()
    await _transfer_webhooks(client)
    reference = db_exec("SELECT reference FROM transfers WHERE status = 'success'")[0][0]
    await _webhook(client, "transfer.reversed", {"reference": reference, "status": "reversed"})
    await run_jobs()
    assert db_exec("SELECT count(*) FROM transfers WHERE status = 'pending'") == [(1,)]
    assert db_exec("SELECT status FROM tranches WHERE seq = 1") == [("sending",)]
    assert await _balance(acct("agent_float", agent.id)) == 1_000_000
    assert ("transfer_reversed",) in db_exec("SELECT kind FROM alerts")


async def test_an_extra_above_the_spare_money_is_refused(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    fish_item = db_exec("SELECT id FROM order_items WHERE order_id = %s AND name ILIKE 'fish%%'", order.id)[0][0]
    approval = OrderApproval(order_id=order.id, kind="price_over", order_item_id=fish_item, delta_kobo=50_000,
                             status="approved")  # fmt: skip
    session.add(approval)
    await session.commit()
    with pytest.raises(escrow.EscrowError) as err:
        await escrow.approve_extra(session, order.id, approval.id)
    assert err.value.code == "not_enough_held"


async def test_unproven_float_is_netted_from_the_wallet_then_the_reserve_then_alerts(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    await run_jobs()
    await _transfer_webhooks(client)
    # Nothing proven: all ₦10,000 is unproven, far more than the wallet earns on this order.
    await escrow.dispatch(session, order.id, agent.id)
    await escrow.arrive(session, order.id, agent.id)
    await escrow.complete(session, order.id, Actor("customer"))
    await session.commit()
    assert await _balance(acct("agent_wallet", agent.id)) == 0
    assert await _balance(acct("agent_float", agent.id)) > 0
    assert db_exec("SELECT kind FROM alerts WHERE kind = 'float_unrecovered'") == [("float_unrecovered",)]


async def test_items_paid_from_the_agents_pocket_are_repaid_to_their_wallet(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    """RN-1009 (4B, 0.14): the instalment failed, so the agent bought with their own money and
    proved it. At completion the proven amount goes to their wallet with the fees."""
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    await run_jobs()
    for attempt in (1, 2, 3):
        await _transfer_webhooks(client, "transfer.failed")
        if attempt < 3:
            await run_jobs(include_future=True)
    assert db_exec("SELECT status FROM tranches WHERE seq = 1") == [("failed",)]

    rice = await _bought(session, order, "rice", 960_000)
    await escrow.record_proof(session, order.id, agent.id, [rice])
    await session.commit()
    await run_jobs()
    for attempt in (1, 2, 3):  # the next instalment fails too: nothing ever reached the agent
        await _transfer_webhooks(client, "transfer.failed")
        if attempt < 3:
            await run_jobs(include_future=True)
    assert await _balance(acct("agent_float", agent.id)) == -960_000  # Runns owes the agent
    await escrow.dispatch(session, order.id, agent.id)
    await escrow.arrive(session, order.id, agent.id)
    await escrow.complete(session, order.id, Actor("customer"))
    await session.commit()
    assert await _balance(acct("agent_float", agent.id)) == 0
    repaid = db_exec(
        "SELECT e.credit_kobo FROM ledger_entries e JOIN ledger_journals j ON j.id = e.journal_id "
        "WHERE j.idempotency_key = %s AND e.credit_kobo > 0",
        f"float_repay:{order.id}",
    )
    assert repaid == [(960_000,)]
    assert await _balance(acct("agent_wallet", agent.id)) > 960_000  # the items plus the fees
    assert not db_exec("SELECT kind FROM alerts WHERE kind = 'float_unrecovered'")


async def test_an_admin_corrects_a_mistyped_purchase_after_delivery(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    """RN-1009 (4B, 0.20): rice saved at ₦5 instead of ₦9,600, with nothing sent to the agent.
    The correction repays the agent the rest and Runns carries the change refunded on ₦5."""
    from app.admin.models import AdminRole
    from tests.factories import make_admin, sign_in

    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    for _ in range(2):  # both instalments fail: the agent pays from their own pocket
        await run_jobs()
        for attempt in (1, 2, 3):
            await _transfer_webhooks(client, "transfer.failed")
            if attempt < 3:
                await run_jobs(include_future=True)
        if _ == 0:
            rice = await _bought(session, order, "rice", 500)
            await escrow.record_proof(session, order.id, agent.id, [rice])
            await session.commit()
    await escrow.dispatch(session, order.id, agent.id)
    await escrow.arrive(session, order.id, agent.id)
    await escrow.complete(session, order.id, Actor("customer"))
    await session.commit()
    wallet_before = await _balance(acct("agent_wallet", agent.id))

    _, secret = await make_admin(session, "fix-ops@example.com", AdminRole.ops)
    ops = (await sign_in(client, "fix-ops@example.com", secret)).headers
    path = f"/v1/admin/orders/{order.id}/purchases/{rice}/correct"
    lower = await client.post(path, json={"price_kobo": 400, "reason": "typo"}, headers=ops)
    assert (lower.status_code, lower.json()["code"]) == (409, "lower_after_delivery")
    r = await client.post(
        path, json={"price_kobo": 960_000, "quantity_milli": 16_000, "reason": "swapped"}, headers=ops
    )
    assert r.status_code == 200, r.text
    assert (r.json()["from_kobo"], r.json()["to_kobo"]) == (500, 960_000)

    assert await _balance(acct("agent_wallet", agent.id)) == wallet_before + 959_500
    assert await _balance(acct("agent_float", agent.id)) == 0
    assert await _balance(acct("customer_funds", order.id)) == 0
    assert await _balance(acct("adjustments")) == 959_500
    assert db_exec("SELECT price_kobo, quantity_milli FROM order_purchases WHERE id = %s", rice) == [(960_000, 16_000)]
    assert ("purchase.corrected",) in db_exec("SELECT action FROM audit_log")
    assert ("purchase_corrected",) in db_exec("SELECT event FROM order_events WHERE order_id = %s", order.id)


async def test_refund_before_shopping_returns_everything(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, _agent_row = await _funded_and_assigned(client, fake, session)
    await escrow.refund_order(session, order.id, "no_agent", Actor("admin"))
    await session.commit()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("refunded",)]
    assert db_exec("SELECT reason, amount_kobo FROM refunds") == [("no_agent", order.total_kobo)]
    assert db_exec("SELECT DISTINCT status FROM tranches") == [("cancelled",)]


async def test_cancel_stages_free_then_fee_kept_then_help_only(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    """Part B: free before an agent accepts; the payment fee is kept after; no self-cancel
    once shopping starts. The sheet's amounts are what's charged."""
    # Paid, no agent yet: a full refund, Runns absorbs Paystack's fee.
    order, token = await _order(session)
    await _pay(client, fake, token)
    preview = (await client.get(f"/v1/orders/by-token/{token}/cancel-preview")).json()
    assert preview == {"kind": "free", "refund_kobo": order.total_kobo, "fee_kobo": 0}
    assert (await client.post(f"/v1/orders/by-token/{token}/cancel")).status_code == 200
    assert db_exec("SELECT reason, amount_kobo FROM refunds WHERE order_id = %s", order.id) == [
        ("cancelled", order.total_kobo)
    ]

    # An agent accepted: the collection fee is kept as revenue, the rest refunded.
    order, token = await _order(session)
    await _pay(client, fake, token)
    agent = await _agent(session)
    await escrow.assign(session, order.id, agent.id, Actor("system"))
    await session.commit()
    preview = (await client.get(f"/v1/orders/by-token/{token}/cancel-preview")).json()
    assert preview["kind"] == "fee"
    assert preview["fee_kobo"] > 0
    assert preview["refund_kobo"] + preview["fee_kobo"] == order.total_kobo
    assert (await client.post(f"/v1/orders/by-token/{token}/cancel")).status_code == 200
    assert db_exec("SELECT amount_kobo FROM refunds WHERE order_id = %s", order.id) == [(preview["refund_kobo"],)]
    assert db_exec(
        "SELECT e.credit_kobo FROM ledger_entries e JOIN ledger_journals j ON j.id = e.journal_id "
        "JOIN ledger_accounts a ON a.id = e.account_id WHERE j.kind = 'cancel_fee' AND a.code = 'platform_revenue' "
        "AND j.order_id = %s",
        order.id,
    ) == [(preview["fee_kobo"],)]

    # Shopping started: no self-cancel.
    order, agent = await _funded_and_assigned(client, fake, session)
    lat, lng = await _area(session, order)
    await escrow.check_in(session, order.id, agent.id, lat=lat, lng=lng, accuracy_m=10,
                          selfie_media_id=await _selfie(session))  # fmt: skip
    await session.commit()
    await session.refresh(order)
    preview = await cancellation.preview(session, order)
    assert preview.kind == "help"
    with pytest.raises(cancellation.CancelRefused):
        await cancellation.cancel_paid(session, order, Actor("customer"))


# ---- refunds ----


async def _late_refund(client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession) -> tuple[str, Refund]:
    order, token = await _order(session)
    body = (await client.post(f"/v1/orders/by-token/{token}/pay")).json()
    db_exec("UPDATE orders SET payment_expires_at = now() - interval '1 minute' WHERE id = %s", order.id)
    await tasks.expire_payment(str(order.id))
    charge = fake.pay(body["reference"], body["amount_kobo"], channel="bank_transfer", last4=None)
    data = _charge_data(charge.reference, charge.amount_kobo, charge.fee_kobo, "bank_transfer")
    data["authorization"] = {"channel": "bank_transfer"}
    await _webhook(client, "charge.success", data)
    await run_jobs()
    refund = (await session.execute(select(Refund))).scalar_one()
    return token, refund


async def test_a_needs_attention_refund_gets_the_customers_account_and_is_retried(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    token, refund = await _late_refund(client, fake, session)
    await _webhook(client, "refund.needs-attention", {"id": refund.paystack_refund_id, "status": "needs-attention"})
    await run_jobs()
    cards = (await client.get(f"/v1/orders/by-token/{token}/refunds")).json()
    assert cards[0]["needs_account"] is True
    assert cards[0]["status_text"] == "We need your account"

    bad = await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account",
                            json={"bank_code": "001", "account_number": "0123456789"})  # fmt: skip
    assert bad.status_code == 422
    fake.account_names["0123456789"] = "ADA OBI"
    r = await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account",
                          json={"bank_code": "001", "account_number": "0123456789"})  # fmt: skip
    assert r.json() == {"account_name": "ADA OBI", "account_last4": "6789"}
    stored = db_exec("SELECT account_number_enc FROM refunds")[0][0]
    assert "0123456789" not in str(stored)
    r = await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account/confirm")
    assert r.json()["status"] == "processing"
    assert fake.calls[-1][0] == "retry_refund"
    await _webhook(client, "refund.processed", {"id": refund.paystack_refund_id, "status": "processed"})
    await run_jobs()
    assert db_exec("SELECT status, account_number_enc FROM refunds") == [("processed", None)]
    assert await _balance(acct("refunds_payable")) == 0


async def test_outside_the_refund_window_the_money_goes_by_transfer(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    db_exec("UPDATE settings SET value = '{\"card\": 365, \"bank_transfer\": 0, \"ussd\": 0}' "
            "WHERE key = 'refunds.window_days'")  # fmt: skip
    token, refund = await _late_refund(client, fake, session)
    await session.refresh(refund)
    assert (refund.method, refund.status) == ("transfer", "needs_attention")
    fake.account_names["0123456789"] = "ADA OBI"
    await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account",
                      json={"bank_code": "001", "account_number": "0123456789"})  # fmt: skip
    await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account/confirm")
    await run_jobs()
    assert db_exec("SELECT purpose, amount_kobo FROM transfers") == [("refund_fallback", refund.amount_kobo)]
    await _transfer_webhooks(client)
    assert db_exec("SELECT status FROM refunds") == [("processed",)]
    assert ("refund", {"transaction": db_exec("SELECT reference FROM payments")[0][0],
                       "amount": refund.amount_kobo}) not in fake.calls  # fmt: skip


async def test_credit_is_off_by_default() -> None:
    from app.catalog.config_store import default_settings

    assert default_settings().get_bool("refunds.credit_enabled") is False
    assert default_settings().get_str("refunds.default") == "refund"


# ---- float gate ----


async def test_asap_is_offered_only_while_commitments_fit_the_balance(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    fake.balance_kobo = 2_000_000 + 2_000_000  # margin ₦20,000 + one ₦20,000 basket
    order, token = await _order(session)
    assert await same_day_ok(session, 2_000_000)
    await _pay(client, fake, token)
    db_exec("UPDATE orders SET slot_date = NULL WHERE id = %s", order.id)
    float_check.reset_cache()
    assert not await same_day_ok(session, 2_000_000)  # this order's ₦20,000 is now committed
    calls = sum(1 for name, _ in fake.calls if name == "balance")
    await same_day_ok(session)
    await same_day_ok(session)
    assert sum(1 for name, _ in fake.calls if name == "balance") == calls  # cached for a minute


async def test_the_gate_fails_closed_when_paystack_cant_be_reached(fake: FakeGateway, session: AsyncSession) -> None:
    async def down() -> int:
        raise GatewayError("down")

    fake.balance = down  # type: ignore[method-assign]
    assert not await same_day_ok(session)


async def test_with_paystack_test_keys_the_gate_uses_the_test_mode_balance(
    fake: FakeGateway, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test mode never credits a balance (4B, 0.10): the setting stands in; live keys don't."""
    from app.core.config import Settings

    fake.balance_kobo = 0
    test_keys = Settings(payment_provider="paystack", paystack_secret_key="sk_test_x", paystack_public_key="pk_x")
    monkeypatch.setattr(float_check, "get_settings", lambda: test_keys)
    assert await same_day_ok(session, 2_000_000)  # ₦1,000,000 stands in
    db_exec("UPDATE settings SET value = '0' WHERE key = 'float.test_mode_balance_kobo'")
    assert not await same_day_ok(session, 2_000_000)

    live_keys = Settings(payment_provider="paystack", paystack_secret_key="sk_live_x", paystack_public_key="pk_x")
    db_exec("UPDATE settings SET value = '100000000' WHERE key = 'float.test_mode_balance_kobo'")
    monkeypatch.setattr(float_check, "get_settings", lambda: live_keys)
    float_check.reset_cache()
    assert not await same_day_ok(session, 2_000_000)  # the real ₦0 balance


async def test_finance_shows_the_same_day_gate_and_an_owner_records_a_float_topup(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    from app.admin.models import AdminRole
    from tests.factories import make_admin, sign_in

    signed: dict[str, Any] = {}
    for role in (AdminRole.owner, AdminRole.finance):
        email = f"float-{role.value}@example.com"
        _, secret = await make_admin(session, email, role)
        signed[role.value] = (await sign_in(client, email, secret)).headers
    owner, finance = signed["owner"], signed["finance"]

    gate = (await client.get("/v1/admin/finance/same-day", headers=finance)).json()
    assert (gate["available_kobo"], gate["balance_source"], gate["safety_margin_kobo"]) == (
        10_000_000,
        "paystack",
        2_000_000,
    )
    assert gate["committed"] == {"tranches": 0, "refunds": 0, "payouts": 0}
    assert gate["headroom_kobo"] == 8_000_000

    body = {"amount_kobo": 5_000_000, "reference": "dashboard-2026-12-09", "note": "owner top-up"}
    assert (await client.post("/v1/admin/finance/float-topups", json=body, headers=finance)).status_code == 403
    r = await client.post("/v1/admin/finance/float-topups", json=body, headers=owner)
    assert r.status_code == 201, r.text
    assert r.json()["owner_funding_kobo"] == 5_000_000
    again = await client.post("/v1/admin/finance/float-topups", json=body, headers=owner)
    assert again.status_code == 409
    rows = db_exec(
        "SELECT a.code, e.debit_kobo, e.credit_kobo FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id"
        " JOIN ledger_journals j ON j.id = e.journal_id WHERE j.idempotency_key = 'float_topup:dashboard-2026-12-09'"
        " ORDER BY a.code"
    )
    assert rows == [("owner_funding", 0, 5_000_000), ("paystack_balance", 5_000_000, 0)]
    assert "float.topup_recorded" in {a for (a,) in db_exec("SELECT action FROM audit_log")}
    assert (await client.get("/v1/admin/finance/same-day", headers=finance)).json()["owner_funding_kobo"] == 5_000_000


# ---- reconciliation ----


async def test_reconciliation_raises_issues_for_injected_gaps(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    order, token = await _order(session)
    reference = await _pay(client, fake, token)
    db_exec("UPDATE payments SET fee_kobo = fee_kobo + 100")  # our fee is off by ₦1
    fake.sent.append(
        fake.sent[0]
        if fake.sent
        else __import__("app.payments.gateway", fromlist=["x"]).TransferResult("ghost-a1", "TRF", "success", 1000)
    )
    fake.settled.append(Settlement("S1", (order.total_kobo or 0) - 1, None, (reference,)))
    day = datetime.now(UTC).astimezone(LAGOS).date()
    run = await run_recon(session, fake, day)
    await session.commit()
    kinds = {k for (k,) in db_exec("SELECT kind FROM recon_issues")}
    assert {"payment_fee", "transfer_unknown", "balance_drift", "settlement_amount"} <= kinds
    assert run.status == "issues"
    assert db_exec("SELECT count(*) FROM alerts WHERE kind = 'recon_issue'")[0][0] == len(kinds)
    assert db_exec("SELECT settled_at IS NOT NULL FROM payments") == [(True,)]
    again = await run_recon(session, fake, day)
    assert again.id == run.id  # one run per day


# ---- logs ----


async def test_no_secret_or_account_number_reaches_the_logs(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token, refund = await _late_refund(client, fake, session)
    await _webhook(client, "refund.needs-attention", {"id": refund.paystack_refund_id, "status": "needs-attention"})
    await run_jobs()
    fake.account_names["0123456789"] = "ADA OBI"
    await client.post(f"/v1/orders/by-token/{token}/refunds/{refund.id}/account",
                      json={"bank_code": "001", "account_number": "0123456789"})  # fmt: skip
    text = caplog.text
    for secret in (SECRET, "0123456789", _sign(b"{}")):
        assert secret not in text


def test_payout_reserve_stops_at_the_target() -> None:
    from app.catalog.config_store import default_settings

    s = default_settings()
    assert payouts.reserve_for(185_000, 0, s) == 18_500
    assert payouts.reserve_for(185_000, 490_000, s) == 10_000
    assert payouts.reserve_for(185_000, 500_000, s) == 0


async def test_a_wallet_with_nothing_has_no_payout_line(fake: FakeGateway, session: AsyncSession) -> None:
    batch = await payouts.build_batch(session, datetime.now(UTC).date())
    assert batch is not None
    assert batch.status == "done"
    assert (await session.execute(select(PayoutLine))).scalars().all() == []
    with pytest.raises(payouts.PayoutError):
        await payouts.request_withdrawal(session, "agent", uuid.uuid4())


_ = (Payment, Transfer, Tranche, OrderStatus, timedelta)


# ---- admin Finance ----


async def test_admin_finance_roles_actions_and_audit(
    client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession
) -> None:
    from app.admin.models import AdminRole
    from tests.factories import make_admin, sign_in

    _token, refund = await _late_refund(client, fake, session)
    db_exec("UPDATE refunds SET status = 'failed', failure_reason = 'bank said no' WHERE id = %s", refund.id)
    db_exec("INSERT INTO payout_batches (id, day, status) VALUES (gen_random_uuid(), current_date, 'pending_approval')")
    batch_id = db_exec("SELECT id FROM payout_batches")[0][0]
    day = datetime.now(UTC).astimezone(LAGOS).date()
    fake.balance_kobo += 1  # a gap for reconciliation to find
    await run_recon(session, fake, day)
    await session.commit()

    signed: dict[str, Any] = {}
    for role in (AdminRole.ops, AdminRole.finance, AdminRole.support):
        _, secret = await make_admin(session, f"{role.value}@example.com", role)
        signed[role.value] = (await sign_in(client, f"{role.value}@example.com", secret)).headers
    ops, finance, support = signed["ops"], signed["finance"], signed["support"]

    listed = await client.get("/v1/admin/finance/refunds", headers=ops)
    assert [(r["status"], r["order_id"]) for r in listed.json()] == [("failed", str(refund.order_id))]
    assert (await client.get("/v1/admin/finance/refunds", headers=support)).status_code == 403
    assert (await client.post(f"/v1/admin/finance/refunds/{refund.id}/retry", json={}, headers=ops)).status_code == 403
    retried = await client.post(
        f"/v1/admin/finance/refunds/{refund.id}/retry", json={"to_transfer": True}, headers=finance
    )
    assert retried.status_code == 200, retried.text
    assert (retried.json()["status"], retried.json()["method"]) == ("queued", "transfer")

    assert (await client.post(f"/v1/admin/finance/payouts/{batch_id}/approve", headers=ops)).status_code == 403
    approved = await client.post(f"/v1/admin/finance/payouts/{batch_id}/approve", headers=finance)
    assert approved.json()["status"] in ("sending", "done")
    again = await client.post(f"/v1/admin/finance/payouts/{batch_id}/approve", headers=finance)
    assert (again.status_code, again.json()["code"]) == (409, "not_pending")

    recon = (await client.get("/v1/admin/finance/recon", headers=ops)).json()
    issue = next(i for i in recon["issues"] if i["kind"] == "balance_drift")
    path = f"/v1/admin/finance/recon/issues/{issue['id']}/resolve"
    assert (await client.post(path, json={"note": "fee timing"}, headers=ops)).status_code == 403
    resolved = await client.post(path, json={"note": "fee timing"}, headers=finance)
    assert resolved.json()["status"] == "resolved"

    alerts = (await client.get("/v1/admin/alerts", headers=support)).json()
    assert alerts
    acked = await client.post(f"/v1/admin/alerts/{alerts[0]['id']}/ack", headers=ops)
    assert acked.json()["status"] == "acked"

    ledger = (await client.get(f"/v1/admin/orders/{refund.order_id}/ledger", headers=ops)).json()
    assert {j["kind"] for j in ledger["journals"]} >= {"collect", "refund"}
    for j in ledger["journals"]:
        assert sum(e["debit_kobo"] for e in j["entries"]) == sum(e["credit_kobo"] for e in j["entries"])

    actions = {a for (a,) in db_exec("SELECT action FROM audit_log")}
    assert {"refund.retried", "payouts.approved", "recon.issue_resolved", "alert.acked"} <= actions
