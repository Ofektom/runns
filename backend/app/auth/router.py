"""Admin authentication endpoints under /v1/admin/auth."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Header, Response

from app.auth import service
from app.auth.deps import CurrentAdmin, MetaDep, SessionDep, SettingsDep
from app.auth.schemas import AdminOut, LoginRequest, LoginResponse, TokenResponse, TotpRequest
from app.core.config import Settings
from app.core.errors import ProblemError

router = APIRouter(prefix="/v1/admin/auth", tags=["admin-auth"])

REFRESH_COOKIE = "runns_refresh"


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_ttl_seconds,
        httponly=True,
        secure=settings.cookies_secure,
        samesite="strict",
        path=settings.refresh_cookie_path,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=settings.refresh_cookie_path,
        secure=settings.cookies_secure,
        httponly=True,
        samesite="strict",
    )


def _token_response(issued: service.IssuedTokens, settings: Settings) -> TokenResponse:
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=settings.access_token_ttl_seconds,
        admin=service.to_out(issued.admin),
    )


def _require_xhr(x_requested_with: str | None) -> None:
    # Cookie-authenticated endpoints need a custom header: a cross-site form cannot set it.
    if not x_requested_with:
        raise ProblemError(403, "Forbidden", "Missing X-Requested-With header.")


@router.post("/login", response_model=LoginResponse)
async def login(body: LoginRequest, session: SessionDep, settings: SettingsDep, meta: MetaDep) -> LoginResponse:
    challenge, next_step, uri = await service.login(session, body.email, body.password, settings, meta)
    return LoginResponse(challenge_token=challenge, next=next_step, otpauth_uri=uri)


@router.post("/totp", response_model=TokenResponse)
async def verify_totp(
    body: TotpRequest, response: Response, session: SessionDep, settings: SettingsDep, meta: MetaDep
) -> TokenResponse:
    issued = await service.verify_totp(session, body.challenge_token, body.code, settings, meta)
    _set_refresh_cookie(response, issued.refresh_token, settings)
    return _token_response(issued, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    runns_refresh: Annotated[str | None, Cookie()] = None,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> TokenResponse:
    _require_xhr(x_requested_with)
    if not runns_refresh:
        raise ProblemError(401, "Unauthorized", "Sign in to continue.")
    try:
        issued = await service.refresh(session, runns_refresh, settings)
    except ProblemError:
        _clear_refresh_cookie(response, settings)
        raise
    _set_refresh_cookie(response, issued.refresh_token, settings)
    return _token_response(issued, settings)


@router.post("/logout", status_code=204)
async def logout(
    admin: CurrentAdmin,
    session: SessionDep,
    settings: SettingsDep,
    meta: MetaDep,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> Response:
    _require_xhr(x_requested_with)
    await service.logout(session, admin, meta)
    response = Response(status_code=204)
    _clear_refresh_cookie(response, settings)
    return response


me_router = APIRouter(prefix="/v1/admin", tags=["admin"])


@me_router.get("/me", response_model=AdminOut)
async def me(admin: CurrentAdmin) -> AdminOut:
    return service.to_out(admin)
