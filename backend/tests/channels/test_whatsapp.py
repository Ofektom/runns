"""The WhatsApp channel end to end: signed webhook -> stored event -> job -> engine ->
outbox -> send job -> (mocked) Graph, plus statuses, dedupe, windows and handover."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import orjson
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.price_index import invalidate_cache
from app.catalog.seed import run_seed
from app.channels.whatsapp import simulate as sim
from app.channels.whatsapp.client import GraphClient
from app.channels.whatsapp.models import WaMessage, WaWebhookEvent
from app.channels.whatsapp.outbox import WhatsAppAdapter, send_message
from app.channels.whatsapp.processor import process_event
from app.conversation.models import Conversation
from app.conversation.runner import Runner
from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.customers.models import Customer
from app.orders.models import Order, OrderStatus
from app.parsing.speech import FakeSpeech, Transcript
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in

SECRET = "test-app-secret"
PHONE_ID = "100000000000001"
GRAPH = f"https://graph.facebook.com/v23.0/{PHONE_ID}/messages"
CUSTOMER = "2348031234567"
PIN = (5.0377, 7.9128)
LAGOS = (6.45, 3.39)


def wa_settings(**overrides: Any) -> Settings:
    base = get_settings().model_dump()
    base.update(
        wa_app_secret=SECRET,
        wa_verify_token="verify-me",
        wa_access_token="token",
        wa_phone_number_id=PHONE_ID,
        wa_business_account_id="waba",
        web_public_url="https://runns.example",
        speech_provider="off",
        parser_provider="off",
    )
    base.update(overrides)
    return Settings(**base)


SETTINGS = wa_settings()


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
async def wa_client() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


class FakeGraph:
    """respx routes for the Graph API; records what was sent."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.router = router
        self.sent: list[dict[str, Any]] = []
        self.reads: list[str] = []
        router.post(GRAPH).mock(side_effect=self._messages)

    def _messages(self, request: httpx.Request) -> httpx.Response:
        body = orjson.loads(request.content)
        if body.get("status") == "read":
            self.reads.append(body["message_id"])
            return httpx.Response(200, json={"success": True})
        self.sent.append(body)
        return httpx.Response(200, json={"messages": [{"id": f"wamid.OUT{len(self.sent)}"}]})

    def bodies(self) -> list[str]:
        out = []
        for m in self.sent:
            out.append(m["text"]["body"] if m["type"] == "text" else m["interactive"]["body"]["text"])
        return out


@pytest.fixture
def graph() -> AsyncIterator[FakeGraph]:
    with respx.mock(assert_all_called=False) as router:
        router.route(host="testserver").pass_through()
        yield FakeGraph(router)


async def post(client: httpx.AsyncClient, *messages: dict[str, Any], **kw: Any) -> httpx.Response:
    raw, headers = sim.signed(sim.envelope(messages=list(messages), **kw), SECRET)
    return await client.post("/v1/webhooks/whatsapp", content=raw, headers=headers)


async def run_jobs(*, speech: Any = None, timers: bool = False, settings: Settings = SETTINGS) -> int:
    """Run queued WhatsApp and conversation jobs in order, as the worker would (timers only on request)."""
    done = 0
    while True:
        rows = db_exec(
            "SELECT id, task_name, args FROM procrastinate_jobs WHERE status = 'todo' "
            "AND (task_name LIKE 'wa.%%' OR task_name LIKE 'conversation.%%') ORDER BY id"
        )
        rows = [r for r in rows if timers or r[1] != "conversation.timer"]
        if not rows:
            return done
        job_id, task, args = rows[0]
        db_exec("UPDATE procrastinate_jobs SET status = 'succeeded' WHERE id = %s", job_id)
        async with get_sessionmaker()() as session:
            adapter = WhatsAppAdapter(settings)
            if task == "wa.process_event":
                await process_event(session, uuid.UUID(args["event_id"]), settings, adapter)
            elif task == "wa.send_message":
                await send_message(session, uuid.UUID(args["message_id"]), GraphClient(settings), 1)
            else:
                runner = Runner(session, adapter, settings, speech=speech)
                conv_id = uuid.UUID(args.pop("conversation_id"))
                call = {"conversation.parse_and_quote": "parse_and_quote", "conversation.transcribe": "transcribe"}
                await getattr(runner, call.get(task, "timer"))(conv_id, **args)
                await session.commit()
        done += 1


