"""Phase 4A dispatch: presence and going offline, the real directory (fresh, online, free,
tier, vehicle), offers one at a time with expiry and decline, accept under lock (409 for a
second or late accept), and the refund when no agent is free."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.auth import issue
from app.agents.models import Agent
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint
from app.core.config import get_settings
from app.core.security import encrypt_field
from app.customers.sms import FakeSms
from app.dispatch import offers, presence
from app.dispatch.directory import DbAgentDirectory, DbSupplyCheck
from app.dispatch.models import DispatchOffer, RiderPosition
from app.notify import service as notices
from app.notify import texts
from app.notify.models import Notification
from app.notify.push import FakePush
from app.orders.models import Order, OrderStatus
from app.orders.service import OrderService
from app.orders.slots import is_today, offer_from
from app.payments.fake import FakeGateway
from app.payments.models import TransferRecipient
from tests.conftest import db_exec
from tests.test_money import PIN, _order, _pay, fake  # noqa: F401  (fake is a fixture)

NEAR = (5.0380, 7.9130)  # a few metres from the delivery pin


def _real_agents() -> None:
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.order_real_agents'")


async def _agent(
    session: AsyncSession,
    phone: str,
    *,
    vehicle: str = "bicycle",
    tier: str = "T2",
    at: tuple[float, float] | None = NEAR,
    online: bool = True,
) -> Agent:
    agent = Agent(
        phone_e164=phone, display_name=f"Agent {phone[-4:]}", first_name="Agent", last_name=phone[-4:],
        status="active", transport_mode=vehicle, tier=tier, channel="pwa",
    )  # fmt: skip
    session.add(agent)
    await session.flush()
    session.add(
        TransferRecipient(
            owner_type="agent", owner_id=agent.id, bank_code="058", account_last4="0000",
            account_number_enc=encrypt_field("0000000000"), account_name="AGENT", recipient_code=f"RCP_{phone[-4:]}",
        )
    )  # fmt: skip
    if at is not None:
        await presence.set_online(session, agent, True, lat=at[0], lng=at[1], accuracy_m=10)
    agent.online = online
    await session.commit()
    return agent


async def _funded(client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession) -> Order:  # noqa: F811
    order, token = await _order(session)
    await _pay(client, fake, token)
    await session.refresh(order)
    assert order.status == OrderStatus.funded
    order.token = token  # type: ignore[attr-defined]  # the customer's link, for the tracking checks
    return order


def test_today_and_book_ahead_timing() -> None:
    assert is_today(None)
    assert is_today("now")
    assert is_today("today-afternoon")
    assert not is_today("morning")


async def test_book_ahead_offers_start_before_the_slot(session: AsyncSession, fake: FakeGateway) -> None:  # noqa: F811
    settings = await load_settings(session)
    day = datetime(2026, 12, 9).date()
    at = offer_from("morning", day, settings, 60)
    assert at is not None
    # morning is by 13:00 Lagos; less 20 min shopping, less the 60 min lead = 11:40 Lagos (10:40 UTC)
    assert at.astimezone(UTC) == datetime(2026, 12, 9, 10, 40, tzinfo=UTC)
    assert offer_from("today-morning", day, settings, 60) is None


async def test_directory_lists_only_fresh_online_free_agents_with_the_right_vehicle(
    session: AsyncSession,
    fake: FakeGateway,  # noqa: F811
) -> None:
    good = await _agent(session, "+2348030000001")
    await _agent(session, "+2348030000002", vehicle="motorbike")
    await _agent(session, "+2348030000003", online=False)
    await _agent(session, "+2348030000004", tier="T0")  # can't carry a big basket
    stale = await _agent(session, "+2348030000005")
    db_exec("UPDATE rider_presence SET at = now() - interval '15 minutes' WHERE agent_id = %s", stale.id)
    busy = await _agent(session, "+2348030000006")
    other, _ = await _order(session)
    db_exec("UPDATE orders SET agent_id = %s, status = 'shopping' WHERE id = %s", busy.id, other.id)

    found = await DbAgentDirectory(session).candidates(GeoPoint(*NEAR), "bicycle", basket_kobo=6_000_000)
    assert [c.ref for c in found] == [str(good.id)]
    assert found[0].photo_public_id is None  # the KYC selfie is private

    assert await presence.go_offline_stale(session) == 1
    await session.commit()
    await session.refresh(stale)
    assert stale.online is False


async def test_offers_skip_agents_beyond_the_vehicle_distance_cap(
    session: AsyncSession,
    fake: FakeGateway,  # noqa: F811
) -> None:
    near = await _agent(session, "+2348030000011")
    await _agent(session, "+2348030000012", at=(5.30, 8.20))  # about 40 km away: past the bicycle cap
    order, _ = await _order(session)
    ranked = await OrderService(session, agents=DbAgentDirectory(session)).rank_for(order, "bicycle")
    assert [m.candidate.ref for m in ranked] == [str(near.id)]


async def test_customer_sms_waits_for_unread_and_stops_at_the_cap(
    session: AsyncSession,
    fake: FakeGateway,  # noqa: F811
) -> None:
    order, _ = await _order(session)
    text = FakeSms()
    data = {"agent": "Emem", "code": order.code, "item": "rice", "minutes": 10}

    async def notice(kind: str = "approval_needed") -> uuid.UUID:
        row = await notices.queue(session, "customer", order.customer_id, kind, data, order_id=order.id)
        assert (
            await notices.deliver(session, row.id, push=FakePush(enabled=False), sms=text) == "skipped"
        )  # no push: the SMS waits
        await session.commit()
        return row.id

    # No SMS at once: it waits notify.sms_after_seconds for the customer to open the page.
    first = await notice()
    assert text.sent == []
    jobs = db_exec(
        "SELECT scheduled_at FROM procrastinate_jobs WHERE task_name = 'notify.sms_fallback' ORDER BY id DESC LIMIT 1"
    )
    wait = jobs[0][0] - datetime.now(UTC)  # the app's clock, not the database's
    assert timedelta(seconds=100) < wait <= timedelta(seconds=120)
    # Opened in time: nothing is sent.
    await notices.mark_read(session, order.id, "customer")
    assert await notices.sms_fallback(session, first, sms=text) is False

    # Unread: one SMS each, at most notify.max_sms_per_order (2) for the order.
    sent = [await notices.sms_fallback(session, await notice(), sms=text) for _ in range(3)]
    assert sent == [True, True, False]
    assert len(text.sent) == 2
    # Order progress never goes by SMS, only money and must-not-miss alerts (notify.sms_kinds).
    db_exec("DELETE FROM notifications WHERE channel = 'sms'")
    assert await notices.sms_fallback(session, await notice("agent_accepted"), sms=text) is False
    assert len(text.sent) == 2


async def test_going_online_accepts_a_rough_indoor_fix_but_not_a_vague_one(session: AsyncSession) -> None:
    """Going online only matches nearby orders, so an indoor fix (about 150 m) is enough;
    the strict 50 m stays for the market check-in and Arrive."""
    agent = await _agent(session, "+2348030000031", at=None, online=False)
    with pytest.raises(presence.PresenceError) as refused:
        await presence.set_online(session, agent, True, lat=NEAR[0], lng=NEAR[1], accuracy_m=250)
    assert refused.value.code == "location_weak"
    assert agent.online is False
    await presence.set_online(session, agent, True, lat=NEAR[0], lng=NEAR[1], accuracy_m=150)
    assert agent.online is True
    settings = await load_settings(session)
    assert settings.get_int("agents.online_max_accuracy_m") == 200
    assert settings.get_int("escrow.m1_max_accuracy_m") == 50


async def test_presence_samples_breadcrumbs_only_during_an_order(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    _real_agents()
    agent = await _agent(session, "+2348030000011")
    assert await presence.report(session, agent, lat=NEAR[0], lng=NEAR[1], accuracy_m=8) is False
    order = await _funded(client, fake, session)
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    await offers.accept(session, agent, offer.id)
    now = datetime.now(UTC) + timedelta(seconds=1)
    assert await presence.report(session, agent, lat=NEAR[0], lng=NEAR[1], accuracy_m=8, now=now) is True
    soon = now + timedelta(seconds=5)
    assert await presence.report(session, agent, lat=NEAR[0], lng=NEAR[1], accuracy_m=8, now=soon) is False
    await session.commit()
    assert len((await session.execute(select(RiderPosition))).scalars().all()) == 1


async def test_offers_go_one_at_a_time_then_accept_wins_once(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    _real_agents()
    first = await _agent(session, "+2348030000021", at=NEAR)
    second = await _agent(session, "+2348030000022", at=(5.0400, 7.9150))
    order = await _funded(client, fake, session)
    jobs = db_exec("SELECT task_name FROM procrastinate_jobs WHERE task_name = 'dispatch.offer_next'")
    assert jobs == [("dispatch.offer_next",)]  # deferred at pay

    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    assert offer.agent_id == first.id  # the closest first
    assert await offers.offer_next(session, order.id) is None  # one open offer at a time
    await session.commit()

    view = await offers.current(session, first)
    assert view is not None
    assert view.earn_kobo > 0
    assert view.item_count == 3
    assert PIN["landmark"] not in repr(view)
    # The offer screen shows the delivery area ("Deliver to Ewet Housing", board agent-offer);
    # `near` (the nearest market) is for job alerts only (founder, 11 Dec 2026).
    assert view.area == await offers.delivery_area(session, order)
    assert view.near.endswith(" market")
    alert = (await session.execute(select(Notification).where(Notification.kind == "offer"))).scalar_one()
    assert alert.recipient_id == first.id
    assert (alert.data["code"], alert.data["near"], alert.data["area"]) == (order.code, view.near, view.area)
    _title, push_body, _sms = texts.render(texts.AGENT, "offer", alert.data)
    assert push_body.startswith(f"Near {view.near}. You earn ₦")  # the push/SMS job alert carries `near`

    await offers.decline(session, first, offer.id)
    await session.commit()
    nxt = (await session.execute(select(DispatchOffer).where(DispatchOffer.status == "offered"))).scalar_one()
    assert nxt.agent_id == second.id

    web = {"Authorization": f"Bearer {issue(second, get_settings(), 30).access_token}"}
    r = await client.get("/v1/agent/offers/current", headers=web)
    assert r.status_code == 200, r.text
    assert r.json()["deliver"] == "scheduled"
    # Found on a 5-minute-old location (screen locked): Accept needs a fresh one (0.12).
    db_exec("UPDATE rider_presence SET at = now() - interval '5 minutes' WHERE agent_id = %s", second.id)
    r = await client.post(f"/v1/agent/offers/{nxt.id}/accept", headers=web)
    assert (r.status_code, r.json()["code"]) == (422, "location_needed")
    fix = {"lat": PIN["lat"], "lng": PIN["lng"], "accuracy_m": 20}
    r = await client.post(f"/v1/agent/offers/{nxt.id}/accept", headers=web, json={"fix": fix})
    assert r.status_code == 200, r.text
    assert r.json()["code"] == order.code
    r = await client.post(f"/v1/agent/offers/{nxt.id}/accept", headers=web)
    assert r.status_code == 409
    assert r.json()["code"] == "offer_taken"
    await session.refresh(order)
    assert order.status == OrderStatus.agent_assigned
    assert order.agent_id == second.id
    assert (await client.get("/v1/agent/offers/current", headers=web)).status_code == 204


async def test_a_late_accept_is_refused_and_expiry_moves_on(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    _real_agents()
    late = await _agent(session, "+2348030000031")
    order = await _funded(client, fake, session)
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    await session.commit()
    offer_id, order_id, after = offer.id, order.id, offer.expires_at + timedelta(seconds=1)
    with pytest.raises(offers.OfferError) as refused:
        await offers.accept(session, late, offer_id, now=after)
    assert refused.value.code == "offer_expired"
    await session.rollback()
    assert await offers.expire(session, offer_id, now=after) is True
    await session.commit()
    order = await session.get_one(Order, order_id)
    # Nobody else is near: the order is refunded and the customer told.
    assert order.status == OrderStatus.refunded
    kinds = set((await session.execute(select(Notification.kind))).scalars())
    assert "no_agent" in kinds


async def test_supply_check_today_needs_an_online_agent(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    order, _ = await _order(session)  # confirmed with the samples
    _real_agents()
    assert (await DbSupplyCheck(session).check(order)).available is False  # Book ahead, nobody active
    await _agent(session, "+2348030000041", online=False)
    assert (await DbSupplyCheck(session).check(order)).available is True  # online not needed to book ahead
    order.slot_key = "now"
    result = await DbSupplyCheck(session).check(order)
    assert result.available is False
    assert result.reason == "no_agent_now"


async def test_near_names_the_buy_from_place_else_the_nearest_active_market(session: AsyncSession) -> None:
    from app.catalog.models import Market
    from app.catalog.seed import run_seed

    await run_seed(session, get_settings())
    await session.commit()
    by_itam = Order(details={"delivery": {"lat": 5.0452, "lng": 7.9012, "landmark": "Blue gate"}})
    assert await offers.near_label(session, by_itam) == "Itam market"
    by_andem = Order(details={"delivery": {"lat": 5.0286, "lng": 7.9224}})
    assert await offers.near_label(session, by_andem) == "Akpan Andem market"
    named = Order(
        details={
            "delivery": {"lat": 5.0452, "lng": 7.9012},
            "buy_from": {"lat": 5.03, "lng": 7.93, "label": "Ibom Plaza"},
        }
    )
    assert await offers.near_label(session, named) == "Ibom Plaza"
    assert await offers.near_label(session, Order(details={})) == "the market"
    for market in (await session.execute(select(Market))).scalars():
        market.status, market.is_active = "pending", False
    await session.flush()
    assert await offers.near_label(session, by_itam) == "the market"  # never the city or the landmark
