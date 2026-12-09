"""Phase 4A agent work through the agent API: accept, start shopping (M1), buy with photos
(M2 releases the next tranche), done shopping, arrive at the gate, complete with the PIN, and
the order settles with a balanced ledger. Also: the PIN locks after wrong tries, skipping,
can't deliver, Call, chat, and a silent agent losing the order before shopping."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.agents import work
from app.agents.auth import issue
from app.agents.models import Agent
from app.core.config import get_settings
from app.dispatch import offers
from app.ledger.service import acct
from app.media import store as media_store
from app.ops.models import Alert
from app.orders import pin as delivery_pin
from app.orders.models import Order, OrderStatus
from app.payments.fake import FakeGateway
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in
from tests.fakes import JPEG, FakeMediaStore
from tests.test_dispatch import _agent, _funded, _real_agents
from tests.test_money import PIN, _area, _balance, _transfer_webhooks, _webhook, fake, run_jobs  # noqa: F401


@pytest.fixture(autouse=True)
def media() -> Iterator[FakeMediaStore]:
    store = FakeMediaStore()
    media_store.use_media_store(store)
    yield store
    media_store.use_media_store(None)


def _auth(agent: Agent) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue(agent, get_settings(), 30).access_token}"}


async def _assigned(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> tuple[Order, Agent, dict[str, str]]:
    _real_agents()
    agent = await _agent(session, "+2348030000101", tier="T0")
    order = await _funded(client, fake, session)
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    await session.commit()
    auth = _auth(agent)
    r = await client.post(f"/v1/agent/offers/{offer.id}/accept", headers=auth)
    assert r.status_code == 200, r.text
    await session.refresh(order)
    return order, agent, auth


async def _photo(client: httpx.AsyncClient, auth: dict[str, str], order: Order, what: str) -> str:
    r = await client.post(
        f"/v1/agent/orders/{order.id}/media/{what}", content=JPEG, headers={**auth, "content-type": "image/jpeg"}
    )
    assert r.status_code == 201, r.text
    return str(r.json()["media_id"])


async def _start(
    client: httpx.AsyncClient, auth: dict[str, str], session: AsyncSession, order: Order
) -> dict[str, Any]:
    lat, lng = await _area(session, order)
    selfie = await _photo(client, auth, order, "selfie")
    r = await client.post(
        f"/v1/agent/orders/{order.id}/check-in",
        json={"selfie_media_id": selfie, "fix": {"lat": lat, "lng": lng, "accuracy_m": 12}},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


def _item(view: dict[str, Any], name: str) -> dict[str, Any]:
    return next(i for i in view["items"] if i["name"].lower().startswith(name))


async def test_an_agent_runs_the_order_to_settled_through_the_app(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, agent, auth = await _assigned(client, fake, session)
    current = (await client.get("/v1/agent/orders/current", headers=auth)).json()
    assert current["status"] == "agent_assigned"
    assert current["delivery"]["landmark"] == PIN["landmark"]
    assert "phone" not in str(current).lower()

    started = await _start(client, auth, session, order)
    assert started["first_tranche_kobo"] == 1_000_000
    assert started["bank_last4"] == "0000"
    await run_jobs()
    assert await _transfer_webhooks(client) == 1

    lat, lng = await _area(session, order)
    fix = {"lat": lat, "lng": lng, "accuracy_m": 10}
    view = started["order"]
    rice = _item(view, "rice")
    r = await client.post(
        f"/v1/agent/orders/{order.id}/purchases",
        json={"item_id": rice["id"], "price_kobo": 960_000, "fix": fix},
        headers=auth,
    )
    assert r.status_code == 422
    assert r.json()["code"] == "photo_required"

    # Outside the market (4B decision 3): no customer OK, the customer is told in the chat.
    r = await client.post(
        f"/v1/agent/orders/{order.id}/approvals", json={"kind": "leave_area", "delta_kobo": 0}, headers=auth
    )
    assert (r.status_code, r.json()["code"]) == (410, "gone")
    r = await client.post(f"/v1/agent/orders/{order.id}/items/{_item(view, 'fish')['id']}/outside-area", headers=auth)
    assert r.status_code == 200, r.text
    notice = db_exec("SELECT body FROM order_messages WHERE order_id = %s AND kind = 'notice'", order.id)[-1][0]
    assert "is buying the fish" in notice
    assert notice.endswith("at a shop outside the market.")
    assert ("left_area",) in db_exec("SELECT event FROM order_events WHERE order_id = %s", order.id)

    # Price and quantity swapped (RN-1009): the app is asked to check, then it's confirmed.
    photo = await _photo(client, auth, order, "item")
    odd = {"item_id": rice["id"], "price_kobo": 500, "quantity_milli": 3_000_000, "photo_media_id": photo, "fix": fix}
    r = await client.post(f"/v1/agent/orders/{order.id}/purchases", json=odd, headers=auth)
    assert (r.status_code, r.json()["code"]) == (409, "check_purchase")
    assert r.json()["detail"].startswith("Check this: ₦5 for 3,000")

    for name, price in (("rice", 960_000), ("fish", 600_000), ("pepper", 370_000)):
        photo = await _photo(client, auth, order, "item")
        r = await client.post(
            f"/v1/agent/orders/{order.id}/purchases",
            json={"item_id": _item(view, name)["id"], "price_kobo": price, "photo_media_id": photo, "fix": fix},
            headers=auth,
        )
        assert r.status_code == 201, r.text
        if name == "rice":
            assert r.json()["released_next"] is True  # 96% of the first ₦10,000 proven
        await run_jobs()
        await _transfer_webhooks(client)
    view = r.json()["order"]
    assert view["items_left"] == 0
    assert view["money"]["released_kobo"] == 2_000_000

    r = await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "out_for_delivery"

    r = await client.post(
        f"/v1/agent/orders/{order.id}/arrive", json={"lat": lat, "lng": lng, "accuracy_m": 10}, headers=auth
    )
    assert r.status_code == 422
    assert r.json()["code"] == "too_far"
    r = await client.post(
        f"/v1/agent/orders/{order.id}/arrive",
        json={"lat": PIN["lat"], "lng": PIN["lng"], "accuracy_m": 10},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    assert r.json()["pin_attempts_left"] == 5

    await session.refresh(order)
    right = delivery_pin.reveal(order)
    assert right is not None
    wrong = f"{(int(right) + 1) % 10_000:04d}"
    r = await client.post(f"/v1/agent/orders/{order.id}/complete", json={"pin": wrong}, headers=auth)
    assert r.status_code == 422
    assert r.json()["attempts_left"] == 4
    r = await client.post(f"/v1/agent/orders/{order.id}/complete", json={"pin": right}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"

    await run_jobs()
    for refund_id, _, amount in fake.refunded:
        await _webhook(client, "refund.processed", {"id": refund_id, "status": "processed", "amount": amount})
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("settled",)]
    assert await _balance(acct("agent_wallet", agent.id)) > 0
    assert db_exec(
        "SELECT count(*) FROM (SELECT journal_id FROM ledger_entries GROUP BY journal_id "
        "HAVING sum(debit_kobo) <> sum(credit_kobo)) x"
    ) == [(0,)]
    history = (await client.get("/v1/agent/orders", headers=auth)).json()
    assert [h["code"] for h in history["items"]] == [order.code]
    assert history["items"][0]["earned_kobo"] > 0

    home = (await client.get("/v1/agent/home", headers=auth)).json()
    assert home["current"] is None
    assert home["earned_today_kobo"] == history["items"][0]["earned_kobo"]
    assert (home["completed_orders"], home["next_tier"], home["next_tier_orders"]) == (1, "T1", 15)
    wallet = (await client.get("/v1/agent/wallet", headers=auth)).json()
    assert wallet["available_kobo"] == await _balance(acct("agent_wallet", agent.id))
    assert wallet["goods_money_kobo"] == 0
    tx = (await client.get("/v1/agent/wallet/transactions", headers=auth)).json()
    assert sum(t["amount_kobo"] for t in tx["items"]) == wallet["available_kobo"]

    preview = (await client.post("/v1/agent/withdrawals?preview=1", headers=auth)).json()
    assert preview["status"] == "preview"
    assert preview["fee_kobo"] > 0  # the transfer fee shows first
    assert preview["net_kobo"] == preview["gross_kobo"] - preview["reserve_kobo"] - preview["fee_kobo"]
    r = await client.post("/v1/agent/withdrawals", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["net_kobo"] == preview["net_kobo"]
    assert (await client.post("/v1/agent/withdrawals", headers=auth)).status_code == 409


async def test_the_pin_locks_after_wrong_tries_and_cant_deliver_waits(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _agent_unused, auth = await _assigned(client, fake, session)
    view = (await _start(client, auth, session, order))["order"]
    for item in view["items"]:
        r = await client.post(
            f"/v1/agent/orders/{order.id}/items/{item['id']}/skip", json={"reason": "none left"}, headers=auth
        )
        assert r.status_code == 200, r.text
    assert r.json()["items_left"] == 0
    assert (await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)).status_code == 200
    fix = {"lat": PIN["lat"], "lng": PIN["lng"], "accuracy_m": 10}
    assert (await client.post(f"/v1/agent/orders/{order.id}/arrive", json=fix, headers=auth)).status_code == 200

    r = await client.post(f"/v1/agent/orders/{order.id}/cant-deliver", json={"reason": "not_answering"}, headers=auth)
    assert r.status_code == 409
    assert r.json()["code"] == "wait"
    # Unsafe or can't find the place: no wait at the gate (4B Part A board).
    r = await client.post(f"/v1/agent/orders/{order.id}/cant-deliver", json={"reason": "unsafe"}, headers=auth)
    assert r.status_code == 204, r.text
    assert (
        "isn't safe" in (await session.execute(select(Alert.message).where(Alert.kind == "cant_deliver"))).scalar_one()
    )

    await session.refresh(order)
    wrong = f"{(int(delivery_pin.reveal(order) or '0') + 1) % 10_000:04d}"
    codes = [
        (await client.post(f"/v1/agent/orders/{order.id}/complete", json={"pin": wrong}, headers=auth)).status_code
        for _ in range(6)
    ]
    assert codes == [422, 422, 422, 422, 423, 423]
    alert = (await session.execute(select(Alert).where(Alert.kind == "pin_locked"))).scalar_one()
    assert alert.severity == "critical"

    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(client, admin.email, secret)).access_token}"}
    live = (await client.get("/v1/admin/live", headers=ops)).json()
    assert [(o["code"], o["pin_locked"]) for o in live["orders"]] == [(order.code, True)]
    assert live["agents"][0]["on_order"] == order.code
    r = await client.post(f"/v1/admin/orders/{order.id}/unlock-pin", headers=ops)
    assert r.status_code == 200, r.text
    assert db_exec("SELECT count(*) FROM audit_log WHERE action = 'order.pin_unlocked'") == [(1,)]
    r = await client.post(f"/v1/agent/orders/{order.id}/complete", json={"pin": wrong}, headers=auth)
    assert r.json()["attempts_left"] == 4  # unlocked with fresh tries

    db_exec("UPDATE orders SET arrived_at = now() - interval '11 minutes' WHERE id = %s", order.id)
    r = await client.post(f"/v1/agent/orders/{order.id}/cant-deliver", json={"reason": "not_answering"}, headers=auth)
    assert r.status_code == 204
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("arrived",)]


async def test_call_and_chat_for_the_assigned_agent_only(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _agent_unused, auth = await _assigned(client, fake, session)
    r = await client._transport.handle_async_request(  # httpx can't follow a tel: Location
        client.build_request("GET", f"/v1/agent/orders/{order.id}/call", headers=auth)
    )
    await r.aread()
    assert r.status_code == 302
    assert r.headers["location"].startswith("tel:+234")
    link = (await client.post(f"/v1/agent/orders/{order.id}/call-link", headers=auth)).json()
    assert "+234" not in str(link)
    r = await client._transport.handle_async_request(client.build_request("GET", link["url"]))
    await r.aread()
    assert r.status_code == 302
    assert r.headers["location"].startswith("tel:+234")
    r = await client.post(
        f"/v1/agent/orders/{order.id}/messages", json={"body": "On my way", "client_id": "agent-msg-1"}, headers=auth
    )
    assert r.status_code == 201, r.text
    assert r.json()["sender"] == "agent"

    other = await _agent(session, "+2348030000199")
    r = await client.get(f"/v1/agent/orders/{order.id}/messages", headers=_auth(other))
    assert r.status_code == 404


async def test_a_silent_agent_loses_the_order_before_shopping(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _agent_unused, _ = await _assigned(client, fake, session)
    later = datetime.now(UTC) + timedelta(minutes=10)
    assert await work.unassign_silent(session, now=later) == 1
    await session.commit()
    await session.refresh(order)
    assert order.status == OrderStatus.funded
    assert order.agent_id is None
    assert db_exec("SELECT count(*) FROM tranches WHERE order_id = %s", order.id) == [(0,)]
    assert db_exec(
        "SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'dispatch.offer_next' AND status = 'todo'"
    ) == [(2,)]  # at pay, and again now


async def test_the_customer_sees_the_pin_only_at_the_gate(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _agent_unused, auth = await _assigned(client, fake, session)
    token = order.token  # type: ignore[attr-defined]
    track = (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert track["agent"]["first_name"] == "Agent"
    assert (track["cancel_kind"], track["can_cancel"]) == ("fee", True)
    assert track["delivery_pin"] is None

    view = (await _start(client, auth, session, order))["order"]
    for item in view["items"]:
        await client.post(f"/v1/agent/orders/{order.id}/items/{item['id']}/skip", headers=auth)
    await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)
    track = (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()
    assert (track["cancel_kind"], track["can_cancel"]) == ("help", False)
    assert track["delivery_pin"] is None  # the agent is still at the market

    fix = {"lat": PIN["lat"], "lng": PIN["lng"], "accuracy_m": 10}
    await client.post("/v1/agent/presence", json=fix, headers=auth)
    track = (await client.get(f"/v1/orders/by-token/{token}/tracking")).json()
    await session.refresh(order)
    assert track["delivery_pin"] == delivery_pin.reveal(order)  # close enough to show it

    r = await client.post(
        f"/v1/orders/by-token/{token}/push-subscriptions",
        json={"endpoint": "https://push.example/customer", "p256dh": "k" * 20, "auth": "a" * 10},
    )
    assert r.status_code == 204
    assert db_exec("SELECT owner_type FROM push_subscriptions") == [("order",)]
