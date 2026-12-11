"""LLM fallback for list lines the rules couldn't resolve (ParserProvider).

The request carries only those lines (phone numbers and known names masked) and the
catalog (slug, name, aliases, unit). The answer maps each line to a catalog slug or to
nothing; a slug that isn't in the catalog is discarded. The LLM never returns prices.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import structlog
from pydantic import BaseModel, Field

from app.catalog.price_index import UYO, PriceIndex
from app.parsing.rules import mask_phone_numbers

log = structlog.get_logger(__name__)

SYSTEM_PROMPT = """You map lines from a Nigerian open-market shopping list (Uyo, Akwa Ibom) to a \
catalog. Lines may use Pidgin, Ibibio, Igbo or Yoruba food names, typos and local units \
(cup, custard bucket, heap, bundle, tuber).

For each numbered line, return the catalog slug of the item it asks for, or null when no \
catalog item fits or the line isn't a shopping item. Never invent a slug. Give the \
quantity and the unit exactly as the line states them (never convert one unit into another), \
and spend_naira when the line states an amount of money to spend. Don't guess prices."""


class LlmLine(BaseModel):
    index: int = Field(description="the number of the line in the request")
    slug: str | None = Field(description="catalog slug, or null")
    quantity: float | None = Field(default=None, description="quantity as written, if stated")
    unit: str | None = Field(default=None, description="unit as written, if stated")
    spend_naira: int | None = Field(default=None, description="money to spend, if stated")


class LlmAnswer(BaseModel):
    lines: list[LlmLine]


@dataclass(frozen=True)
class LlmRequest:
    lines: tuple[str, ...]  # masked
    catalog: tuple[tuple[str, str, tuple[str, ...], str], ...]  # (slug, name, aliases, units sold in)

    def prompt(self) -> str:
        catalog = "\n".join(
            f"{slug} | {name} | {', '.join(aliases)} | {unit}" for slug, name, aliases, unit in self.catalog
        )
        lines = "\n".join(f"{i}. {line}" for i, line in enumerate(self.lines))
        return f"Catalog (slug | name | other names | units sold in):\n{catalog}\n\nLines:\n{lines}"


@dataclass(frozen=True)
class LlmUsage:
    provider: str
    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class LlmResult:
    answer: LlmAnswer
    usage: LlmUsage | None = None


VISION_PROMPT = """This is a photo or scan of a shopping list from a Nigerian open market (Uyo). \
Copy each shopping line exactly as written, one per entry: the item and any quantity, unit \
or amount of money (for example "garri 2 paint", "ugwu 1000", "tomatoes 2k"). Skip anything \
that is not a shopping item: titles, dates, names, phone numbers, addresses, signatures, \
totals. Don't correct spellings or guess prices. Set confidence from 0 to 1 for how clearly \
you could read the list; if it isn't a shopping list or you can't read it, return no lines \
and a low confidence."""


class ReadAnswer(BaseModel):
    lines: list[str] = Field(description="each shopping line as written")
    confidence: float = Field(ge=0, le=1, description="how clearly the list could be read")


@dataclass(frozen=True)
class ReadResult:
    lines: tuple[str, ...]
    confidence: float
    usage: LlmUsage | None = None


CODE_PROMPT = """This photo was taken by a market shopping agent. Somewhere in it there should be \
a card or paper with a 3-digit number written on it by hand. Return that number. If you can't \
see a handwritten 3-digit number, return null. Set confidence from 0 to 1 for how clearly you \
could read it. Ignore prices, phone numbers and printed text."""


class CodeAnswer(BaseModel):
    code: str | None = Field(description="the handwritten 3-digit number, or null")
    confidence: float = Field(ge=0, le=1)


@dataclass(frozen=True)
class CodeRead:
    code: str | None  # three digits, or None when unreadable
    confidence: float
    usage: LlmUsage | None = None


class LlmUnavailable(Exception):
    """The provider failed, timed out or declined; callers fall back to rules only."""