async def outbound(session: AsyncSession) -> list[WaMessage]:
    rows = await session.execute(select(WaMessage).where(WaMessage.direction == "out").order_by(WaMessage.created_at))
    return list(rows.scalars())


# ---- webhook ----


async def test_verify_subscription(wa_client: httpx.AsyncClient) -> None:
    ok = await wa_client.get(
        "/v1/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"},
    )
    assert (ok.status_code, ok.text) == (200, "42")
    bad = await wa_client.get(
        "/v1/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"}
    )
    assert bad.status_code == 403


async def test_whatsapp_off_answers_503(client: httpx.AsyncClient) -> None:
    raw, headers = sim.signed(sim.envelope(messages=[sim.text(CUSTOMER, "Hi")]), SECRET)
    assert (await client.post("/v1/webhooks/whatsapp", content=raw, headers=headers)).status_code == 503
    assert (await client.get("/v1/webhooks/whatsapp", params={"hub.mode": "subscribe"})).status_code == 503


@pytest.mark.parametrize("signature", [None, "sha256=deadbeef", "md5=whatever"])
async def test_bad_or_missing_signature_stores_nothing(wa_client: httpx.AsyncClient, signature: str | None) -> None:
    raw, _ = sim.signed(sim.envelope(messages=[sim.text(CUSTOMER, "Hi")]), SECRET)
    headers = {"Content-Type": "application/json"} | ({"X-Hub-Signature-256": signature} if signature else {})
    response = await wa_client.post("/v1/webhooks/whatsapp", content=raw, headers=headers)
    assert response.status_code == 401
    assert db_exec("SELECT count(*) FROM wa_webhook_events") == [(0,)]
    assert db_exec("SELECT count(*) FROM procrastinate_jobs") == [(0,)]


async def test_good_signature_stores_defers_and_answers_fast(wa_client: httpx.AsyncClient) -> None:
    timings = []
    for i in range(50):
        started = time.perf_counter()
        response = await post(wa_client, sim.text(CUSTOMER, f"hello {i}"))
        timings.append(time.perf_counter() - started)
        assert response.status_code == 200
    timings.sort()
    assert timings[int(len(timings) * 0.95) - 1] < 0.2  # p95 under 200 ms
    assert db_exec("SELECT count(*) FROM wa_webhook_events") == [(50,)]
    assert db_exec("SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'wa.process_event'") == [(50,)]
    assert db_exec("SELECT count(*) FROM wa_messages") == [(0,)]  # no work in the request


# ---- the order flow ----


