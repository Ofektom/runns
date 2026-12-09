"""Admin Settings screen API (Phase 4B, 0.1): list, owner-only edits, type checks, audit."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.catalog.seed import run_seed
from app.core.config import get_settings
from tests.conftest import db_exec
from tests.factories import SignedIn, make_admin, sign_in


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    await session.commit()


async def _admin(client: httpx.AsyncClient, session: AsyncSession, role: AdminRole) -> SignedIn:
    email = f"settings-{role.value}@example.com"
    _, secret = await make_admin(session, email, role)
    return await sign_in(client, email, secret)


async def test_every_admin_can_read_and_search_settings(client: httpx.AsyncClient, session: AsyncSession) -> None:
    support = await _admin(client, session, AdminRole.support)
    r = await client.get("/v1/admin/settings", headers=support.headers)
    assert r.status_code == 200, r.text
    items = {i["key"]: i for i in r.json()["items"]}
    margin = items["float.safety_margin_kobo"]
    assert (margin["type"], margin["stored"], margin["is_default"]) == ("number", True, True)
    assert items["features.order_live_gps"]["type"] == "boolean"
    found = (await client.get("/v1/admin/settings", params={"q": "OTP"}, headers=support.headers)).json()["items"]
    assert found
    assert all("otp" in i["key"] or "otp" in (i["description"] or "").lower() for i in found)


async def test_only_owners_edit_and_every_edit_is_audited(client: httpx.AsyncClient, session: AsyncSession) -> None:
    ops = await _admin(client, session, AdminRole.ops)
    owner = await _admin(client, session, AdminRole.owner)
    body = {"value": 150, "reason": "indoor phones"}
    assert (
        await client.patch("/v1/admin/settings/agents.online_max_accuracy_m", json=body, headers=ops.headers)
    ).status_code == 403

    r = await client.patch("/v1/admin/settings/agents.online_max_accuracy_m", json=body, headers=owner.headers)
    assert r.status_code == 200, r.text
    assert (r.json()["value"], r.json()["is_default"]) == (150, False)
    assert db_exec("select value from settings where key = 'agents.online_max_accuracy_m'") == [(150,)]
    rows = db_exec(
        "select before, after from audit_log where action = 'settings.updated'"
        " and entity_id = 'agents.online_max_accuracy_m'"
    )
    assert rows == [({"value": 200}, {"value": 150, "reason": "indoor phones"})]


@pytest.mark.parametrize(
    ("key", "value", "status"),
    [
        ("agents.online_max_accuracy_m", "150", 422),  # text for a number
        ("agents.online_max_accuracy_m", 150.5, 422),  # whole numbers stay whole
        ("features.order_live_gps", 1, 422),  # a number for true/false
        ("agents.max_km", {"walker": 30}, 422),  # an object keeps its keys
        ("agents.max_km", {"walker": 30, "bicycle": 30, "motorbike": 30}, 200),
        ("no.such.key", 1, 404),
    ],
)
async def test_edits_are_type_checked(
    client: httpx.AsyncClient, session: AsyncSession, key: str, value: object, status: int
) -> None:
    owner = await _admin(client, session, AdminRole.owner)
    r = await client.patch(f"/v1/admin/settings/{key}", json={"value": value, "reason": "check"}, headers=owner.headers)
    assert r.status_code == status, r.text


async def test_a_reason_is_required(client: httpx.AsyncClient, session: AsyncSession) -> None:
    owner = await _admin(client, session, AdminRole.owner)
    r = await client.patch(
        "/v1/admin/settings/features.disputes", json={"value": True, "reason": ""}, headers=owner.headers
    )
    assert r.status_code == 422


async def test_config_checks_list_missing_settings(client: httpx.AsyncClient, session: AsyncSession) -> None:
    support = await _admin(client, session, AdminRole.support)
    assert (await client.get("/v1/admin/settings/checks", headers=support.headers)).json() == {
        "env_missing": [],
        "settings_missing": [],
    }
    db_exec("delete from settings where key = 'features.disputes'")
    body = (await client.get("/v1/admin/settings/checks", headers=support.headers)).json()
    assert body["settings_missing"] == ["features.disputes"]
