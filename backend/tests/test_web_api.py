"""The customer web API end to end: config, locations, leads, parsing, the draft cookie,
SMS code, checkout, the order page, find my order, and the read-only quote."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import Settings, get_settings
from app.customers.sms import FakeSms
from app.orders import router as orders_router
from tests.conftest import db_exec

PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Near the church"}
PHONE = "0803 123 4567"


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
def sms() -> Iterator[FakeSms]:
    fake = FakeSms()
    orders_router.use_sms(fake)
    yield fake
    orders_router.use_sms(None)


def _client_for(settings: Settings | None = None) -> httpx.AsyncClient:
    from app.main import create_app

    app = create_app()
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: settings
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    async with _client_for() as c:
        yield c


async def _garri(session: AsyncSession) -> str:
    index = await get_index(session, await load_settings(session))
    return str(index.by_slug["garri-white"].id)


async def _details(session: AsyncSession, **overrides: Any) -> dict[str, Any]:
    return {
        "market": "itam",
        "delivery": PIN,
        "items": [
            {"text": "garri 2 paint", "item_id": await _garri(session), "quantity_milli": 2000},
            {"text": "ugwu", "cap_kobo": 100_000},
            {"text": "tomatoes", "cap_kobo": 200_000},
        ],
        "slot": "morning",
        **overrides,
    }


def _code(sms: FakeSms) -> str:
    match = re.search(r"\b(\d{6})\b", sms.sent[-1][1])
    assert match
    return match.group(1)


async def _quoted(web: httpx.AsyncClient, session: AsyncSession) -> dict[str, Any]:
    r = await web.post("/v1/orders", json={"run_type": "market", "details": await _details(session)})
    assert r.status_code == 201, r.text
    return r.json()


async def _checkout(web: httpx.AsyncClient, sms: FakeSms, version: str = "2026-12-draft") -> httpx.Response:
    sent = await web.post("/v1/otp", json={"phone": PHONE, "purpose": "checkout"})
    assert sent.status_code == 200, sent.text
    body = {"name": "Ima Udo", "phone": PHONE, "code": _code(sms), "consent_version": version, "vehicle": "bicycle"}
    return await web.post("/v1/orders/current/checkout", json=body)


# ---- config, locations, leads ----


async def test_public_config(web: httpx.AsyncClient) -> None:
    body = (await web.get("/v1/public/config")).json()
    types = {t["key"]: t for t in body["run_types"]}
    assert types["market"]["available"]
    assert {f["kind"] for f in types["market"]["form"]["fields"]} == {"location", "market_choice", "slot", "item_list"}
    assert (types["courier"]["available"], types["errands"]["available"]) == (False, False)
    assert [m["slug"] for m in body["markets"]] == ["akpan-andem", "itam"]
    assert [s["key"] for s in body["slots"]] == ["morning", "afternoon", "evening"]
    assert (body["same_day_enabled"], body["voice_enabled"], body["min_basket_kobo"]) == (False, False, 500_000)
    assert body["features"] == {"order_live_purchases": False, "order_chat": False, "order_live_map": False}


async def test_locations(web: httpx.AsyncClient) -> None:
    inside = (await web.post("/v1/locations/resolve", json={"lat": PIN["lat"], "lng": PIN["lng"]})).json()
    assert inside["in_zone"]
    assert inside["nearest"] == "akpan-andem"
    assert [m["slug"] for m in inside["markets"]] == ["akpan-andem", "itam"]
    outside = (await web.post("/v1/locations/resolve", json={"lat": 6.45, "lng": 3.39})).json()
    assert outside == {"in_zone": False, "markets": [], "nearest": None}


async def test_leads(web: httpx.AsyncClient) -> None:
    no_consent = await web.post("/v1/leads", json={"lat": 6.45, "lng": 3.39, "phone": PHONE})
    assert no_consent.status_code == 422
    ok = await web.post(
        "/v1/leads", json={"lat": 6.45, "lng": 3.39, "phone": PHONE, "consent": True, "landmark": "Ikeja"}
    )
    assert ok.status_code == 201
    assert db_exec("SELECT phone_e164, source FROM leads") == [("+2348031234567", "web")]


# ---- parsing ----


async def test_parse_text_with_rules_only(web: httpx.AsyncClient) -> None:
    r = await web.post("/v1/parse/text", json={"text": "garri 2 paint\nugwu 1000\nstockfish head", "market": "itam"})
    body = r.json()
    assert (body["status"], body["token"]) == ("done", None)
    garri, ugwu, stockfish = body["rows"]
    assert (garri["slug"], garri["quantity_milli"], garri["unit_price_kobo"], garri["est_kobo"]) == (
        "garri-white",
        2000,
        310_000,
        680_000,
    )
    assert (ugwu["cap_kobo"], ugwu["est_kobo"]) == (100_000, None)
    assert (stockfish["matched"], stockfish["name"]) == (False, "stockfish head")


async def test_parse_text_with_the_llm_job(session: AsyncSession) -> None:
    from app.parsing import router as parsing_router

    settings = get_settings().model_copy(update={"parser_provider": "fake"})
    async with _client_for(settings) as web:
        r = await web.post("/v1/parse/text", json={"text": "garri 2 paint\nsomething odd"})
        body = r.json()
        assert body["status"] == "pending"
        assert body["token"]
        assert (await web.get(f"/v1/parse/jobs/{body['token']}")).json()["status"] == "pending"
        (job_id,) = db_exec("SELECT args->>'job_id' FROM procrastinate_jobs WHERE task_name = 'parse.text'")[0]
        import uuid

        await parsing_router.run_text_job(session, uuid.UUID(str(job_id)), settings)
        done = (await web.get(f"/v1/parse/jobs/{body['token']}")).json()
        assert done["status"] == "done"
        assert [row["matched"] for row in done["rows"]] == [True, False]
        assert (await web.get("/v1/parse/jobs/nope")).status_code == 404


async def test_parse_voice(web: httpx.AsyncClient) -> None:
    from tests.parsing.test_speech import ogg

    off = await web.post("/v1/parse/voice", content=ogg(5), headers={"Content-Type": "audio/ogg"})
    assert off.status_code == 503
    settings = get_settings().model_copy(update={"speech_provider": "fake"})
    async with _client_for(settings) as voice_web:
        ok = await voice_web.post("/v1/parse/voice", content=ogg(5), headers={"Content-Type": "audio/ogg"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["transcript"] == "two paint garri, ugwu one thousand"
        assert [(r["slug"], r["quantity_milli"], r["cap_kobo"]) for r in body["rows"]] == [
            ("garri-white", 2000, None),
            ("ugwu", None, 100_000),
        ]
        too_long = await voice_web.post("/v1/parse/voice", content=ogg(130), headers={"Content-Type": "audio/ogg"})
        assert (too_long.status_code, too_long.json()["reason"]) == (422, "too_long")
        junk = await voice_web.post("/v1/parse/voice", content=b"not audio", headers={"Content-Type": "audio/ogg"})
        assert junk.status_code == 422


# ---- the order flow ----


async def test_web_order_flow_to_awaiting_payment(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    quoted = await _quoted(web, session)
    assert quoted["status"] == "quoted"
    assert web.cookies.get("runns_draft")
    assert quoted["quote_token"]
    assert [o["vehicle"] for o in quoted["quote"]["options"]] == ["bicycle", "walker", "motorbike"]
    assert "costs" not in quoted["quote"]["options"][0]  # internal cost lines never leave the server
    assert (await web.get("/v1/orders/current")).json()["code"] == quoted["code"]

    chosen = await web.patch("/v1/orders/current", json={"vehicle": "bicycle", "agent": "sample-idara"})
    assert chosen.status_code == 200
    bicycle = next(o for o in quoted["quote"]["options"] if o["vehicle"] == "bicycle")
    assert chosen.json()["total_kobo"] == bicycle["total_kobo"]
    assert chosen.json()["agent_preference"] == {"kind": "agent", "ref": "sample-idara"}
    agents = (await web.get("/v1/orders/current/agents")).json()
    assert len(agents) == 3
    assert all(a["is_sample"] for a in agents)
    assert all("phone" not in a for a in agents)

    page = (await web.get(f"/v1/quotes/{quoted['quote_token']}")).json()
    assert page["code"] == quoted["code"]

    done = await _checkout(web, sms)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "awaiting_payment"
    token = body["token"]
    assert web.cookies.get("runns_orders") == token
    assert web.cookies.get("runns_draft") is None
    assert db_exec("SELECT name, consent_version FROM customers") == [("Ima Udo", "2026-12-draft")]

    view = (await web.get(f"/v1/orders/by-token/{token}")).json()
    assert (view["status"], view["total_kobo"]) == ("awaiting_payment", bicycle["total_kobo"])
    pay = (await web.post(f"/v1/orders/by-token/{token}/pay")).json()
    assert pay == {
        "status": "not_live",
        "message": "Payment is not live yet. We'll message you when it is.",
        "url": None,
    }
    cancelled = (await web.post(f"/v1/orders/by-token/{token}/cancel")).json()
    assert cancelled["status"] == "cancelled"
    again = await web.post(f"/v1/orders/by-token/{token}/cancel")
    assert (again.status_code, again.json()["status"], again.json()["order_status"]) == (409, 409, "cancelled")
    assert (await web.get("/v1/orders/by-token/not-a-token")).status_code == 404


async def test_checkout_refusals(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    await _quoted(web, session)
    outdated = await _checkout(web, sms, version="2025-old")
    assert (outdated.status_code, outdated.json()["code"]) == (422, "consent_outdated")
    await web.post("/v1/otp", json={"phone": PHONE, "purpose": "checkout"})  # resend too soon
    wrong = await web.post(
        "/v1/orders/current/checkout",
        json={"name": "Ima", "phone": PHONE, "code": "000000", "consent_version": "2026-12-draft"},
    )
    assert wrong.status_code == 422
    assert wrong.json()["code"] in ("wrong_code", "no_code")
    assert db_exec("SELECT status::text FROM orders") == [("quoted",)]


async def test_expired_quote_at_checkout_returns_the_refreshed_quote(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms
) -> None:
    await _quoted(web, session)
    await session.execute(text("UPDATE order_quotes SET expires_at = now() - interval '1 minute'"))
    await session.commit()
    r = await _checkout(web, sms)
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "quote_refreshed"
    assert body["order"]["quote"]["version"] == 2
    assert db_exec("SELECT status::text FROM orders") == [("quoted",)]


async def test_order_refusals(web: httpx.AsyncClient, session: AsyncSession) -> None:
    outside = await web.post(
        "/v1/orders", json={"details": await _details(session, delivery={"lat": 6.45, "lng": 3.39})}
    )
    assert (outside.status_code, outside.json()["code"]) == (422, "outside_zone")
    bad = await web.post("/v1/orders", json={"details": {"market": "itam"}})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_details")
    assert (await web.get("/v1/orders/current")).status_code == 404
    assert (await web.patch("/v1/orders/current", json={"vehicle": "bicycle"})).status_code == 404


async def test_quotes_are_limited_per_ip(web: httpx.AsyncClient, session: AsyncSession) -> None:
    await session.execute(text("UPDATE settings SET value = '2' WHERE key = 'public.max_quotes_per_ip_hour'"))
    await session.commit()
    codes = [(await web.post("/v1/orders", json={"details": await _details(session)})).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


async def test_find_my_order(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    await _quoted(web, session)
    token = (await _checkout(web, sms)).json()["token"]
    await web.post("/v1/otp", json={"phone": "08039999999", "purpose": "find_order"})
    nobody = await web.post("/v1/orders/find", json={"phone": "08039999999", "code": _code(sms)})
    assert nobody.json() == {"sent": True}
    texts_before = len(sms.sent)

    async with _client_for() as other_device:
        await other_device.post("/v1/otp", json={"phone": PHONE, "purpose": "find_order"})
        found = await other_device.post("/v1/orders/find", json={"phone": PHONE, "code": _code(sms)})
        assert found.json() == {"sent": True}
    assert len(sms.sent) == texts_before + 2  # the code, then the link
    link = re.search(r"/o/([\w-]+)", sms.sent[-1][1])
    assert link
    assert link.group(1) != token  # a fresh link
    assert (await web.get(f"/v1/orders/by-token/{link.group(1)}")).json()["status"] == "awaiting_payment"
