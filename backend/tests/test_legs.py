"""Phase 4B legs (spec §3.2): one shop_deliver leg per order that follows the order until a
split; the custodian is the shopping agent until a deliver leg takes over."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.dispatch import offers, presence
from app.ledger.service import acct
from app.media import store as media_store
from app.orders import legs
from app.orders import pin as delivery_pin
from app.payments.fake import FakeGateway
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in
from tests.fakes import FakeMediaStore
from tests.test_agent_work import _assigned, _auth, _start
from tests.test_dispatch import _agent, _funded, _real_agents
from tests.test_money import PIN, _balance, fake, run_jobs  # noqa: F401


@pytest.fixture(autouse=True)
def media() -> Iterator[FakeMediaStore]:
    store = FakeMediaStore()
    media_store.use_media_store(store)
    yield store
    media_store.use_media_store(None)


def _leg(order_id: object) -> list[tuple[object, ...]]:
    return db_exec(
        "SELECT kind, status, agent_id, accepted_at IS NOT NULL, shopping_fee_kobo > 0, delivery_fee_kobo > 0 "
        "FROM order_legs WHERE order_id = %s",
        order_id,
    )


async def test_the_one_leg_follows_the_order(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, agent, auth = await _assigned(client, fake, session)
    assert _leg(order.id) == [("shop_deliver", "accepted", agent.id, True, True, True)]
    await _start(client, auth, session, order)
    assert _leg(order.id)[0][:3] == ("shop_deliver", "in_progress", agent.id)
    await session.refresh(order)
    assert await legs.custodian(session, order) == agent.id
    assert not legs.is_split(await legs.for_order(session, order.id))


# ~0.9 km from the customer: within dispatch.split_walker_radius_m of the delivery (no place named).
ITAM = (5.0420, 7.9060)


def _split_on() -> None:
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.order_split_legs'")


async def test_a_walker_shops_and_a_rider_delivers_with_the_handoff_code(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    """§3.3–§3.8 end to end: no bicycle rider free, so a walker near the market gets a shopping-only
    offer; after Done shopping the order waits for a rider, who picks up with the code, delivers,
    and both are paid at completion with a balanced journal."""
    _real_agents()
    _split_on()
    rider = await _agent(session, "+2348030000201", vehicle="bicycle", online=False)  # Book ahead supply
    walker = await _agent(session, "+2348030000202", vehicle="walker", tier="T2", at=ITAM)
    order = await _funded(client, fake, session)
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    assert offer.agent_id == walker.id
    await session.commit()
    current = (await client.get("/v1/agent/offers/current", headers=_auth(walker))).json()
    assert current["kind"] == "shop"
    assert db_exec("SELECT kind, vehicle_class FROM order_legs WHERE order_id = %s ORDER BY seq", order.id) == [
        ("shop", "walker"),
        ("deliver", "bicycle"),
    ]
    auth = _auth(walker)
    assert (await client.post(f"/v1/agent/offers/{offer.id}/accept", headers=auth)).status_code == 200
    view = (await _start(client, auth, session, order))["order"]
    for item in view["items"]:
        r = await client.post(f"/v1/agent/orders/{order.id}/items/{item['id']}/skip", json={}, headers=auth)
        assert r.status_code == 200, r.text
    r = await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "shopping"  # no dispatch: waiting for a rider
    handoff = r.json()["handoff"]
    assert (handoff["role"], handoff["stage"]) == ("shopper", "finding_rider")
    code = handoff["code"]
    assert code is not None
    assert len(code) == 4

    # The rider comes online; the rider offer goes out and is accepted.
    await presence.set_online(session, rider, True, lat=ITAM[0], lng=ITAM[1], accuracy_m=10)
    await session.commit()
    await run_jobs()
    rider_auth = _auth(rider)
    current = (await client.get("/v1/agent/offers/current", headers=rider_auth)).json()
    assert (current["kind"], current["item_count"]) == ("deliver", 3)  # the load
    assert (await client.post(f"/v1/agent/offers/{current['id']}/accept", headers=rider_auth)).status_code == 200
    seen = (await client.get(f"/v1/agent/orders/{order.id}", headers=rider_auth)).json()
    assert (seen["handoff"]["role"], seen["handoff"]["code"], seen["delivery"]) == ("rider", None, None)
    assert seen["money"]["bank_last4"] is None
    shopper_view = (await client.get(f"/v1/agent/orders/{order.id}", headers=auth)).json()
    assert shopper_view["handoff"]["stage"] == "rider_coming"

    wrong = f"{(int(code) + 1) % 10_000:04d}"
    r = await client.post(f"/v1/agent/orders/{order.id}/pickup", json={"code": wrong}, headers=rider_auth)
    assert (r.status_code, r.json()["attempts_left"]) == (422, 4)
    r = await client.post(f"/v1/agent/orders/{order.id}/pickup", json={"code": code}, headers=rider_auth)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "out_for_delivery"
    assert r.json()["delivery"] is not None
    assert ("handoff",) in db_exec("SELECT event FROM order_events WHERE order_id = %s", order.id)
    await session.refresh(order)
    assert await legs.custodian(session, order) == rider.id
    # The walker is free again; the shopper can no longer act on the delivery.
    r = await client.post(f"/v1/agent/orders/{order.id}/arrive", json=_fix(PIN), headers=auth)
    assert r.status_code == 404

    r = await client.post(f"/v1/agent/orders/{order.id}/arrive", json=_fix(PIN), headers=rider_auth)
    assert r.status_code == 200, r.text
    await session.refresh(order)
    r = await client.post(
        f"/v1/agent/orders/{order.id}/complete", json={"pin": delivery_pin.reveal(order)}, headers=rider_auth
    )
    assert r.status_code == 200, r.text
    paid = dict(db_exec(
        "SELECT a.code, e.credit_kobo FROM ledger_entries e JOIN ledger_journals j ON j.id = e.journal_id "
        "JOIN ledger_accounts a ON a.id = e.account_id WHERE j.idempotency_key = %s AND e.credit_kobo > 0",
        f"complete:{order.id}",
    ))  # fmt: skip
    assert paid[acct("agent_wallet", rider.id)] > 0  # the delivery leg (100% of the delivery fee)
    assert paid[acct("agent_wallet", walker.id)] > 0  # the shopping leg
    assert await _balance(acct("agent_wallet", rider.id)) == paid[acct("agent_wallet", rider.id)]
    assert db_exec(
        "SELECT count(*) FROM (SELECT journal_id FROM ledger_entries GROUP BY journal_id "
        "HAVING sum(debit_kobo) <> sum(credit_kobo)) x"
    ) == [(0,)]
    assert db_exec("SELECT kind, status FROM order_legs WHERE order_id = %s ORDER BY seq", order.id) == [
        ("shop", "done"),
        ("deliver", "done"),
    ]


async def test_nobody_accepts_the_delivery_alerts_ops_and_never_refunds(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    _real_agents()
    _split_on()
    await _agent(session, "+2348030000301", vehicle="bicycle", online=False)
    walker = await _agent(session, "+2348030000302", vehicle="walker", tier="T2", at=ITAM)
    order = await _funded(client, fake, session)
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    await session.commit()
    auth = _auth(walker)
    assert (await client.post(f"/v1/agent/offers/{offer.id}/accept", headers=auth)).status_code == 200
    view = (await _start(client, auth, session, order))["order"]
    for item in view["items"]:
        await client.post(f"/v1/agent/orders/{order.id}/items/{item['id']}/skip", json={}, headers=auth)
    assert (await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)).status_code == 200
    await run_jobs()
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("shopping",)]
    assert db_exec("SELECT kind, severity FROM alerts WHERE kind = 'rider_not_found'") == [
        ("rider_not_found", "critical")
    ]
    seen = (await client.get(f"/v1/agent/orders/{order.id}", headers=auth)).json()
    assert seen["handoff"]["stage"] == "no_rider"

    # Ops let the foot agent deliver: they hold the bags and get the delivery fee too.
    from app.admin.models import AdminRole
    from tests.factories import make_admin, sign_in

    admin, secret = await make_admin(session, "legs-ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(client, admin.email, secret)).access_token}"}
    leg_id = db_exec("SELECT id FROM order_legs WHERE order_id = %s AND kind = 'deliver'", order.id)[0][0]
    r = await client.post(f"/v1/admin/orders/{order.id}/legs/{leg_id}/assign-to-shopper", headers=ops)
    assert r.status_code == 200, r.text
    assert db_exec("SELECT status::text FROM orders WHERE id = %s", order.id) == [("out_for_delivery",)]
    assert ("order.leg_assign_to_shopper",) in db_exec("SELECT action FROM audit_log")
    await session.refresh(order)
    assert await legs.custodian(session, order) == walker.id


def _fix(spot: dict[str, object]) -> dict[str, object]:
    return {"lat": spot["lat"], "lng": spot["lng"], "accuracy_m": 10}


async def test_done_shopping_waits_for_start_delivery_and_ops_hear_when_it_is_late(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    """Decision 10: with the handshake on, Done shopping doesn't dispatch. The customer sees when
    the delivery starts (no live map); the deadline alerts ops once; Start delivery sends it out."""
    from app.agents import work

    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.start_delivery_handshake'")
    order, _, auth = await _assigned(client, fake, session)
    view = (await _start(client, auth, session, order))["order"]
    for item in view["items"]:
        r = await client.post(f"/v1/agent/orders/{order.id}/items/{item['id']}/skip", json={}, headers=auth)
        assert r.status_code == 200, r.text
    r = await client.post(f"/v1/agent/orders/{order.id}/done-shopping", headers=auth)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["start_by"] is not None) == ("shopping", True)
    assert _leg(order.id)[0][:2] == ("shop_deliver", "ready")
    tracking = (await client.get(f"/v1/orders/by-token/{order.token}/tracking")).json()  # type: ignore[attr-defined]
    assert tracking["start_by"] is not None
    assert tracking["agent_position"] is None  # no live map until the agent sets off
    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(client, admin.email, secret)).access_token}"}
    live = (await client.get("/v1/admin/live", headers=ops)).json()
    assert live["orders"][0]["label"].startswith("Bought · starts by ")

    # The deadline passes: ops are alerted once.
    (leg_id,) = db_exec("SELECT id FROM order_legs WHERE order_id = %s", order.id)[0]
    for _ in range(2):
        await work.start_delivery_due(session, leg_id)
    await session.commit()
    assert db_exec("SELECT count(*) FROM alerts WHERE kind = 'start_delivery_late' AND status = 'open'") == [(1,)]

    r = await client.post(f"/v1/agent/orders/{order.id}/start-delivery", headers=auth)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["start_by"]) == ("out_for_delivery", None)
    assert _leg(order.id)[0][:2] == ("shop_deliver", "in_progress")
    r = await client.post(f"/v1/agent/orders/{order.id}/start-delivery", headers=auth)
    assert (r.status_code, r.json()["code"]) == (409, "wrong_status")
    await work.start_delivery_due(session, leg_id)  # already on its way: nothing more
    assert db_exec("SELECT count(*) FROM alerts WHERE kind = 'start_delivery_late'") == [(1,)]
