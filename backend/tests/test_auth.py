"""Admin sign-in: password, TOTP enrolment and verification, refresh, logout, roles, audit."""

from __future__ import annotations

import httpx
import pyotp
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.auth import totp
from tests.conftest import db_exec
from tests.factories import PASSWORD, code_for, make_admin, sign_in


async def _challenge(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = await client.post("/v1/admin/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


async def test_login_then_totp_issues_tokens_and_cookie(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session)
    step = await _challenge(client, "ops@example.com")
    assert step["next"] == "totp"
    assert step["otpauth_uri"] is None

    r = await client.post(
        "/v1/admin/auth/totp", json={"challenge_token": step["challenge_token"], "code": code_for(secret)}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["admin"]["role"] == "ops"
    assert body["expires_in"] == 900
    cookie = r.headers["set-cookie"]
    assert "runns_refresh=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/v1/admin/auth" in cookie

    me = await client.get("/v1/admin/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ops@example.com"


async def test_email_is_case_insensitive(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await make_admin(session)
    assert (await _challenge(client, "OPS@Example.Com"))["next"] == "totp"


@pytest.mark.parametrize("email", ["ops@example.com", "nobody@example.com"])
async def test_wrong_password_and_unknown_email_look_the_same(
    client: httpx.AsyncClient, session: AsyncSession, email: str
) -> None:
    await make_admin(session)
    r = await client.post("/v1/admin/auth/login", json={"email": email, "password": "wrong-password"})
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["detail"] == "Invalid email or password."


async def test_lockout_after_repeated_failures(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await make_admin(session)
    for _ in range(3):  # LOGIN_MAX_FAILURES=3 in tests
        r = await client.post("/v1/admin/auth/login", json={"email": "ops@example.com", "password": "nope"})
        assert r.status_code == 401
    r = await client.post("/v1/admin/auth/login", json={"email": "ops@example.com", "password": PASSWORD})
    assert r.status_code == 429
    actions = [row[0] for row in db_exec("SELECT action FROM audit_log ORDER BY created_at")]
    assert actions.count("admin.login_failed") == 3


async def test_first_sign_in_enrols_totp(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await make_admin(session, enrolled=False)
    db_exec("UPDATE admin_users SET totp_secret_enc = NULL")
    step = await _challenge(client, "ops@example.com")
    assert step["next"] == "enrol"
    uri = step["otpauth_uri"]
    assert uri.startswith("otpauth://totp/")
    secret = pyotp.parse_uri(uri).secret

    # Signing in again before finishing shows the same secret (a scanned QR keeps working).
    assert pyotp.parse_uri((await _challenge(client, "ops@example.com"))["otpauth_uri"]).secret == secret

    r = await client.post(
        "/v1/admin/auth/totp", json={"challenge_token": step["challenge_token"], "code": code_for(secret)}
    )
    assert r.status_code == 200
    assert r.json()["admin"]["totp_enabled"] is True
    assert (await _challenge(client, "ops@example.com"))["next"] == "totp"
    actions = {row[0] for row in db_exec("SELECT action FROM audit_log")}
    assert {"admin.totp_enrolled", "admin.login"} <= actions


async def test_wrong_and_replayed_codes_are_rejected(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session)
    step = await _challenge(client, "ops@example.com")
    bad = await client.post("/v1/admin/auth/totp", json={"challenge_token": step["challenge_token"], "code": "000000"})
    if code_for(secret) != "000000":
        assert bad.status_code == 401

    code = code_for(secret)
    ok = await client.post("/v1/admin/auth/totp", json={"challenge_token": step["challenge_token"], "code": code})
    assert ok.status_code == 200
    step2 = await _challenge(client, "ops@example.com")
    replay = await client.post("/v1/admin/auth/totp", json={"challenge_token": step2["challenge_token"], "code": code})
    assert replay.status_code == 401


def test_totp_window_accepts_one_step_either_side() -> None:
    secret = totp.new_secret()
    now = 1_800_000_000.0
    current = int(now // 30)
    t = pyotp.TOTP(secret)
    assert totp.verify(secret, t.at((current - 1) * 30), None, now) == current - 1
    assert totp.verify(secret, t.at((current + 1) * 30), None, now) == current + 1
    assert totp.verify(secret, t.at((current + 2) * 30), None, now) is None
    assert totp.verify(secret, t.at(current * 30), current, now) is None  # replay of the same step
    assert totp.verify(secret, "12ab56", None, now) is None


async def test_refresh_rotates_and_needs_custom_header(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session)
    await sign_in(client, "ops@example.com", secret)
    assert (await client.post("/v1/admin/auth/refresh")).status_code == 403  # no X-Requested-With

    r = await client.post("/v1/admin/auth/refresh", headers={"X-Requested-With": "test"})
    assert r.status_code == 200
    assert "runns_refresh=" in r.headers["set-cookie"]
    assert r.json()["admin"]["email"] == "ops@example.com"


async def test_refresh_without_cookie_is_401(client: httpx.AsyncClient) -> None:
    r = await client.post("/v1/admin/auth/refresh", headers={"X-Requested-With": "test"})
    assert r.status_code == 401


async def test_logout_revokes_access_and_refresh(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session)
    signed = await sign_in(client, "ops@example.com", secret)
    refresh_cookie = client.cookies.get("runns_refresh")
    assert refresh_cookie

    r = await client.post("/v1/admin/auth/logout", headers=signed.headers)
    assert r.status_code == 204
    assert (await client.get("/v1/admin/me", headers=signed.headers)).status_code == 401

    client.cookies.set("runns_refresh", refresh_cookie, path="/v1/admin/auth")
    r = await client.post("/v1/admin/auth/refresh", headers={"X-Requested-With": "test"})
    assert r.status_code == 401
    assert "admin.logout" in {row[0] for row in db_exec("SELECT action FROM audit_log")}


async def test_missing_or_garbage_token_is_401(client: httpx.AsyncClient) -> None:
    assert (await client.get("/v1/admin/me")).status_code == 401
    r = await client.get("/v1/admin/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["title"] == "Unauthorized"


async def test_challenge_token_cannot_be_used_as_access_token(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await make_admin(session)
    step = await _challenge(client, "ops@example.com")
    r = await client.get("/v1/admin/me", headers={"Authorization": f"Bearer {step['challenge_token']}"})
    assert r.status_code == 401


async def test_roles_owner_manages_users_others_forbidden(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, owner_secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    _, ops_secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    owner = await sign_in(client, "owner@example.com", owner_secret)
    ops = await sign_in(client, "ops@example.com", ops_secret)

    assert (await client.get("/v1/admin/users", headers=ops.headers)).status_code == 403
    r = await client.get("/v1/admin/users", headers=owner.headers)
    assert r.status_code == 200
    assert {a["email"] for a in r.json()["items"]} == {"owner@example.com", "ops@example.com"}

    r = await client.post(
        "/v1/admin/users",
        headers=owner.headers,
        json={"email": "fin@example.com", "name": "Fin", "role": "finance", "password": "finance-password-1"},
    )
    assert r.status_code == 201
    assert r.json()["totp_enabled"] is False
    dup = await client.post(
        "/v1/admin/users",
        headers=owner.headers,
        json={"email": "FIN@example.com", "name": "Fin", "role": "finance", "password": "finance-password-1"},
    )
    assert dup.status_code == 409

    new_admin = await _challenge(client, "fin@example.com", "finance-password-1")
    assert new_admin["next"] == "enrol"


async def test_users_pagination(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    for i in range(3):
        await make_admin(session, f"s{i}@example.com", AdminRole.support)
    owner = await sign_in(client, "owner@example.com", secret)
    first = (await client.get("/v1/admin/users?limit=2", headers=owner.headers)).json()
    assert len(first["items"]) == 2
    second = (await client.get(f"/v1/admin/users?limit=2&cursor={first['next_cursor']}", headers=owner.headers)).json()
    assert len(second["items"]) == 2
    assert second["next_cursor"] is None
    assert not {a["id"] for a in first["items"]} & {a["id"] for a in second["items"]}


async def test_role_change_revokes_sessions_and_is_audited(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, owner_secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    target, ops_secret = await make_admin(session, "ops@example.com", AdminRole.ops)
    owner = await sign_in(client, "owner@example.com", owner_secret)
    ops = await sign_in(client, "ops@example.com", ops_secret)

    r = await client.patch(f"/v1/admin/users/{target.id}", headers=owner.headers, json={"role": "support"})
    assert r.status_code == 200
    assert r.json()["role"] == "support"
    assert (await client.get("/v1/admin/me", headers=ops.headers)).status_code == 401

    rows = db_exec("SELECT before->>'role', after->>'role' FROM audit_log WHERE action = 'admin.user_updated'")
    assert rows == [("ops", "support")]


async def test_reset_totp_forces_enrolment(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, owner_secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    target, _ = await make_admin(session, "ops@example.com", AdminRole.ops)
    owner = await sign_in(client, "owner@example.com", owner_secret)
    r = await client.patch(f"/v1/admin/users/{target.id}", headers=owner.headers, json={"reset_totp": True})
    assert r.status_code == 200
    assert (await _challenge(client, "ops@example.com"))["next"] == "enrol"


async def test_last_owner_cannot_be_removed(client: httpx.AsyncClient, session: AsyncSession) -> None:
    owner_row, secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    owner = await sign_in(client, "owner@example.com", secret)
    r = await client.patch(f"/v1/admin/users/{owner_row.id}", headers=owner.headers, json={"role": "ops"})
    assert r.status_code == 409
    r = await client.patch(f"/v1/admin/users/{owner_row.id}", headers=owner.headers, json={"is_active": False})
    assert r.status_code == 409


async def test_deactivated_admin_cannot_sign_in(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await make_admin(session)
    db_exec("UPDATE admin_users SET is_active = false")
    r = await client.post("/v1/admin/auth/login", json={"email": "ops@example.com", "password": PASSWORD})
    assert r.status_code == 401


async def test_audit_log_is_append_only(session: AsyncSession) -> None:
    import psycopg

    await make_admin(session)
    db_exec("INSERT INTO audit_log (id, action) VALUES (gen_random_uuid(), 'test.event')")
    with pytest.raises(psycopg.errors.RaiseException):
        db_exec("UPDATE audit_log SET action = 'changed'")
    with pytest.raises(psycopg.errors.RaiseException):
        db_exec("DELETE FROM audit_log")


async def test_audit_rows_never_hold_secrets(client: httpx.AsyncClient, session: AsyncSession) -> None:
    _, owner_secret = await make_admin(session, "owner@example.com", AdminRole.owner)
    owner = await sign_in(client, "owner@example.com", owner_secret)
    await client.post(
        "/v1/admin/users",
        headers=owner.headers,
        json={"email": "fin@example.com", "name": "Fin", "role": "finance", "password": "finance-password-1"},
    )
    dumped = " ".join(str(r) for r in db_exec("SELECT before::text, after::text FROM audit_log"))
    assert "finance-password-1" not in dumped
    assert "password" not in dumped
    assert "totp_secret" not in dumped


async def test_cookie_secure_flag_outside_dev(
    client: httpx.AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    _, secret = await make_admin(session)
    monkeypatch.setenv("SECURE_COOKIES", "true")
    monkeypatch.setenv("REFRESH_COOKIE_PATH", "/api/v1/admin/auth")
    get_settings.cache_clear()
    step = await _challenge(client, "ops@example.com")
    r = await client.post(
        "/v1/admin/auth/totp", json={"challenge_token": step["challenge_token"], "code": code_for(secret)}
    )
    cookie = r.headers["set-cookie"]
    assert "Secure" in cookie
    assert "Path=/api/v1/admin/auth" in cookie
