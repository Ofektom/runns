"""4B Part D: WhatsApp agent mode. An agent who takes orders in WhatsApp runs a whole order by
messages: the offer (a template while their window is closed), ACCEPT, the proof code, check-in
with a pin and a code selfie, item photos with "item price" captions (one acknowledgement per
batch), DONE, the pin at the gate and the customer's PIN. Every Runns reply is billed to the
agent, an order stays within the reply target, they are capped at tier T1, a photo whose code
can't be read waits for ops, and the payout itemises the replies."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.agents import captions, payouts, wa_mode
from app.agents.models import Agent, AgentWaState, PayoutLine
from app.catalog.config_store import load_settings
from app.channels import agents as agent_channels
from app.channels.agents import AgentInbound
from app.channels.whatsapp.models import WaMessage
from app.channels.whatsapp.outbox import WhatsAppAdapter
from app.core.config import get_settings
from app.dispatch import offers, presence
from app.media import store as media_store
from app.notify import service as notify
from app.notify.models import Notification
from app.orders import pin as delivery_pin
from app.orders.models import Order, OrderPurchase, OrderStatus
from app.parsing.llm import FakeParser
from app.payments.fake import FakeGateway
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in
from tests.fakes import JPEG, FakeMediaStore
from tests.test_agent_work import _auth
from tests.test_dispatch import _agent, _real_agents
from tests.test_money import PIN, _area, _order, _pay, _transfer_webhooks, fake, run_jobs  # noqa: F401

# ₦40,000: more than one T1 tranche (₦25,000), within one T2 tranche (₦60,000).
ITEMS = [
    {"text": "rice 30000", "cap_kobo": 3_000_000},
    {"text": "fish 6000", "cap_kobo": 600_000},
    {"text": "pepper 4000", "cap_kobo": 400_000},
]


class _Channel(WhatsAppAdapter):
    """The real outbox (wa_messages rows, billed to the agent); photos come from memory."""

    async def fetch_media(self, ref: str, max_bytes: int) -> tuple[bytes, str | None]:
        return JPEG, "image/jpeg"


@pytest.fixture(autouse=True)
def media() -> Iterator[FakeMediaStore]:
    store = FakeMediaStore()
    media_store.use_media_store(store)
    yield store
    media_store.use_media_store(None)


@pytest.fixture(autouse=True)
async def channel(client: httpx.AsyncClient, fake: FakeGateway) -> AsyncIterator[None]:  # noqa: F811
    """After `client`: the app registers the real WhatsApp adapter when it is built."""
    agent_channels.use_agent_channel(_Channel(get_settings()))
    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.agent_whatsapp_mode'")
    yield
    agent_channels.use_agent_channel(None)


class _Agent:
    """Sends messages as the agent; each gets a fresh message id."""

    def __init__(self, session: AsyncSession, agent: Agent, parser: FakeParser) -> None:
        self.session, self.agent, self.parser = session, agent, parser

    async def send(self, kind: str = "text", **kw: object) -> None:
        msg = AgentInbound(f"wamid.{uuid.uuid4().hex}", kind, **kw)  # type: ignore[arg-type]
        await wa_mode.handle(self.session, self.agent, msg, parser=self.parser)
        await self.session.commit()

    async def text(self, text: str) -> None:
        await self.send("text", text=text)

    async def pin(self, lat: float, lng: float) -> None:
        await self.send("location", lat=lat, lng=lng)

    async def photo(self, caption: str | None = None) -> None:
        await self.send("image", text=caption, image_ref="wa:img")


def _replies(agent: Agent, order_id: uuid.UUID | None = None) -> list[WaMessage]:
    rows = db_exec(
        "SELECT body, status, type FROM wa_messages WHERE agent_id = %s AND direction = 'out' "
        "AND (%s::uuid IS NULL OR order_id = %s::uuid) ORDER BY created_at, id",
        agent.id, order_id, order_id,
    )  # fmt: skip
    return [WaMessage(body=b, status=s, type=t) for b, s, t in rows]


def _text(message: WaMessage) -> str:
    body = message.body
    if body.get("type") == "text":
        return str(body["text"]["body"])
    if body.get("type") == "interactive":
        return str(body["interactive"]["body"]["text"])
    return str(body)


async def _wa_agent(session: AsyncSession, phone: str = "+2348030000201") -> Agent:
    _real_agents()
    agent = await _agent(session, phone, tier="T2")
    agent.channel = "whatsapp"
    await session.commit()
    return agent


async def _offered(client: httpx.AsyncClient, fake: FakeGateway, session: AsyncSession) -> Order:  # noqa: F811
    order, token = await _order(session, ITEMS)
    await _pay(client, fake, token)
    await session.refresh(order)
    assert order.status == OrderStatus.funded
    offer = await offers.offer_next(session, order.id)
    assert offer is not None
    await session.commit()
    queued = (
        await session.execute(select(Notification).where(Notification.kind == "offer", Notification.status == "queued"))
    ).scalars()
    for row in list(queued):
        await notify.deliver(session, row.id)
    await session.commit()
    return order


async def test_captions_read_the_item_and_the_price() -> None:
    rice, fish, palm = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    items = [(rice, "Rice (2 cups)"), (fish, "Fresh fish"), (palm, "Palm oil")]
    assert captions.read("rice 9600", items) == captions.Caption(rice, 960_000)
    assert captions.read("Fish ₦5,900", items) == captions.Caption(fish, 590_000)
    assert captions.read("palm oil 1.5k", items) == captions.Caption(palm, 150_000)
    assert captions.read("1500", items) == captions.Caption(None, 150_000)  # which item?
    assert captions.read("pepper", items) == captions.Caption(None, None)
    assert captions.match_item("fresh", [(rice, "Fresh rice"), (fish, "Fresh fish")]) is None  # two fit: ask


async def test_an_agent_runs_a_whole_order_in_whatsapp(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    agent = await _wa_agent(session)
    order = await _offered(client, fake, session)
    agent_id, order_id = agent.id, order.id

    # The offer arrives while the agent's 24-hour window is closed: the approved template.
    sent = _replies(agent)
    assert [m.type for m in sent] == ["template"]
    assert sent[0].body["template"]["name"] == "agent_new_job"
    assert sent[0].status == "queued"
    # (order code, near, the agent's fee, item count): "run order RN-2046 near Itam market … ₦1,445 for 3 items"
    body = sent[0].body["template"]["components"][0]["parameters"]
    code, near, fee, items = (p["text"] for p in body)
    assert code == order.code
    assert near.endswith(" market")  # the nearest market's display name, never a community or the city
    assert re.fullmatch(r"\d{1,3}(,\d{3})*", fee)
    assert int(items) == len(order.details["items"])

    parser = FakeParser()
    me = _Agent(session, agent, parser)
    await me.text("ACCEPT")
    await session.refresh(order)
    assert order.status == OrderStatus.agent_assigned
    assert order.agent_id == agent_id
    assert order.proof_code is not None
    assert len(order.proof_code) == 3
    accepted = _text(_replies(agent, order_id)[-1])
    assert f"proof code is {order.proof_code}" in accepted

    # Check-in: the pin, then the selfie holding the card with today's code.
    parser.code = order.proof_code
    lat, lng = await _area(session, order)
    await me.pin(lat, lng)
    await me.photo()
    await session.refresh(order)
    assert order.status == OrderStatus.shopping
    # A WhatsApp-mode agent is capped at T1: the first tranche is the T1 cap, not the T2 one.
    cap = (await load_settings(session)).get("escrow.tranche_cap_kobo")
    assert f"₦{cap['T1'] // 100:,} is on its way" in _text(_replies(agent, order_id)[-1])
    await run_jobs()
    await _transfer_webhooks(client)

    # Item photos with "item price" captions. Rice proves the first tranche: the next money
    # goes out and the agent hears about it at once; the rest share one acknowledgement.
    before = len(_replies(agent, order_id))
    await me.photo("rice 29000")
    assert len(_replies(agent, order_id)) == before + 1
    assert "More money is on its way" in _text(_replies(agent, order_id)[-1])
    await run_jobs()
    await _transfer_webhooks(client)
    await me.photo("fish 5900")
    await me.photo("Pepper 3,700")
    assert len(_replies(agent, order_id)) == before + 1  # batched
    state = await session.get(AgentWaState, agent_id)
    assert state is not None
    assert len(state.ack_items) == 2

    await me.text("DONE")
    await session.refresh(order)
    assert order.status == OrderStatus.out_for_delivery
    assert "2 saved" in _text(_replies(agent, order_id)[-1])

    await me.pin(PIN["lat"], PIN["lng"])
    await session.refresh(order)
    assert order.status == OrderStatus.arrived
    await me.text(delivery_pin.reveal(order) or "")
    await session.refresh(order)
    assert order.status == OrderStatus.completed

    replies = _replies(agent, order_id)
    target = (await load_settings(session)).get_int("whatsapp.agent_replies_target")
    assert len(replies) <= target, [_text(m) for m in replies]
    assert all(m.status == "queued" for m in replies)
    billed = db_exec("SELECT DISTINCT billed_to FROM wa_messages WHERE agent_id = %s AND direction = 'out'", agent_id)
    assert billed == [("agent",)]
    assert "escrow" not in " ".join(_text(m).lower() for m in replies)

    # The payout takes the replies (each at whatsapp.agent_reply_cost_kobo) as its own line.
    all_replies = len(_replies(agent))
    batch = await payouts.build_batch(session, date.today())
    assert batch is not None
    await session.commit()
    line = (await session.execute(select(PayoutLine).where(PayoutLine.owner_id == agent_id))).scalar_one()
    cost = (await load_settings(session)).get_int("whatsapp.agent_reply_cost_kobo")
    assert line.messages_kobo == all_replies * cost
    assert line.net_kobo == line.gross_kobo - line.reserve_kobo - line.messages_kobo - line.fee_kobo
    unbalanced = db_exec(
        "SELECT journal_id FROM ledger_entries GROUP BY journal_id HAVING sum(debit_kobo) <> sum(credit_kobo)"
    )
    assert unbalanced == []


async def test_a_photo_without_a_clear_code_waits_for_ops(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    agent = await _wa_agent(session, "+2348030000202")
    order = await _offered(client, fake, session)
    order_id, agent_id = order.id, agent.id
    parser = FakeParser()  # reads no code at all
    me = _Agent(session, agent, parser)
    await me.text("accept")
    await session.refresh(order)
    lat, lng = await _area(session, order)

    await me.pin(lat, lng)
    await me.photo()  # the card isn't readable
    await session.refresh(order)
    assert order.status == OrderStatus.agent_assigned
    assert "Checking your photo" in _text(_replies(agent, order_id)[-1])

    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    headers = {"Authorization": f"Bearer {(await sign_in(client, admin.email, secret)).access_token}"}
    r = await client.get("/v1/admin/live/photos", headers=headers)
    assert r.status_code == 200, r.text
    [waiting] = r.json()["items"]
    assert (waiting["kind"], waiting["proof_code"]) == ("check_in", order.proof_code)
    assert waiting["photo_url"]
    r = await client.post(f"/v1/admin/live/photos/check_in/{agent_id}", json={"accepted": True}, headers=headers)
    assert r.status_code == 200, r.text
    session.expire_all()
    order = await session.get_one(Order, order_id)
    assert order.status == OrderStatus.shopping
    await run_jobs()
    await _transfer_webhooks(client)

    # An item photo with no readable code is saved but isn't proof until ops accept it.
    agent = await session.get_one(Agent, agent_id)
    me = _Agent(session, agent, parser)
    await me.photo("rice 29000")
    purchase = (await session.execute(select(OrderPurchase).where(OrderPurchase.order_id == order_id))).scalar_one()
    assert purchase.proof_status == "review"
    proven = db_exec("SELECT count(*) FROM ledger_journals WHERE idempotency_key = %s", f"proof:{purchase.id}")
    assert proven == [(0,)]
    r = await client.post(f"/v1/admin/live/photos/purchase/{purchase.id}", json={"accepted": True}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["released"] is True  # rice proves the first tranche
    assert db_exec("SELECT count(*) FROM ledger_journals WHERE idempotency_key = %s", f"proof:{purchase.id}") == [(1,)]
    r = await client.post(f"/v1/admin/live/photos/purchase/{purchase.id}", json={"accepted": True}, headers=headers)
    assert r.status_code == 404  # already decided
    audit = db_exec("SELECT count(*) FROM audit_log WHERE action LIKE 'photo.%%'")
    assert audit == [(2,)]


async def test_an_unmatched_caption_lists_what_is_left_and_help_otherwise(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    agent = await _wa_agent(session, "+2348030000203")
    await me_help(session, agent)
    order = await _offered(client, fake, session)
    parser = FakeParser()
    me = _Agent(session, agent, parser)
    await me.text("ACCEPT")
    await session.refresh(order)
    parser.code = order.proof_code
    lat, lng = await _area(session, order)
    before = len(_replies(agent, order.id))
    await me.photo()
    assert len(_replies(agent, order.id)) == before  # the selfie alone: no reply (it costs the agent)
    await me.pin(lat, lng)
    await session.refresh(order)
    assert order.status == OrderStatus.shopping

    await me.photo("1500")
    said = _text(_replies(agent, order.id)[-1])
    assert "Still to buy" in said
    assert "Rice" in said or "rice" in said
    assert (await session.execute(select(OrderPurchase).where(OrderPurchase.order_id == order.id))).first() is None


async def me_help(session: AsyncSession, agent: Agent) -> None:
    """No order: help. OFFLINE and ONLINE (with a pin) change whether offers come."""
    me = _Agent(session, agent, FakeParser())
    await me.text("hello")
    assert "Runns agent commands" in _text(_replies(agent)[-1])
    await me.text("OFFLINE")
    await session.refresh(agent)
    assert agent.online is False
    await me.text("ONLINE")
    assert _replies(agent)[-1].body["interactive"]["type"] == "location_request_message"
    lat, lng = 5.0450, 7.9010
    await me.pin(lat, lng)
    await session.refresh(agent)
    assert agent.online is True
    # Online in WhatsApp lasts while the 24-hour window is open, not the app's location stream.
    assert await presence.go_offline_stale(session, datetime.now(UTC) + timedelta(hours=1)) == 0
    assert await presence.go_offline_stale(session, datetime.now(UTC) + timedelta(hours=25)) == 1
    await session.rollback()


async def test_choosing_whatsapp_in_the_profile(
    client: httpx.AsyncClient,
    fake: FakeGateway,  # noqa: F811
    session: AsyncSession,
) -> None:
    agent = await _agent(session, "+2348030000204", tier="T2")
    agent.status, agent.is_sample = "active", False
    await session.commit()
    auth = _auth(agent)
    profile = (await client.get("/v1/agent/profile", headers=auth)).json()
    assert (profile["channel"], profile["whatsapp_mode_available"]) == ("pwa", True)
    assert profile["whatsapp_reply_cost_kobo"] == 1_400

    db_exec("UPDATE settings SET value = 'false'::jsonb WHERE key = 'features.agent_whatsapp_mode'")
    r = await client.patch("/v1/agent/profile", json={"channel": "whatsapp"}, headers=auth)
    assert (r.status_code, r.json()["code"]) == (409, "flag_off")

    db_exec("UPDATE settings SET value = 'true'::jsonb WHERE key = 'features.agent_whatsapp_mode'")
    r = await client.patch("/v1/agent/profile", json={"channel": "whatsapp"}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["channel"] == "whatsapp"
    events = db_exec("SELECT data FROM agent_events WHERE agent_id = %s AND kind = 'channel_changed'", agent.id)
    assert events == [({"from": "pwa", "to": "whatsapp"},)]

    # Not while an order is open.
    _real_agents()
    order = await _offered(client, fake, session)
    await _Agent(session, await session.get_one(Agent, agent.id), FakeParser()).text("ACCEPT")
    await session.refresh(order)
    assert order.status == OrderStatus.agent_assigned
    r = await client.patch("/v1/agent/profile", json={"channel": "pwa"}, headers=auth)
    assert (r.status_code, r.json()["code"]) == (409, "order_open")


def test_the_whatsapp_offer_follows_its_board_with_the_delivery_area() -> None:
    """Board whatsapp-agent: the interactive offer shows the delivery area, not `near`, which is
    for the `agent_new_job` template and the push/SMS alert only (founder, 11 Dec 2026)."""
    data = {"code": "RN-2046", "near": "Itam market", "area": "Ewet Housing", "lead": "deliver to",
            "budget": "16,700", "distance_m": 900, "earn": "1,400", "items": 6, "seconds": 90}  # fmt: skip
    assert wa_mode.offer_text(data) == (
        "New order · RN-2046\n"
        "You earn ₦1,400 · 6 items, budget ₦16,700 · deliver to Ewet Housing, 0.9 km\n"
        "Accept within 90 seconds."
    )
    shop_only = {**data, "lead": "customer in", "distance_m": None}
    assert "· customer in Ewet Housing\n" in wa_mode.offer_text(shop_only)
    assert "Itam market" not in wa_mode.offer_text(data)
    assert wa_mode.job_params(data) == ("RN-2046", "Itam market", "1,400", "6")
    # An offer queued before 11 Dec has no area: the line just leaves the place out.
    old = {"earn": "1,200", "items": 3, "seconds": 90}
    assert wa_mode.offer_text(old) == "New order\nYou earn ₦1,200 · 3 items\nAccept within 90 seconds."


def test_template_params_come_in_the_approved_order() -> None:
    from app.agents.wa_mode import job_params

    data = {"code": "RN-2046", "near": "Itam market", "earn": "1,445", "items": 6, "area": "Ewet Housing"}
    assert job_params(data) == ("RN-2046", "Itam market", "1,445", "6")
    assert job_params({"code": "RN-1"})[1] == "the market"  # never the city


def test_no_template_carries_the_brand_as_text() -> None:
    """Templates never hard-code a business name (system design §4): the brand, when a template
    names it, is a parameter from `whatsapp.brand_name`. Scans every template the code sends."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            is_template = isinstance(node, ast.Call) and (
                getattr(node.func, "id", None) in {"Template", "render_template"}
                or getattr(node.func, "attr", None) in {"Template", "render_template"}
            )
            if is_template or (isinstance(node, ast.FunctionDef) and node.name == "job_params"):
                for literal in ast.walk(node):
                    text = literal.value if isinstance(literal, ast.Constant) else None
                    if isinstance(text, str) and re.search(r"runns|kopkad", text, re.IGNORECASE):
                        offenders.append(f"{path.relative_to(root)}:{literal.lineno} {text!r}")
    assert offenders == []
    from app.agents.wa_mode import job_params

    sample = {"code": "RN-1", "near": "Itam market", "earn": "1,000", "items": 2}
    assert not any(re.search(r"runns|kopkad", p, re.IGNORECASE) for p in job_params(sample))
