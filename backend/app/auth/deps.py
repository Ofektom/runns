"""FastAPI dependencies: the signed-in admin and role checks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole, AdminUser
from app.auth import service
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.errors import ProblemError
from app.core.http import client_ip

_bearer = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def request_meta(request: Request) -> service.RequestMeta:
    return service.RequestMeta(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


MetaDep = Annotated[service.RequestMeta, Depends(request_meta)]


async def current_admin(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AdminUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ProblemError(401, "Unauthorized", "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    return await service.authenticate_access(session, credentials.credentials, settings)


CurrentAdmin = Annotated[AdminUser, Depends(current_admin)]


def require_roles(*roles: AdminRole) -> Callable[[AdminUser], Awaitable[AdminUser]]:
    allowed = set(roles)

    async def _check(admin: CurrentAdmin) -> AdminUser:
        if admin.role not in allowed:
            raise ProblemError(403, "Forbidden", "Your role cannot do this.")
        return admin

    return _check
