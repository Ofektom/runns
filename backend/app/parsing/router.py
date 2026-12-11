"""List parsing for the web list screen.

POST /v1/parse/text answers at once with the rules result. If some lines need the LLM
(and it is switched on), it also returns a job token: the page polls
GET /v1/parse/jobs/{token} until the full result is ready. POST /v1/parse/voice takes an
Ogg/Opus note (validated by content, at most 2 minutes), transcribes it in the request
(English only) and parses the transcript the same way.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import SessionDep
from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import basis_market
from app.catalog.price_index import PriceIndex, get_index
from app.catalog.router import UnitPriceOut, city_for, units_out
from app.core.config import Settings, get_settings
from app.core.errors import ProblemError
from app.core.ids import uuid7
from app.jobs.defer import defer_in_tx
from app.orders.tokens import hash_token, new_token
from app.parsing.models import ParseJob
from app.parsing.rules import ParsedRow, RulesParser
from app.parsing.service import (
    parse_list,
    parser_from_settings,
    record_attempts,
    record_list_parse,
    record_parse_usage,
)
from app.parsing.speech import local_keyterms, speech_from_settings, transcribe_voice
from app.pricing.items import type_b_estimate
from app.public.limits import per_ip_hour

log = structlog.get_logger(__name__)

PARSE_TEXT_TASK = "parse.text"
MAX_TEXT = 6_000

router = APIRouter(prefix="/v1/parse", tags=["parsing"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


class ParsedRowOut(BaseModel):
    line: str
    name: str
    matched: bool
    item_id: uuid.UUID | None
    slug: str | None
    quantity_milli: int | None
    unit: str | None
    cap_kobo: int | None
    unit_price_kobo: int | None  # index price of one `unit` at the market, when known
    units: list[UnitPriceOut]  # every unit the matched item is sold in here, each priced (never converted)
    est_kobo: int | None  # Type B estimate including the buffer
    is_sample: bool
    reason: str | None  # why a known item still needs a spend ("unit_mismatch")


class ParseOut(BaseModel):
    status: Literal["done", "pending", "failed"]
    token: str | None = None
    rows: list[ParsedRowOut]
    transcript: str | None = None
    source: Literal["text", "voice", "photo", "pdf"] = "text"
    pages: int | None = None


class ParseTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    # The delivery spot, when known: prices come from markets near it (never named).
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


def rows_out(rows: list[ParsedRow], index: PriceIndex, market: str | None, views: SettingsView) -> list[ParsedRowOut]:
    city = city_for(index, market, views)
    min_obs = views.get_int("quote.min_market_observations")
    out = []
    for row in rows:
        item = index.by_id.get(row.item_id) if row.item_id else None
        unit = item.unit(city, row.unit) if item else None
        price = unit.price(market, min_obs) if unit else None
        est = None
        if price and row.cap_kobo is None:
            est, _ = type_b_estimate(price.price_kobo, row.quantity_milli or 1_000, views)
        out.append(
            ParsedRowOut(
                line=row.line,
                name=row.name,
                matched=row.resolved,
                item_id=row.item_id,
                slug=item.slug if item else None,
                quantity_milli=row.quantity_milli,
                unit=unit.name if unit else row.unit,
                cap_kobo=row.cap_kobo,
                unit_price_kobo=price.price_kobo if price else None,
                units=units_out(item, city, market, min_obs) if item else [],
                est_kobo=est,
                is_sample=bool(price and price.is_sample),
                reason=row.reason,
            )
        )
    return out


async def _parse(
    session: AsyncSession,
    text: str,
    market: str | None,
    settings: Settings,
    transcript: str | None = None,
    source: str = "text",
) -> ParseOut:
    views = await load_settings(session)
    index = await get_index(session, views)
    rows = RulesParser(index, float(views.get_int("parser.match_threshold")), city_for(index, market, views)).parse(
        text
    )
    pending = any(not r.resolved and r.reason is None for r in rows)
    if not pending or settings.parser_provider == "off":
        record_list_parse(session, rows, source=source, parse_key=f"web-{source}")
        return ParseOut(status="done", rows=rows_out(rows, index, market, views), transcript=transcript)
    token, digest = new_token()
    kind = "voice" if source == "voice" else "text"  # photo jobs become image/pdf below
    job = ParseJob(id=uuid7(), token_hash=digest, kind=kind, status="pending", market_slug=market, input_text=text)
    session.add(job)
    await session.flush()
    await defer_in_tx(session, PARSE_TEXT_TASK, job_id=str(job.id))
    return ParseOut(status="pending", token=token, rows=rows_out(rows, index, market, views), transcript=transcript)


@router.post("/text", response_model=ParseOut)
async def parse_text(body: ParseTextIn, request: Request, session: SessionDep, settings: SettingsDep) -> ParseOut:
    await per_ip_hour(session, request, "parse", "public.max_quotes_per_ip_hour")
    result = await _parse(session, body.text, await basis_market(session, body.lat, body.lng), settings)
    await session.commit()
    return result


@router.post("/voice", response_model=ParseOut)
async def parse_voice(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> ParseOut:
    from app.media.store import MediaKind
    from app.media.validation import MediaRejected, validate_media

    speech = speech_from_settings(settings)
    if speech is None:
        raise ProblemError(503, "Voice notes are off", "Please type your list.", reason="unavailable")
    await per_ip_hour(session, request, "parse", "public.max_quotes_per_ip_hour")
    audio = await request.body()
    try:
        await asyncio.to_thread(
            validate_media, audio, MediaKind.voice_note, settings.media_max_bytes, request.headers.get("content-type")
        )
    except MediaRejected as exc:
        raise ProblemError(422, "Voice note not accepted", str(exc), reason="unreadable") from None
    views = await load_settings(session)
    index = await get_index(session, views)
    keyterms = local_keyterms([name for item in index.items for name in item.aliases])
    result = await transcribe_voice(audio, speech, views, keyterms)
    record_attempts(session, result.attempts, views, task="voice", parse_key="web-voice")
    if not result.accepted or result.transcript is None:
        await session.commit()
        raise ProblemError(422, "Please type your list", "We couldn't use that voice note.", reason=result.rejected)
    market = await basis_market(session, lat, lng)
    parsed = await _parse(
        session, result.transcript.text, market, settings, transcript=result.transcript.text, source="voice"
    )
    await session.commit()
    return parsed


@router.post("/image", response_model=ParseOut)
async def parse_image(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> ParseOut:
    """A photo, scan or PDF of a list: made small and safe, kept as private media, read by
    vision, then matched rules-first like typed text."""
    from app.chat.masking import looks_like_contact
    from app.media.service import store_upload
    from app.media.store import MediaKind, MediaStoreError
    from app.parsing.images import ImageRejected, normalise
    from app.parsing.llm import LlmUnavailable

    parser = parser_from_settings(settings)
    if parser is None:
        raise ProblemError(503, "Photo reading is off", "Please type your list.", reason="unavailable")
    await per_ip_hour(session, request, "parse", "public.max_quotes_per_ip_hour")
    views = await load_settings(session)
    data = await request.body()
    try:
        kind, pages = await normalise(
            data,
            max_bytes=views.get_int("parse.max_upload_bytes"),
            max_edge=views.get_int("parse.image_max_edge_px"),
            max_pages=views.get_int("parse.pdf_max_pages"),
        )
    except ImageRejected as exc:
        await session.commit()
        status = 413 if exc.code == "too_large" else 415 if exc.code == "unsupported" else 422
        raise ProblemError(status, "We couldn't use that file", str(exc), reason=exc.code) from None
    media_ids = []
    try:
        for page in pages:
            record = await store_upload(session, page.jpeg, MediaKind.list_photo, content_type="image/jpeg")
            media_ids.append(record.id)
    except MediaStoreError:
        log.warning("list_photo_not_stored")  # development without Cloudinary: read it anyway
    _, digest = new_token()  # a random key to group this read's usage
    try:
        read = await parser.read_list([p.jpeg for p in pages])
    except LlmUnavailable as exc:
        record_attempts(session, exc.attempts, views, task="list_photo", parse_key=digest[:32])
        await session.commit()
        raise ProblemError(503, "We couldn't read it just now", "Please try again or type your list.",
                           reason="unavailable") from None  # fmt: skip
    record_attempts(session, read.attempts, views, task="list_photo", parse_key=digest[:32])
    lines = [line for line in read.lines if not looks_like_contact(line)]
    min_confidence = views.get_int("parse.image_min_confidence_bp") / 10_000
    if read.confidence < min_confidence or not lines:
        await session.commit()
        raise ProblemError(
            422, "We couldn't read this clearly", "Take the photo again in good light, or type your list.",
            reason="unclear",
        )  # fmt: skip
    market = await basis_market(session, lat, lng)
    parsed = await _parse(session, "\n".join(lines), market, settings, source="photo")
    if parsed.token is not None:
        job = (
            await session.execute(select(ParseJob).where(ParseJob.token_hash == hash_token(parsed.token)))
        ).scalar_one()
        job.kind = "pdf" if kind == "pdf" else "image"
        job.media_ids = media_ids
    await session.commit()
    return parsed.model_copy(update={"source": "pdf" if kind == "pdf" else "photo", "pages": len(pages)})


@router.get("/jobs/{token}", response_model=ParseOut)
async def parse_job(token: str, session: SessionDep) -> ParseOut:
    job = (await session.execute(select(ParseJob).where(ParseJob.token_hash == hash_token(token)))).scalar_one_or_none()
    if job is None:
        raise ProblemError(404, "Not found", "This list is no longer available.")
    if job.status != "done" or not job.result:
        return ParseOut(status="failed" if job.status == "failed" else "pending", token=token, rows=[])
    return ParseOut(status="done", token=token, rows=[ParsedRowOut(**row) for row in job.result["rows"]])


async def run_text_job(session: AsyncSession, job_id: uuid.UUID, settings: Settings) -> None:
    """The LLM pass for a web list. Idempotent: a finished job is left alone."""
    job = await session.get(ParseJob, job_id, with_for_update=True)
    if job is None or job.status != "pending":
        return
    views = await load_settings(session)
    index = await get_index(session, views)
    outcome = await parse_list(
        job.input_text or "",
        index=index,
        settings=views,
        llm=parser_from_settings(settings),
        city=city_for(index, job.market_slug, views),
    )
    source = {"voice": "voice", "image": "photo", "pdf": "photo"}.get(job.kind, "text")
    record_parse_usage(session, outcome, views, source=source, parse_key=str(job.id))
    rows = rows_out(outcome.rows, index, job.market_slug, views)
    job.result = {"rows": [r.model_dump(mode="json") for r in rows], "llm_failed": outcome.llm_failed}
    job.status = "done"
    await session.commit()
