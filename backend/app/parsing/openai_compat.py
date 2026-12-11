"""`ParserProvider` for any OpenAI-compatible chat API (Groq, Cloudflare Workers AI, Gemini).

Plain httpx, no SDK and no retries: the chain (`parsing.chain`) is the retry. Each method
returns its answer with one `AiAttempt`, or raises `LlmUnavailable` carrying the failed
attempt and its outcome: `rate_limited` (429), `timeout`, `error` (connection, 5xx, other
status) or `invalid` (no JSON, or JSON that fails `LlmAnswer` / `ReadAnswer` / `CodeAnswer`).

Only fixed prompts, masked list lines and list or item photos leave the server.
"""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Sequence
from typing import Any, TypeVar

import httpx
import structlog
from pydantic import BaseModel, ValidationError

from app.parsing.attempts import AiAttempt, Outcome, Purpose, attempt_for
from app.parsing.llm import (
    CODE_PROMPT,
    SYSTEM_PROMPT,
    VISION_PROMPT,
    CodeAnswer,
    CodeRead,
    LlmAnswer,
    LlmRequest,
    LlmResult,
    LlmUnavailable,
    ReadAnswer,
    ReadResult,
)
from app.parsing.providers import ProviderConfig

log = structlog.get_logger(__name__)

M = TypeVar("M", bound=BaseModel)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
MAX_RETRY_AFTER_SECONDS = 24 * 3600


def retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return min(float(value), MAX_RETRY_AFTER_SECONDS) if value else None
    except ValueError:
        return None


def outcome_of(exc: httpx.HTTPError) -> Outcome:
    return "timeout" if isinstance(exc, httpx.TimeoutException) else "error"


def status_outcome(status: int) -> Outcome:
    return "rate_limited" if status == 429 else "error"


def extract_json(content: str) -> Any:
    """The JSON object in a model's answer, tolerating reasoning tags and code fences."""
    text = _THINK.sub("", content).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def schema_instruction(model: type[BaseModel]) -> str:
    return "\n\nAnswer with one JSON object only, no other text, matching this JSON schema:\n" + json.dumps(
        model.model_json_schema(), separators=(",", ":")
    )


class OpenAICompatParser:
    """One provider. `ChainParser` tries several in order."""

    def __init__(self, config: ProviderConfig, timeout_seconds: float, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.provider = config.name
        self._timeout = timeout_seconds
        self._client = client  # tests inject a mocked client

    # ---- ParserProvider ----

    async def map_lines(self, request: LlmRequest) -> LlmResult:
        model = self._model("text")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT + schema_instruction(LlmAnswer)},
            {"role": "user", "content": request.prompt()},
        ]
        answer, attempt = await self._ask("text", model, messages, LlmAnswer, max_tokens=4_000)
        return LlmResult(answer, (attempt,))

    async def read_list(self, pages: Sequence[bytes]) -> ReadResult:
        """Pages in batches of `max_images`; lines joined, confidence the lowest of the batches."""
        model = self._model("vision")
        size = max(1, self.config.max_images)
        lines: list[str] = []
        confidence = 1.0
        tokens_in = tokens_out = latency = 0
        for at in range(0, max(1, len(pages)), size):
            batch = pages[at : at + size]
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": VISION_PROMPT + schema_instruction(ReadAnswer)},
                {
                    "role": "user",
                    "content": [*map(_image_part, batch), {"type": "text", "text": "Read this shopping list."}],
                },
            ]
            try:
                answer, attempt = await self._ask("vision", model, messages, ReadAnswer, max_tokens=2_000)
            except LlmUnavailable as exc:
                if exc.attempts and (tokens_in or latency):  # earlier batches still count
                    exc.attempts = (_merge(exc.attempts[0], tokens_in, tokens_out, latency),)
                raise
            lines.extend(line.strip() for line in answer.lines if line.strip())
            confidence = min(confidence, float(answer.confidence))
            tokens_in += attempt.input_tokens
            tokens_out += attempt.output_tokens
            latency += attempt.latency_ms or 0
        merged = attempt_for(self.provider, model, "vision", "ok", tokens_in, tokens_out, latency_ms=latency)
        return ReadResult(tuple(lines), confidence, (merged,))

    async def read_code(self, image: bytes) -> CodeRead:
        model = self._model("vision")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": CODE_PROMPT + schema_instruction(CodeAnswer)},
            {"role": "user", "content": [_image_part(image), {"type": "text", "text": "Read the handwritten code."}]},
        ]
        answer, attempt = await self._ask("vision", model, messages, CodeAnswer, max_tokens=1_000)
        code = (answer.code or "").strip()
        return CodeRead(code if re.fullmatch(r"\d{3}", code) else None, float(answer.confidence), (attempt,))

    # ---- one request ----

    def _model(self, kind: Purpose) -> str:
        model = self.config.model(kind)
        if not model:
            raise LlmUnavailable("no_model", (attempt_for(self.provider, "-", kind, "error"),))
        return model

    def _body(
        self, model: str, messages: list[dict[str, Any]], answer: type[BaseModel], max_tokens: int
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
        if self.config.json_mode == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": answer.__name__, "schema": answer.model_json_schema(), "strict": False},
            }
        elif self.config.json_mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"  # matching a list needs little thought; keeps tokens down
        return body

    async def _ask(
        self, purpose: Purpose, model: str, messages: list[dict[str, Any]], answer: type[M], *, max_tokens: int
    ) -> tuple[M, AiAttempt]:
        body = self._body(model, messages, answer, max_tokens)
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        client = self._client or httpx.AsyncClient(timeout=self._timeout * (2 if purpose == "vision" else 1))
        started = time.monotonic()

        def failed(outcome: Outcome, reason: str, tokens: tuple[int, int] = (0, 0)) -> LlmUnavailable:
            ms = int((time.monotonic() - started) * 1000)
            attempt = attempt_for(self.provider, model, purpose, outcome, *tokens, latency_ms=ms)
            return LlmUnavailable(reason, (attempt,))

        try:
            response = await client.post(f"{self.config.base_url}/chat/completions", json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise failed(outcome_of(exc), type(exc).__name__) from exc
        finally:
            if self._client is None:
                await client.aclose()
        if response.status_code != 200:
            error = failed(status_outcome(response.status_code), f"status_{response.status_code}")
            error.retry_after = retry_after_seconds(response)
            log.warning("ai_call_failed", provider=self.provider, model=model, status=response.status_code)
            raise error
        try:
            payload = response.json()
            usage = payload.get("usage") or {}
            tokens = (int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
            content = payload["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise failed("invalid", "unexpected_response") from exc
        try:
            parsed = answer.model_validate(extract_json(content))
        except (ValueError, ValidationError) as exc:  # JSONDecodeError is a ValueError
            log.warning("ai_answer_invalid", provider=self.provider, model=model)
            raise failed("invalid", "invalid_answer", tokens) from exc
        ms = int((time.monotonic() - started) * 1000)
        return parsed, attempt_for(self.provider, model, purpose, "ok", *tokens, latency_ms=ms)


def _image_part(jpeg: bytes) -> dict[str, Any]:
    data = base64.b64encode(jpeg).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}


def _merge(attempt: AiAttempt, tokens_in: int, tokens_out: int, latency: int) -> AiAttempt:
    from dataclasses import replace

    return replace(
        attempt,
        input_tokens=attempt.input_tokens + tokens_in,
        output_tokens=attempt.output_tokens + tokens_out,
        latency_ms=(attempt.latency_ms or 0) + latency,
    )
