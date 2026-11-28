"""Request helpers: request ids and the client IP behind trusted proxies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings
from app.core.ids import uuid7
from app.core.logging import request_id_var

REQUEST_ID_HEADER = "X-Request-ID"


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        rid = incoming if 0 < len(incoming) <= 64 and incoming.replace("-", "").isalnum() else str(uuid7())
        token = request_id_var.set(rid)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers[REQUEST_ID_HEADER] = rid
        return response


def client_ip(request: Request) -> str | None:
    """Client IP, trusting exactly TRUSTED_PROXY_HOPS entries of X-Forwarded-For (1 on Render: its proxy only)."""
    hops = get_settings().trusted_proxy_hops
    direct = request.client.host if request.client else None
    if hops <= 0:
        return direct
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if not forwarded:
        return direct
    # The rightmost `hops` entries were appended by our proxies; the one before them is the client.
    index = max(len(forwarded) - hops, 0)
    return forwarded[index] if index < len(forwarded) else forwarded[0]