class ParserProvider(Protocol):
    async def map_lines(self, request: LlmRequest) -> LlmResult: ...

    async def read_list(self, pages: Sequence[bytes]) -> ReadResult:
        """Read the lines of a list from JPEG pages (photos, scans, PDF pages)."""
        ...

    async def read_code(self, image: bytes) -> CodeRead:
        """Read the handwritten 3-digit proof code in an agent's photo (4B Part D)."""
        ...


def build_request(lines: Sequence[str], index: PriceIndex, redact: Sequence[str] = (), city: str = UYO) -> LlmRequest:
    masked = []
    for line in lines:
        text = mask_phone_numbers(line)
        for name in redact:
            if name and len(name) >= 2:
                text = re.sub(re.escape(name), "[name]", text, flags=re.IGNORECASE)
        masked.append(text)
    catalog = tuple(
        (i.slug, i.name, i.aliases, " / ".join(u.name for u in i.units_in(city)))
        for i in sorted(index.items, key=lambda i: i.slug)
    )
    return LlmRequest(lines=tuple(masked), catalog=catalog)


class AnthropicParser:
    """Claude through the official SDK, structured output validated against `LlmAnswer`."""

    provider = "anthropic"

    def __init__(self, api_key: str, model: str, timeout_seconds: float, http_client: Any = None) -> None:
        self.model = model
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._http_client = http_client  # tests inject a mock transport (the SDK uses httpx2)

    async def map_lines(self, request: LlmRequest) -> LlmResult:
        import anthropic  # imported lazily: only jobs that parse need the SDK in memory

        client = anthropic.AsyncAnthropic(
            api_key=self._api_key, timeout=self._timeout, max_retries=2, http_client=self._http_client
        )
        try:
            response = await client.messages.parse(
                model=self.model,
                max_tokens=4_000,
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": request.prompt()}],
                output_config={"effort": "low"},
                output_format=LlmAnswer,
            )
        except anthropic.APIConnectionError as exc:  # includes timeouts
            raise LlmUnavailable("connection") from exc
        except anthropic.RateLimitError as exc:
            raise LlmUnavailable("rate_limited") from exc
        except anthropic.APIStatusError as exc:
            raise LlmUnavailable(f"status_{exc.status_code}") from exc
        finally:
            if self._http_client is None:
                await client.close()
        usage = LlmUsage(self.provider, self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == "refusal" or response.parsed_output is None:
            log.warning("parser_llm_declined", stop_reason=response.stop_reason, request_id=response._request_id)
            raise LlmUnavailable("declined")
        return LlmResult(answer=response.parsed_output, usage=usage)

    async def read_code(self, image: bytes) -> CodeRead:
        return await _read_code(self, image)

    async def read_list(self, pages: Sequence[bytes]) -> ReadResult:
        """Vision: only the pages and a fixed instruction leave the server (no customer data)."""
        import base64

        import anthropic

        client = anthropic.AsyncAnthropic(
            api_key=self._api_key, timeout=self._timeout * 2, max_retries=2, http_client=self._http_client
        )
        content: list[Any] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(p).decode()},
            }
            for p in pages
        ]
        content.append({"type": "text", "text": "Read this shopping list."})
        try:
            response = await client.messages.parse(
                model=self.model,
                max_tokens=2_000,
                system=[{"type": "text", "text": VISION_PROMPT, "cache_control": {"type": "ephemeral"}}],
                messages=cast(Any, [{"role": "user", "content": content}]),
                output_config={"effort": "low"},
                output_format=ReadAnswer,
            )
        except anthropic.APIConnectionError as exc:
            raise LlmUnavailable("connection") from exc
        except anthropic.RateLimitError as exc:
            raise LlmUnavailable("rate_limited") from exc
        except anthropic.APIStatusError as exc:
            raise LlmUnavailable(f"status_{exc.status_code}") from exc
        finally:
            if self._http_client is None:
                await client.close()
        usage = LlmUsage(self.provider, self.model, response.usage.input_tokens, response.usage.output_tokens)
        if response.stop_reason == "refusal" or response.parsed_output is None:
            log.warning("parser_vision_declined", stop_reason=response.stop_reason, request_id=response._request_id)
            return ReadResult((), 0.0, usage)
        answer = response.parsed_output
        lines = tuple(line.strip() for line in answer.lines if line.strip())
        return ReadResult(lines, float(answer.confidence), usage)


