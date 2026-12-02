"""WhatsApp Cloud API (Graph) over httpx: send, read receipts with typing, media."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
import structlog

from app.core.config import Settings
from app.media.ingest import download_capped

log = structlog.get_logger(__name__)

OUTSIDE_WINDOW = 131047  # "Re-engagement message": more than 24 h since the customer wrote
RETRYABLE_CODES = {4, 80007, 130429, 131000, 131016, 131048, 131056, 133004}  # rate limits, Meta-side errors


@dataclass(frozen=True)
class GraphError(Exception):
    status: int
    code: int | None
    title: str

    @property
    def retryable(self) -> bool:
        if self.code == OUTSIDE_WINDOW:
            return False
        network = self.status == 0  # no response at all: timeout, refused, DNS
        return network or self.status >= 500 or self.status == 429 or (self.code in RETRYABLE_CODES)

    def __str__(self) -> str:
        return f"graph error {self.status} code={self.code} {self.title}"


@dataclass(frozen=True)
class MediaInfo:
    url: str
    mime_type: str | None
    file_size: int | None


class GraphClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        if not settings.whatsapp_enabled:
            raise RuntimeError("WhatsApp is not configured")
        self._token = settings.wa_access_token.get_secret_value()  # type: ignore[union-attr]
        self._base = f"{settings.wa_graph_base_url.rstrip('/')}/{settings.wa_graph_version}"
        self._phone_id = settings.wa_phone_number_id
        self._timeout = settings.wa_timeout_seconds
        self._client = client
        self._local_http = settings.app_env == "dev"  # wa-simulate's fake Graph on localhost

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def _request(self, method: str, url: str, json: dict[str, Any] | None = None) -> dict[str, Any]:
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.request(method, url, json=json, headers=self._headers)
        except httpx.HTTPError as exc:
            raise GraphError(0, None, type(exc).__name__) from exc
        finally:
            if self._client is None:
                await client.aclose()
        try:
            data: dict[str, Any] = response.json()
        except ValueError:
            data = {}
        if response.status_code // 100 != 2:
            error = data.get("error", {}) if isinstance(data, dict) else {}
            raise GraphError(response.status_code, error.get("code"), str(error.get("message", ""))[:200])
        return data

    async def send(self, payload: dict[str, Any]) -> str:
        data = await self._request("POST", f"{self._base}/{self._phone_id}/messages", payload)
        return str(data["messages"][0]["id"])

    async def mark_read(self, wamid: str, typing: bool = True) -> None:
        body: dict[str, Any] = {"messaging_product": "whatsapp", "status": "read", "message_id": wamid}
        if typing:
            body["typing_indicator"] = {"type": "text"}
        await self._request("POST", f"{self._base}/{self._phone_id}/messages", body)

    async def media_info(self, media_id: str) -> MediaInfo:
        data = await self._request("GET", f"{self._base}/{media_id}")
        return MediaInfo(str(data["url"]), data.get("mime_type"), data.get("file_size"))

    async def download(self, url: str, max_bytes: int) -> tuple[bytes, str | None]:
        if self._client is not None:
            return await download_capped(self._client, url, max_bytes, self._headers, allow_local_http=self._local_http)
        async with httpx.AsyncClient(follow_redirects=True, timeout=self._timeout) as client:
            return await download_capped(client, url, max_bytes, self._headers, allow_local_http=self._local_http)