async def test_typed_happy_path_end_to_end(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await run_jobs()
    await post(wa_client, sim.text(CUSTOMER, "garri 2 paint\nugwu 1000\ntomatoes 2000"))
    await run_jobs()
    await post(wa_client, sim.location(CUSTOMER, *PIN, name="Ibom Plaza"))
    await run_jobs()
    to_quote = [m for m in await outbound(session) if m.counts_toward_budget]
    assert len(to_quote) == 2
    quote_payload = graph.sent[-1]
    assert quote_payload["type"] == "interactive"
    quote_body = graph.bodies()[-1]
    assert "Your list (3 items) · delivery to your pin" in quote_body
    assert "Itam" not in quote_body  # customers never see a market (Phase 2.1)
    assert "Akpan Andem" not in quote_body
    assert "held safe" in graph.bodies()[-1]
    rows = quote_payload["interactive"]["action"]["sections"][0]["rows"]
    assert [r["id"] for r in rows] == ["opt:bicycle", "opt:walker", "opt:motorbike", "edit"]

    await post(wa_client, sim.choice(CUSTOMER, "opt:bicycle", "Bicycle", list_reply=True))
    await run_jobs()
    session.expire_all()
    budget = [m for m in await outbound(session) if m.counts_toward_budget]
    assert len(budget) == 3
    assert "Payment is not live yet" in graph.bodies()[-1]
    assert "https://runns.example/o/" in graph.bodies()[-1]
    order = (await session.execute(select(Order))).scalar_one()
    assert order.status == OrderStatus.awaiting_payment
    assert order.channel == "whatsapp"
    customer = (await session.execute(select(Customer))).scalar_one()
    assert (customer.phone_e164, customer.wa_name, customer.consent_version) == (f"+{CUSTOMER}", "Ima", "2026-12-draft")
    assert all(m.wamid and m.status == "sent" for m in budget)
    assert len(graph.reads) == 4  # read receipt + typing for each inbound message

    # Meta's status callback records the measured pricing on the outbound row.
    first_id, first_wamid = budget[0].id, budget[0].wamid or ""
    status = sim.status(first_wamid, "delivered", recipient=CUSTOMER)
    raw, headers = sim.signed(sim.envelope(statuses=[status]), SECRET)
    await wa_client.post("/v1/webhooks/whatsapp", content=raw, headers=headers)
    await run_jobs()
    session.expire_all()
    first = await session.get_one(WaMessage, first_id)
    assert (first.status, first.billable, first.pricing_category, first.pricing_model) == (
        "delivered",
        True,
        "service",
        "PMP",
    )


async def test_list_without_pin_asks_once_after_the_wait(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await post(wa_client, sim.text(CUSTOMER, "garri 2 paint"))
    await run_jobs()
    assert len(graph.sent) == 1  # welcome only: the pin request waits
    await run_jobs(timers=True)
    assert graph.bodies()[-1].startswith("Got your list. Please send your location pin")
    conv = (await session.execute(select(Conversation))).scalar_one()
    assert conv.state == "need_pin"


async def test_duplicate_message_is_processed_once(wa_client: httpx.AsyncClient, graph: FakeGraph) -> None:
    message = sim.text(CUSTOMER, "Hi")
    await post(wa_client, message)
    await post(wa_client, message)  # Meta retries the same delivery
    await run_jobs()
    assert db_exec("SELECT count(*) FROM wa_messages WHERE direction = 'in'") == [(1,)]
    assert len(graph.sent) == 1


async def test_a_whatsapp_mode_agent_never_reaches_the_customer_bot(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    """4B Part D: with features.agent_whatsapp_mode on, an active agent who takes orders in
    WhatsApp is answered as an agent (billed to them), never as a customer."""
    from app.agents.models import Agent

    agent = Agent(
        phone_e164=f"+{CUSTOMER}", display_name="Agent", status="active", channel="whatsapp", transport_mode="walker"
    )
    session.add(agent)
    await session.commit()
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.agent_whatsapp_mode'")
    photo = sim._message(CUSTOMER, "image", {"image": {"id": "MEDIA1", "caption": "rice 9600"}})
    await post(wa_client, sim.text(CUSTOMER, "Hi"), photo)
    await run_jobs()
    assert db_exec("SELECT count(*) FROM customers") == [(0,)]
    assert db_exec("SELECT count(*) FROM wa_messages WHERE direction = 'in' AND agent_id = %s", agent.id) == [(2,)]
    out = await outbound(session)
    assert {(m.billed_to, m.agent_id) for m in out} == {("agent", agent.id)}
    assert all("Runns agent commands" in body for body in graph.bodies())  # no order yet: help

    # With the mode off the same number is just a customer.
    db_exec("UPDATE settings SET value = 'false'::jsonb WHERE key = 'features.agent_whatsapp_mode'")
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await run_jobs()
    assert db_exec("SELECT count(*) FROM customers") == [(1,)]


async def test_pin_outside_the_zone_records_a_lead(wa_client: httpx.AsyncClient, graph: FakeGraph) -> None:
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await post(wa_client, sim.location(CUSTOMER, *LAGOS))
    await run_jobs()
    assert graph.bodies()[-1].startswith("Sorry, we don't deliver there yet")
    assert db_exec("SELECT source, phone_e164 FROM leads") == [("whatsapp", f"+{CUSTOMER}")]


async def test_referral_and_ref_code_are_kept(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    referral = {"source_type": "ad", "source_id": "120200", "ctwa_clid": "ARAkLk"}
    await post(wa_client, sim.text(CUSTOMER, "Hi Runns RX-IG-07", referral=referral))
    await run_jobs()
    customer = (await session.execute(select(Customer))).scalar_one()
    assert (customer.ref_code, customer.ctwa_clid, customer.acquisition_source) == ("RX-IG-07", "ARAkLk", "ad")
    conv = (await session.execute(select(Conversation))).scalar_one()
    assert conv.referral is not None
    assert conv.referral["ref_code"] == "RX-IG-07"
    assert conv.free_entry_expires_at is not None
    assert conv.service_window_expires_at is not None
    assert conv.free_entry_expires_at - conv.service_window_expires_at == timedelta(hours=48)


async def test_voice_note_end_to_end(wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession) -> None:
    from tests.parsing.test_speech import ogg

    graph.router.get("https://graph.facebook.com/v23.0/MEDIA1").mock(
        return_value=httpx.Response(200, json={"url": "https://lookaside.fbsbx.com/v/MEDIA1", "mime_type": "audio/ogg"})
    )
    graph.router.get("https://lookaside.fbsbx.com/v/MEDIA1").mock(return_value=httpx.Response(200, content=ogg(8)))
    settings = wa_settings(speech_provider="fake")
    speech = FakeSpeech(Transcript("garri 2 paint, ugwu 1000", 0.95, "en", 0.99, 8.0))
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await post(wa_client, sim.voice(CUSTOMER, "MEDIA1"))
    await post(wa_client, sim.location(CUSTOMER, *PIN))
    await run_jobs(speech=speech, settings=settings)
    assert speech.calls
    session.expire_all()
    assert len([m for m in await outbound(session) if m.counts_toward_budget]) == 2
    assert "Garri, white" in graph.bodies()[-1]
    assert db_exec("SELECT purpose, model FROM ai_usage") == [("speech", "fake-speech")]


async def test_voice_note_when_speech_is_off(wa_client: httpx.AsyncClient, graph: FakeGraph) -> None:
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await post(wa_client, sim.voice(CUSTOMER, "MEDIA1"))
    await run_jobs()
    assert graph.bodies()[-1].startswith("I couldn't listen to voice notes just now")
    assert "voice note" not in graph.bodies()[0]  # the welcome doesn't offer voice notes


async def test_changes_after_the_quote_requote(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await post(wa_client, sim.text(CUSTOMER, "garri 2 paint\nstockfish head"))
    await post(wa_client, sim.location(CUSTOMER, *PIN))
    await run_jobs()
    assert 'Not priced: stockfish head. Reply "stockfish head 2000"' in graph.bodies()[-1]
    assert graph.sent[-1]["type"] == "text"  # no options while something isn't priced
    await post(wa_client, sim.text(CUSTOMER, "stockfish head 5000"))
    await run_jobs()
    order = (await session.execute(select(Order))).scalar_one()
    assert order.quote_version == 2
    assert order.basket_kobo == 660_000 + 500_000  # nearest market is Akpan Andem: garri ₦3,000
    assert "Fees by how it gets to you" in graph.bodies()[-1]


async def test_rate_limited_messages_are_stored_not_processed(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await session.execute(
        __import__("sqlalchemy").text("UPDATE settings SET value = '2' WHERE key = 'wa.inbound_per_minute'")
    )
    await session.commit()
    for i in range(4):
        await post(wa_client, sim.text(CUSTOMER, f"hello {i}"))
    await run_jobs()
    assert db_exec("SELECT status, count(*) FROM wa_messages WHERE direction = 'in' GROUP BY status ORDER BY 1") == [
        ("rate_limited", 2),
        ("received", 2),
    ]


async def test_handover_silences_the_bot_until_resolved(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await post(wa_client, sim.text(CUSTOMER, "agent"))
    await run_jobs()
    assert graph.bodies()[-1] == "A person from Runns will reply here soon."
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await run_jobs()
    assert len(graph.sent) == 1  # quiet while a person handles it

    admin, secret = await make_admin(session, "support@example.com")
    await session.commit()
    signed_in = await sign_in(wa_client, admin.email, secret)
    listed = await wa_client.get("/v1/admin/conversations", params={"handover": "open"}, headers=signed_in.headers)
    assert listed.status_code == 200
    (item,) = listed.json()["items"]
    assert item["phone_last4"] == "4567"
    assert CUSTOMER not in listed.text
    resolved = await wa_client.post(f"/v1/admin/conversations/{item['id']}/resolve-handover", headers=signed_in.headers)
    assert resolved.status_code == 204
    assert db_exec("SELECT action FROM audit_log WHERE action LIKE 'conversation.%%' ORDER BY created_at") == [
        ("conversation.handover_requested",),
        ("conversation.handover_resolved",),
    ]
    empty = await wa_client.get("/v1/admin/conversations", params={"handover": "open"}, headers=signed_in.headers)
    assert empty.json()["items"] == []
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await run_jobs()
    assert graph.bodies()[-1].startswith("Welcome to Runns")


# ---- the outbox ----


async def test_retried_send_never_double_sends(
    wa_client: httpx.AsyncClient, graph: FakeGraph, session: AsyncSession
) -> None:
    await post(wa_client, sim.text(CUSTOMER, "Hi"))
    await run_jobs()
    (row,) = await outbound(session)
    async with get_sessionmaker()() as s:
        assert await send_message(s, row.id, GraphClient(SETTINGS), 2) == "already_sent"
    assert len(graph.sent) == 1


async def test_send_failures(session: AsyncSession) -> None:
    from app.channels.whatsapp.client import GraphError

    assert GraphError(0, None, "ConnectError").retryable  # a network blip is retried
    assert GraphError(503, None, "").retryable
    assert not GraphError(400, 131047, "Re-engagement message").retryable
    assert not GraphError(400, 100, "Invalid parameter").retryable

    customer = Customer(phone_e164=f"+{CUSTOMER}", first_channel="whatsapp")
    session.add(customer)
    await session.flush()
    rows = []
    for key in ("a", "b"):
        row = WaMessage(direction="out", idempotency_key=key, type="text", body={"type": "text"}, status="queued")
        session.add(row)
        rows.append(row)
    await session.commit()
    with respx.mock() as router:
        router.post(GRAPH).mock(return_value=httpx.Response(500, json={"error": {"code": 131000, "message": "x"}}))
        async with get_sessionmaker()() as s:
            with pytest.raises(GraphError):
                await send_message(s, rows[0].id, GraphClient(SETTINGS), 1)  # retried by the job
        async with get_sessionmaker()() as s:
            assert await send_message(s, rows[0].id, GraphClient(SETTINGS), 5) == "failed"
        router.post(GRAPH).mock(
            return_value=httpx.Response(400, json={"error": {"code": 131047, "message": "Re-engagement message"}})
        )
        async with get_sessionmaker()() as s:
            assert await send_message(s, rows[1].id, GraphClient(SETTINGS), 1) == "failed"  # never retried
    assert db_exec("SELECT idempotency_key, status FROM wa_messages ORDER BY 1") == [("a", "failed"), ("b", "failed")]


async def test_outside_the_service_window_nothing_is_sent(session: AsyncSession) -> None:
    from app.conversation.messages import Reply

    customer = Customer(phone_e164=f"+{CUSTOMER}", first_channel="whatsapp")
    session.add(customer)
    await session.flush()
    conv = Conversation(
        customer_id=customer.id, channel="whatsapp", service_window_expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    session.add(conv)
    await session.flush()
    adapter = WhatsAppAdapter(SETTINGS)
    await adapter.queue(
        session, conv, Reply("late"), key="k1", billed_to="runns", counts_toward_budget=False, order_id=None
    )
    await adapter.queue(
        session, conv, Reply("late"), key="k1", billed_to="runns", counts_toward_budget=False, order_id=None
    )
    await session.commit()
    assert db_exec("SELECT status, error FROM wa_messages") == [("skipped", "outside_service_window")]
    assert db_exec("SELECT count(*) FROM procrastinate_jobs") == [(0,)]


async def test_processed_event_is_not_processed_again(session: AsyncSession) -> None:
    event = WaWebhookEvent(raw=sim.envelope(messages=[sim.text(CUSTOMER, "Hi")]), processed_at=datetime.now(UTC))
    session.add(event)
    await session.commit()
    assert await process_event(session, event.id, SETTINGS, WhatsAppAdapter(SETTINGS)) == 0