async def _read_code(parser: AnthropicParser, image: bytes) -> CodeRead:
    """Vision: only the photo and a fixed instruction leave the server."""
    import base64

    import anthropic

    client = anthropic.AsyncAnthropic(
        api_key=parser._api_key, timeout=parser._timeout, max_retries=2, http_client=parser._http_client
    )
    content: list[Any] = [
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(image).decode()},
        },
        {"type": "text", "text": "Read the handwritten code."},
    ]
    try:
        response = await client.messages.parse(
            model=parser.model, max_tokens=200,
            system=[{"type": "text", "text": CODE_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=cast(Any, [{"role": "user", "content": content}]),
            output_config={"effort": "low"}, output_format=CodeAnswer,
        )  # fmt: skip
    except anthropic.APIConnectionError as exc:
        raise LlmUnavailable("connection") from exc
    except anthropic.RateLimitError as exc:
        raise LlmUnavailable("rate_limited") from exc
    except anthropic.APIStatusError as exc:
        raise LlmUnavailable(f"status_{exc.status_code}") from exc
    finally:
        if parser._http_client is None:
            await client.close()
    usage = LlmUsage(parser.provider, parser.model, response.usage.input_tokens, response.usage.output_tokens)
    answer = response.parsed_output
    if response.stop_reason == "refusal" or answer is None:
        return CodeRead(None, 0.0, usage)
    code = (answer.code or "").strip()
    return CodeRead(code if re.fullmatch(r"\d{3}", code) else None, float(answer.confidence), usage)


@dataclass
class FakeParser:
    """Answers from a fixture: masked line text -> (slug, quantity, unit, spend_naira).
    Records every request so tests can check what would have left the server."""

    answers: dict[str, tuple[str | None, float | None, str | None, int | None]] = field(default_factory=dict)
    fail: bool = False
    requests: list[LlmRequest] = field(default_factory=list)
    provider: str = "fake"
    model: str = "fake-parser"
    # Vision: what the fake "reads" from any picture, and how sure it is.
    read_lines: tuple[str, ...] = ()
    read_confidence: float = 0.9
    pages_read: list[int] = field(default_factory=list)
    # Proof codes: what the fake reads from any photo, and how sure it is.
    code: str | None = None
    code_confidence: float = 0.95

    async def read_code(self, image: bytes) -> CodeRead:
        if self.fail:
            raise LlmUnavailable("fake failure")
        return CodeRead(self.code, self.code_confidence if self.code else 0.0)

    async def read_list(self, pages: Sequence[bytes]) -> ReadResult:
        self.pages_read.append(len(pages))
        if self.fail:
            raise LlmUnavailable("fake failure")
        return ReadResult(
            self.read_lines, self.read_confidence, LlmUsage(self.provider, self.model, 2_500 * len(pages), 120)
        )

    async def map_lines(self, request: LlmRequest) -> LlmResult:
        self.requests.append(request)
        if self.fail:
            raise LlmUnavailable("fake failure")
        lines = []
        for i, line in enumerate(request.lines):
            slug, quantity, unit, spend = self.answers.get(line.strip().lower(), (None, None, None, None))
            lines.append(LlmLine(index=i, slug=slug, quantity=quantity, unit=unit, spend_naira=spend))
        tokens_in = len(request.prompt()) // 4
        return LlmResult(LlmAnswer(lines=lines), LlmUsage(self.provider, self.model, tokens_in, 20 * len(lines)))
