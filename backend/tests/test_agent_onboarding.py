"""Phase 4A agents: sign-in by SMS code, joining in five steps, admin review (approve creates
the Paystack recipient), the name match, and push-then-SMS notices."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole, AuditLog
from app.agents.models import Agent, AgentKyc
from app.agents.names import match_bp
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.customers.sms import FakeSms, use_sms
from app.media import store as media_store
from app.notify import service as notices
from app.notify.models import Notification, PushSubscription
from app.notify.push import FakePush
from app.payments.fake import FakeGateway
from app.payments.models import TransferRecipient
from app.payments.provider import use_gateway
from tests.factories import make_admin, sign_in
from tests.fakes import JPEG, FakeMediaStore

PHONE = "0803 555 0101"
NIN = "12345678901"
ACCOUNT = "0123456789"
XHR = {"X-Requested-With": "fetch"}


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
def sms() -> Iterator[FakeSms]:
    fake = FakeSms()
    use_sms(fake)
    yield fake
    use_sms(None)


@pytest.fixture(autouse=True)
def media() -> Iterator[FakeMediaStore]:
    fake = FakeMediaStore()
    media_store.use_media_store(fake)
    yield fake
    media_store.use_media_store(None)


@pytest.fixture
def gateway() -> Iterator[FakeGateway]:
    fake = FakeGateway(balance_kobo=10_000_000)
    fake.account_names[ACCOUNT] = "OKON EMEM UDO"
    fake.account_names["9999999999"] = "BASSEY JOHN"
    use_gateway(fake)
    yield fake
    use_gateway(None)


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver") as c:
        yield c


def _code(sms: FakeSms) -> str:
    match = re.search(r"\b(\d{6})\b", sms.sent[-1][1])
    assert match
    return match.group(1)


async def _agent_session(web: httpx.AsyncClient, sms: FakeSms, phone: str = PHONE) -> dict[str, str]:
    r = await web.post("/v1/agent/auth/otp", json={"phone": phone})
    assert r.status_code == 200, r.text
    r = await web.post("/v1/agent/auth/verify", json={"phone": phone, "code": _code(sms), "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _join(web: httpx.AsyncClient, auth: dict[str, str], *, nin: str = NIN, account: str = ACCOUNT) -> Any:
    r = await web.put(
        "/v1/agent/onboarding/move",
        json={"transport_mode": "bicycle", "first_name": "Emem", "last_name": "Okon"},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    ids = {}
    for what in ("selfie", "document"):
        r = await web.post(
            f"/v1/agent/onboarding/media/{what}", content=JPEG, headers={**auth, "content-type": "image/jpeg"}
        )
        assert r.status_code == 201, r.text
        ids[what] = r.json()["media_id"]
    r = await web.put(
        "/v1/agent/onboarding/id",
        json={"nin": nin, "nin_name": "Emem Udo Okon", "selfie_media_id": ids["selfie"],
              "document_media_id": ids["document"]},
        headers=auth,
    )  # fmt: skip
    if r.status_code != 200:
        return r
    r = await web.put(
        "/v1/agent/onboarding/bank",
        json={"bank_code": "058", "bank_name": "GTBank", "account_number": account},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    bank = r.json()
    r = await web.put(
        "/v1/agent/onboarding/guarantor",
        json={"name": "Aniekan Etim", "phone": "0806 111 2222", "relationship": "Uncle"},
        headers=auth,
    )
    assert r.status_code == 200, r.text
    r = await web.post("/v1/agent/onboarding/submit", headers=auth)
    assert r.status_code == 200, r.text
    return bank


def test_name_match_allows_order_titles_and_a_missing_middle_name() -> None:
    assert match_bp("Emem Udo Okon", "OKON EMEM UDO") == 10_000
    assert match_bp("Emem Udo Okon", "MR OKON, EMEM") == 10_000  # middle name missing, title dropped
    assert match_bp("Emem Udo Okon", "BASSEY JOHN") == 0
    assert match_bp("Emem Okon", "Emem Bassey") < 8_500
    assert match_bp("", "Emem") == 0


async def test_sign_in_needs_consent_then_refresh_and_logout(web: httpx.AsyncClient, sms: FakeSms) -> None:
    await web.post("/v1/agent/auth/otp", json={"phone": PHONE})
    code = _code(sms)
    r = await web.post("/v1/agent/auth/verify", json={"phone": PHONE, "code": code})
    assert r.status_code == 422
    assert r.json()["code"] == "consent_required"

    # Nothing was saved, so the same code still works once the agent agrees.
    r = await web.post("/v1/agent/auth/verify", json={"phone": PHONE, "code": code, "consent": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] is True
    me = body["agent"]
    assert me["status"] == "applicant"
    assert me["phone_last4"] == "0101"
    assert me["transport_mode"] is None
    assert "phone" not in me
    assert "phone_e164" not in me
    auth = {"Authorization": f"Bearer {body['access_token']}"}

    r = await web.post("/v1/agent/auth/refresh", headers=XHR)
    assert r.status_code == 200, r.text
    assert r.json()["agent"]["id"] == me["id"]

    r = await web.post("/v1/agent/auth/logout", headers={**auth, **XHR})
    assert r.status_code == 204
    r = await web.get("/v1/agent/me", headers=auth)
    assert r.status_code == 401  # the old token's session version is gone


async def test_join_in_five_steps_then_locked_in_review(
    web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway, session: AsyncSession
) -> None:
    auth = await _agent_session(web, sms)
    r = await web.post("/v1/agent/onboarding/submit", headers=auth)
    assert r.status_code == 409
    assert r.json()["code"] == "incomplete"

    bank = await _join(web, auth)
    assert bank["account_name"] == "OKON EMEM UDO"
    assert bank["matches"] is True
    assert bank["account_last4"] == "6789"

    r = await web.get("/v1/agent/me", headers=auth)
    me = r.json()
    assert me["status"] == "in_review"
    assert me["display_name"] == "Emem O."
    assert me["steps_done"] == {"move": True, "id": True, "bank": True, "guarantor": True}
    assert me["nin_last4"] == "8901"
    assert NIN not in r.text
    assert ACCOUNT not in r.text

    kyc = (await session.execute(select(AgentKyc))).scalar_one()
    assert kyc.nin_enc
    assert NIN not in kyc.nin_enc
    assert kyc.account_number_enc
    assert ACCOUNT not in kyc.account_number_enc
    assert kyc.guarantor_phone_last4 == "2222"

    r = await web.put(
        "/v1/agent/onboarding/move",
        json={"transport_mode": "walker", "first_name": "Emem", "last_name": "Okon"},
        headers=auth,
    )
    assert r.status_code == 409
    assert r.json()["code"] == "not_editable"
    r = await web.get("/v1/orders/agent/offers", headers=auth)
    assert r.status_code in (403, 404)  # not active yet


async def test_one_nin_signs_up_once(web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway) -> None:
    await _join(web, await _agent_session(web, sms))
    other = await _agent_session(web, sms, phone="0803 555 0202")
    r = await _join(web, other)
    assert r.status_code == 409
    assert r.json()["code"] == "nin_in_use"


async def test_admin_review_approves_with_recipient_and_audit(
    web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway, session: AsyncSession
) -> None:
    await _join(web, await _agent_session(web, sms))
    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(web, admin.email, secret)).access_token}"}

    r = await web.get("/v1/admin/agents", params={"status": "kyc"}, headers=ops)
    assert r.status_code == 200, r.text
    listing = r.json()
    assert listing["counts"]["kyc"] == 1
    agent_id = listing["items"][0]["id"]
    assert listing["items"][0]["bank_name_matches"] is True

    r = await web.get(f"/v1/admin/agents/{agent_id}", headers=ops)
    detail = r.json()
    assert NIN not in r.text
    assert ACCOUNT not in r.text
    assert "guarantor_not_confirmed" in detail["blockers"]
    assert detail["can_see_documents"] is True

    r = await web.post(f"/v1/admin/agents/{agent_id}/approve", headers=ops)
    assert r.status_code == 409
    assert r.json()["code"] == "cannot_approve"

    r = await web.post(f"/v1/admin/agents/{agent_id}/guarantor-confirmed", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json()["blockers"] == ["face_not_confirmed"]
    assert r.json()["blocker_messages"] == [
        "Open the selfie and the ID, compare the faces, then tap Face matches the ID."
    ]
    # The face check counts only after both photos were opened (each view is audited).
    r = await web.post(f"/v1/admin/agents/{agent_id}/face-confirmed", headers=ops)
    assert (r.status_code, r.json()["code"]) == (409, "not_viewed")
    for what in ("selfie", "document"):
        assert (await web.get(f"/v1/admin/agents/{agent_id}/media/{what}", headers=ops)).status_code == 200
    r = await web.post(f"/v1/admin/agents/{agent_id}/face-confirmed", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json()["face_confirmed"] is True
    assert r.json()["checks"][0]["state"] == "pass"
    r = await web.post(f"/v1/admin/agents/{agent_id}/approve", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    assert r.json()["tier"] == "T0"
    assert ("create_recipient", {"name": "OKON EMEM UDO", "bank_code": "058"}) in gateway.calls

    recipient = (await session.execute(select(TransferRecipient))).scalar_one()
    assert recipient.owner_id == uuid.UUID(agent_id)
    assert recipient.account_last4 == "6789"
    actions = set((await session.execute(select(AuditLog.action))).scalars())
    assert {"agent.guarantor_confirmed", "agent.face_confirmed", "agent.approve"} <= actions
    approved = (await session.execute(select(Notification).where(Notification.kind == "approved"))).scalar_one()
    assert approved.recipient_id == uuid.UUID(agent_id)

    r = await web.post(f"/v1/admin/agents/{agent_id}/reveal-nin", headers=ops)
    assert r.json() == {"nin": NIN}
    assert "agent.nin_revealed" in set((await session.execute(select(AuditLog.action))).scalars())


async def test_bank_name_mismatch_blocks_approval_and_support_cannot_act(
    web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway, session: AsyncSession
) -> None:
    bank = await _join(web, await _agent_session(web, sms), account="9999999999")
    assert bank["matches"] is False
    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(web, admin.email, secret)).access_token}"}
    agent_id = (await web.get("/v1/admin/agents", headers=ops)).json()["items"][0]["id"]
    await web.post(f"/v1/admin/agents/{agent_id}/guarantor-confirmed", headers=ops)
    detail = (await web.get(f"/v1/admin/agents/{agent_id}", headers=ops)).json()
    assert detail["blockers"] == ["face_not_confirmed", "bank_name_mismatch"]
    assert any(c["state"] == "mismatch" for c in detail["checks"])

    support, s_secret = await make_admin(session, "help@example.com", AdminRole.support)
    sup = {"Authorization": f"Bearer {(await sign_in(web, support.email, s_secret)).access_token}"}
    assert (await web.get(f"/v1/admin/agents/{agent_id}", headers=sup)).json()["can_see_documents"] is False
    assert (await web.post(f"/v1/admin/agents/{agent_id}/reveal-nin", headers=sup)).status_code == 403
    assert (await web.post(f"/v1/admin/agents/{agent_id}/approve", headers=sup)).status_code == 403

    r = await web.post(
        f"/v1/admin/agents/{agent_id}/request-bank-fix", json={"reason": "Use your own account"}, headers=ops
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "applicant"
    assert r.json()["bank_fix_reason"] == "Use your own account"


async def _agent(session: AsyncSession, phone: str = "+2348035550101") -> Agent:
    agent = Agent(phone_e164=phone, display_name="Emem O.", status="active", transport_mode="bicycle", tier="T0",
                  channel="pwa")  # fmt: skip
    session.add(agent)
    await session.flush()
    return agent


async def test_an_offer_goes_by_push_and_never_by_sms(session: AsyncSession) -> None:
    """Founder, 10 Dec 2026: an online agent watches the app; offers are push and in-app only."""
    agent = await _agent(session)
    push, text = FakePush(), FakeSms()
    await notices.subscribe(session, "agent", agent.id, endpoint="https://push.example/a", p256dh="k", auth="a")
    data = {"earn": "1,200", "items": 3, "area": "Ewet", "seconds": 90, "vehicle": "Bicycle", "url": "/agent"}
    first = await notices.queue(session, "agent", agent.id, "offer", data)
    assert await notices.deliver(session, first.id, push=push, sms=text) == "sent"
    assert len(push.sent) == 1
    assert text.sent == []
    assert push.sent[0][1]["title"] == "New order · Bicycle"
    # Queued before `near` existed (old data with `area`): still delivered, never the customer's area.
    assert push.sent[0][1]["body"].startswith("Near the market. You earn ₦1,200 for 3 items.")

    push.gone_endpoints.add("https://push.example/a")  # the browser dropped the subscription
    second = await notices.queue(session, "agent", agent.id, "offer", data)
    assert await notices.deliver(session, second.id, push=push, sms=text) == "skipped"  # the app shows it
    assert (await session.execute(select(func.count()).select_from(PushSubscription))).scalar_one() == 0
    assert text.sent == []


async def test_status_sms_sent_once_and_not_again_on_repeat(session: AsyncSession) -> None:
    agent = await _agent(session)
    text = FakeSms()
    row = await notices.queue(session, "agent", agent.id, "approved", {"url": "/agent"})
    await notices.deliver(session, row.id, push=FakePush(enabled=False), sms=text)
    await notices.deliver(session, row.id, push=FakePush(enabled=False), sms=text)  # a retried job
    assert len(text.sent) == 1
    assert "approved" in text.sent[0][1]
    assert len(text.sent[0][1]) <= 160
    sms_log = (await session.execute(select(Notification).where(Notification.channel == "sms"))).scalar_one()
    assert sms_log.cost_kobo > 0


async def test_kyc_details_are_purged_after_retention_and_transport_changes_need_review(
    web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway, session: AsyncSession, media: FakeMediaStore
) -> None:
    from app.ops.maintenance import prune_rows
    from tests.conftest import db_exec

    await _join(web, await _agent_session(web, sms))
    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(web, admin.email, secret)).access_token}"}
    agent_id = (await web.get("/v1/admin/agents", headers=ops)).json()["items"][0]["id"]
    r = await web.post(f"/v1/admin/agents/{agent_id}/reject", json={"reason": "Selfie doesn't match"}, headers=ops)
    assert r.status_code == 200, r.text
    db_exec("UPDATE agents SET left_at = now() - interval '91 days' WHERE id = %s", agent_id)
    media.fail_deletes = True  # Cloudinary down: the row waits; the third failure tells ops
    for _ in range(3):
        assert (await prune_rows(get_settings()))["agent_kyc"] == 0
    assert db_exec("SELECT kind, ref FROM alerts WHERE kind = 'kyc_purge_failed'") == [("kyc_purge_failed", agent_id)]
    media.fail_deletes = False
    pruned = await prune_rows(get_settings())
    assert pruned["agent_kyc"] == 1
    assert len(media.deleted) == 2  # the selfie and the ID document
    assert db_exec("SELECT count(*) FROM media WHERE public_id = ANY(%s)", media.deleted) == [(0,)]
    row = db_exec("SELECT nin_enc, account_number_enc, selfie_media_id, nin_last4, purged_at IS NOT NULL "
                  "FROM agent_kyc")[0]  # fmt: skip
    assert row == (None, None, None, "8901", True)

    agent = await _agent(session, "+2348035550909")
    await session.commit()
    from app.agents.auth import issue

    auth = {"Authorization": f"Bearer {issue(agent, get_settings(), 30).access_token}"}
    r = await web.patch("/v1/agent/profile", json={"transport_mode": "motorbike", "job_alerts": "push"}, headers=auth)
    assert r.status_code == 200, r.text
    assert (r.json()["transport_mode"], r.json()["transport_change_pending"]) == ("bicycle", "motorbike")
    assert r.json()["job_alerts"] == "push"
    r = await web.post(f"/v1/admin/agents/{agent.id}/transport", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json()["transport_mode"] == "motorbike"


async def test_unblock_sign_in_clears_the_code_limit_for_that_phone(
    web: httpx.AsyncClient, sms: FakeSms, gateway: FakeGateway, session: AsyncSession
) -> None:
    from tests.conftest import db_exec

    await _join(web, await _agent_session(web, sms))
    db_exec("UPDATE settings SET value = '0' WHERE key = 'otp.resend_seconds'")
    db_exec("UPDATE settings SET value = '1' WHERE key = 'otp.max_per_phone_15m'")
    r = await web.post("/v1/agent/auth/otp", json={"phone": PHONE})
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")

    admin, secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    ops = {"Authorization": f"Bearer {(await sign_in(web, admin.email, secret)).access_token}"}
    agent_id = (await web.get("/v1/admin/agents", headers=ops)).json()["items"][0]["id"]
    r = await web.post(f"/v1/admin/agents/{agent_id}/unblock-sign-in", headers=ops)
    assert r.status_code == 200, r.text
    assert (await web.post("/v1/agent/auth/otp", json={"phone": PHONE})).status_code == 200
    actions = set((await session.execute(select(AuditLog.action))).scalars())
    assert "agent.unblock_sign_in" in actions
