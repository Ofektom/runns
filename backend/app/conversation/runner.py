"""Runs the conversation engine against the world: looks up facts, carries out commands
(orders, parsing, timers, consent, handover) and queues replies through a
`ChannelAdapter`. Channel-neutral: it never imports a concrete channel.

Slow work runs in its own jobs (parse and quote, transcription, timers); each job
re-locks the conversation and drops its result if the run has moved on.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import audit
from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import GeoPoint, MarketInfo, load_markets, zone_for
from app.catalog.price_import import normalize
from app.catalog.price_index import get_index
from app.channels.base import ChannelAdapter
from app.conversation import engine as e
from app.conversation import templates as t
from app.conversation.messages import InboundEvent
from app.conversation.models import Conversation
from app.core.config import Settings
from app.core.ids import uuid7
from app.customers.models import Customer
from app.customers.service import add_lead, record_consent
from app.jobs.defer import defer_in_tx
from app.orders import slots
from app.orders.float_gate import same_day_ok
from app.orders.models import Order, OrderStatus
from app.orders.service import OrderError, OrderService, QuoteResult
from app.orders.state_machine import Actor
from app.parsing.llm import ParserProvider
from app.parsing.rules import RulesParser
from app.parsing.service import ParseOutcome, parse_list, parser_from_settings, record_attempts, record_parse_usage
from app.parsing.speech import SpeechProvider, local_keyterms, speech_from_settings, transcribe_voice
from app.runtypes import registry
from app.runtypes.base import RunType

log = structlog.get_logger(__name__)

TASK_PARSE = "conversation.parse_and_quote"
TASK_TRANSCRIBE = "conversation.transcribe"
TASK_TIMER = "conversation.timer"

ACTIVE_ORDER = (OrderStatus.draft, OrderStatus.quoted, OrderStatus.awaiting_payment)
_UNSET: Any = object()


def _hour(hhmm: str) -> str:
    hours, minutes = (int(p) for p in hhmm.split(":"))
    suffix = "am" if hours < 12 else "pm"
    hour = hours % 12 or 12
    return f"{hour} {suffix}" if minutes == 0 else f"{hour}:{minutes:02d} {suffix}"


class Runner:
    def __init__(
        self,
        session: AsyncSession,
        adapter: ChannelAdapter,
        settings: Settings,
        *,
        parser: ParserProvider | None = _UNSET,
        speech: SpeechProvider | None = _UNSET,
        orders: OrderService | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session = session
        self.adapter = adapter
        self.settings = settings
        self.parser = parser_from_settings(settings) if parser is _UNSET else parser
        self.speech = speech_from_settings(settings) if speech is _UNSET else speech
        self.now = clock or (lambda: datetime.now(UTC))
        self.orders = orders or OrderService(session, clock=self.now)
        self._views: SettingsView | None = None
        self._markets: tuple[MarketInfo, ...] | None = None

    # ---- lookups ----

    async def views(self) -> SettingsView:
        if self._views is None:
            self._views = await load_settings(self.session)
        return self._views

    async def markets(self) -> tuple[MarketInfo, ...]:
        if self._markets is None:
            self._markets = await load_markets(self.session)
        return self._markets

    def run_type(self) -> RunType:
        return registry.get("market")  # the only run type offered in chat for now

    async def lock(self, conversation_id: uuid.UUID) -> Conversation | None:
        stmt = select(Conversation).where(Conversation.id == conversation_id).with_for_update()
        return (await self.session.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()

    async def conversation_for(self, customer: Customer, channel: str) -> Conversation:
        await self.session.execute(
            pg_insert(Conversation)
            .values(id=uuid7(), customer_id=customer.id, channel=channel, state="idle", context={})
            .on_conflict_do_nothing(index_elements=["customer_id", "channel"])
        )
        stmt = (
            select(Conversation)
            .where(Conversation.customer_id == customer.id, Conversation.channel == channel)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(stmt)).scalar_one()

    async def config(self) -> e.Config:
        views = await self.views()
        now = self.now()
        first = slots.available_slots(now, views, float_ok=await same_day_ok(self.session))[0]
        if first.kind == "now":
            slot_line = "Delivered today, as soon as your agent has shopped."
        else:
            day = slots.delivery_date(now, views)
            tomorrow = now.astimezone(slots.LAGOS).date() + timedelta(days=1)
            when = "tomorrow" if day == tomorrow else f"on {day:%A}"
            cutoff = _hour(views.get_str("orders.next_day_cutoff"))
            slot_line = f"Delivered {when} by {_hour(first.deliver_by or '13:00')} when you order by {cutoff}."
        return e.Config(
            welcome=t.WelcomeInfo(
                slot_line=slot_line,
                privacy_url=f"{self.settings.web_base_url}/privacy",
                voice_enabled=self.speech is not None,
            ),
            settings=views,
            markets=await self.markets(),
            budget=views.get_int("pricing.customer_messages_per_order"),
            pin_wait_seconds=views.get_int("conversation.pin_wait_seconds"),
            ack_after_seconds=views.get_int("conversation.ack_after_seconds"),
        )

    async def facts(self, conv: Conversation, event: e.Event) -> e.Facts:
        has_items = False
        in_zone = None
        if isinstance(event, InboundEvent):
            if event.kind in ("text", "transcript") and event.text:
                views = await self.views()
                rules = RulesParser(
                    await get_index(self.session, views),
                    float(views.get_int("parser.match_threshold")),
                    views.get_str("catalog.default_city"),
                )
                has_items = any(r.resolved or r.cap_kobo or r.reason for r in rules.parse(event.text))
            if event.kind == "location" and event.lat is not None and event.lng is not None:
                in_zone = await zone_for(self.session, GeoPoint(event.lat, event.lng)) is not None
        handover_open = conv.handover_requested_at is not None and (
            conv.handover_resolved_at is None or conv.handover_resolved_at < conv.handover_requested_at
        )
        minutes = (await self.views()).get_int("conversation.redirect_every_minutes")
        redirect_allowed = conv.last_redirect_at is None or self.now() - conv.last_redirect_at >= timedelta(
            minutes=minutes
        )
        return e.Facts(
            has_items=has_items, in_zone=in_zone, handover_open=handover_open, redirect_allowed=redirect_allowed
        )

    async def _order_still_open(self, conv: Conversation) -> None:
        """An order that expired or was cancelled elsewhere ends the run quietly."""
        if conv.order_id is None or conv.state not in ("parsing", "quoted", "awaiting_payment"):
            return
        order = await self.session.get(Order, conv.order_id)
        if order is None or order.status not in ACTIVE_ORDER:
            conv.state = "idle"
            conv.context = {"consented": bool((conv.context or {}).get("consented"))}
            conv.order_id = None

    # ---- the loop ----

    async def handle(self, conv: Conversation, event: e.Event, *, trigger: str) -> None:
        await self._order_still_open(conv)
        facts = await self.facts(conv, event)
        step = await e.step(conv.state, dict(conv.context or {}), event, facts, await self.config(), self.run_type())  # type: ignore[arg-type]
        conv.state, conv.context = step.state, step.ctx
        followups: list[e.Event] = []
        for command in step.commands:
            followups += await self.execute(conv, command)
        for out in step.replies:
            scope = out.run_id or trigger
            await self.adapter.queue(
                self.session,
                conv,
                out.reply,
                key=f"{conv.id}:{scope}:{out.seq}:{out.reply.purpose}",
                billed_to=out.billed_to,
                counts_toward_budget=out.billed_to == t.ORDER,
                order_id=conv.order_id,
            )
        for followup in followups:
            await self.handle(conv, followup, trigger=f"{trigger}:followup")

    async def execute(self, conv: Conversation, command: e.Command) -> list[e.Event]:
        customer = await self.session.get_one(Customer, conv.customer_id)
        match command:
            case e.RecordConsent():
                if customer.consent_version is None:
                    record_consent(customer, (await self.views()).get_str("privacy.policy_version"), self.now())
            case e.AddLead(lat=lat, lng=lng, landmark=landmark):
                await add_lead(
                    self.session,
                    lat=lat,
                    lng=lng,
                    landmark=landmark,
                    source=conv.channel,
                    phone_e164=customer.phone_e164,
                )
            case e.StartTimer(kind=kind, seconds=seconds, run_id=run_id):
                await defer_in_tx(
                    self.session,
                    TASK_TIMER,
                    scheduled_at=self.now() + timedelta(seconds=seconds),
                    conversation_id=str(conv.id),
                    run_id=run_id,
                    kind=kind,
                )
            case e.ParseAndQuote(run_id=run_id, changes=changes):
                await defer_in_tx(
                    self.session, TASK_PARSE, conversation_id=str(conv.id), run_id=run_id, changes=changes
                )
            case e.Transcribe(run_id=run_id, media_public_id=ref):
                if self.speech is None:
                    return [e.Internal("voice_rejected", run_id, {"reason": "unavailable"})]
                await defer_in_tx(self.session, TASK_TRANSCRIBE, conversation_id=str(conv.id), run_id=run_id, ref=ref)
            case e.Confirm(run_id=run_id, vehicle=vehicle):
                return await self._confirm(conv, customer, run_id, vehicle)
            case e.CancelOrder():
                if conv.order_id is not None:
                    try:
                        await self.orders.cancel(conv.order_id, Actor("customer", str(customer.id)), reason="chat")
                    except OrderError as exc:
                        log.info("chat_cancel_refused", code=exc.code)
                    conv.order_id = None
            case e.Handover():
                conv.handover_requested_at = self.now()
                audit.record(
                    self.session,
                    "conversation.handover_requested",
                    actor_label=f"customer:{customer.id}",
                    entity_type="conversation",
                    entity_id=conv.id,
                )
            case e.RecordRedirect():
                conv.last_redirect_at = self.now()
            case e.BudgetExceeded(purpose=purpose):
                log.warning("message_budget_exceeded", purpose=purpose, conversation=str(conv.id))
        return []

    # ---- confirm ----

    async def _confirm(self, conv: Conversation, customer: Customer, run_id: str, vehicle: str) -> list[e.Event]:
        if conv.order_id is None:
            return []
        actor = Actor("customer", str(customer.id))
        try:
            result = await self.orders.confirm(conv.order_id, actor, customer_id=customer.id, vehicle=vehicle)
        except OrderError as exc:
            if exc.code == "unknown_option":
                order = await self.session.get_one(Order, conv.order_id)
                return [e.Internal("refreshed", run_id, await self.quote_view(order, None))]
            if exc.code in ("not_quoted", "not_found"):
                conv.order_id = None
                return [e.Internal("order_closed", run_id, {"notify": True})]
            log.info("chat_confirm_refused", code=exc.code)
            return []
        if result.outcome == "refreshed" and result.refreshed is not None:
            return [e.Internal("refreshed", run_id, await self.quote_view(result.order, result.refreshed))]
        if result.outcome == "unavailable":
            return [e.Internal("unavailable", run_id)]
        payment = await self.orders.start_payment(result.order.id)
        view = await self.orders.public_view(result.order.id)
        label = next((o["label"] for o in view["quote"]["options"] if o["vehicle"] == vehicle), vehicle)
        return [
            e.Internal(
                "confirmed",
                run_id,
                {
                    "code": result.order.code,
                    "vehicle_label": label,
                    "total_kobo": result.order.total_kobo,
                    "order_link": f"{self.settings.web_base_url}/o/{result.order_token}",
                    "payment_message": payment.message,
                },
            )
        ]

    async def quote_view(self, order: Order, quote: QuoteResult | None) -> dict[str, Any]:
        view = await self.orders.public_view(order.id)
        views = await self.views()
        key = (order.slot_key or "").removeprefix("today-")
        deliver_by = next((s["deliver_by"] for s in views.get("orders.slots") if s["key"] == key), "13:00")
        day = f"{order.slot_date:%A %-d %B}" if order.slot_date else "tomorrow"
        if (order.slot_key or "").startswith("today-") or order.slot_key == slots.NOW:
            day = "today"
        q = view["quote"] or {}
        return {
            "order_id": str(order.id),
            "distance_m": q.get("distance_m") or 0,
            "items": view["items"],
            "basket_kobo": view["basket_kobo"],
            "min_basket_kobo": views.get_int("orders.min_basket_kobo"),
            "blockers": q.get("blockers", []),
            "notes": q.get("notes", []),
            "options": q.get("options", []),
            "slot_line": "Delivery today, as soon as possible."
            if order.slot_key == slots.NOW
            else f"Delivery {day}, by {_hour(deliver_by)}.",
            "quote_link": f"{self.settings.web_base_url}/q/{quote.quote_token}" if quote else None,
        }

    # ---- jobs ----

    async def parse_and_quote(self, conversation_id: uuid.UUID, run_id: str, changes: str | None) -> None:
        conv = await self.session.get(Conversation, conversation_id)
        if conv is None or (conv.context or {}).get("run_id") != run_id or conv.state != "parsing":
            return
        draft = dict((conv.context or {}).get("draft", {}))
        text = changes if changes else str(draft.get("list_text") or "")
        customer = await self.session.get_one(Customer, conv.customer_id)
        views = await self.views()
        outcome = await parse_list(
            text,
            index=await get_index(self.session, views),
            settings=views,
            llm=self.parser,
            redact=[n for n in (customer.name, customer.wa_name) if n],
        )
        order_id = await self._quote_parsed(conversation_id, run_id, changes, outcome, draft, customer, views)
        # Every model attempt and the rules share, whether or not a quote came out of it.
        record_parse_usage(self.session, outcome, views, order_id=order_id, conversation_id=conversation_id)

    async def _quote_parsed(
        self,
        conversation_id: uuid.UUID,
        run_id: str,
        changes: str | None,
        outcome: ParseOutcome,
        draft: dict[str, Any],
        customer: Customer,
        views: SettingsView,
    ) -> uuid.UUID | None:
        """Quote the parsed list; returns the order it priced, if any."""
        conv = await self.lock(conversation_id)
        if conv is None or (conv.context or {}).get("run_id") != run_id or conv.state != "parsing":
            return None  # the customer moved on while we parsed
        # Lines that aren't priced stay on the list ("not priced", the customer sets a
        # spend); only a list with nothing usable at all is refused.
        if not any(r.resolved or r.cap_kobo or r.reason for r in outcome.rows):
            await self.handle(conv, e.Internal("parse_failed", run_id), trigger=f"parse:{run_id}")
            return None
        actor = Actor("customer", str(customer.id))
        try:
            if changes and conv.order_id is not None:
                order = await self.session.get_one(Order, conv.order_id)
                details = dict(order.details)
                details["items"] = merge_items(details.get("items", []), [r.to_item_request() for r in outcome.rows])
                result = await self.orders.update(conv.order_id, actor, details=details)
            else:
                details = {
                    "delivery": draft.get("delivery"),
                    "items": [r.to_item_request() for r in outcome.rows],
                }
                result = await self.orders.create("market", details, "whatsapp", actor, customer_id=customer.id)
        except OrderError as exc:
            log.info("chat_quote_refused", code=exc.code)
            await self.handle(conv, e.Internal("parse_failed", run_id), trigger=f"parse:{run_id}")
            return None
        conv.order_id = result.order.id
        view = await self.quote_view(result.order, result)
        await self.handle(conv, e.Internal("quoted", run_id, view), trigger=f"parse:{run_id}:{result.quote.version}")
        return result.order.id

    async def transcribe(self, conversation_id: uuid.UUID, run_id: str, ref: str) -> None:
        if self.speech is None:
            return
        conv = await self.session.get(Conversation, conversation_id)
        if conv is None or (conv.context or {}).get("run_id") != run_id:
            return
        audio, content_type = await self.adapter.fetch_audio(ref, self.settings.media_max_bytes)
        await self._store_voice(audio, content_type)
        views = await self.views()
        index = await get_index(self.session, views)
        keyterms = local_keyterms([name for item in index.items for name in item.aliases])
        result = await transcribe_voice(audio, self.speech, views, keyterms)
        record_attempts(self.session, result.attempts, views, task="voice", conversation_id=conv.id)
        conv = await self.lock(conversation_id)
        if conv is None or (conv.context or {}).get("run_id") != run_id:
            return
        if result.accepted and result.transcript is not None:
            event: e.Event = InboundEvent("transcript", text=result.transcript.text)
        else:
            event = e.Internal("voice_rejected", run_id, {"reason": result.rejected or "unreadable"})
        await self.handle(conv, event, trigger=f"voice:{ref}")

    async def _store_voice(self, audio: bytes, content_type: str | None) -> None:
        """Keep the note as private media (rule 10). Without a store (development) it isn't kept."""
        from app.media.models import MediaRecord
        from app.media.store import MediaKind, MediaStoreError, get_media_store
        from app.media.validation import MediaRejected

        try:
            store = get_media_store()
            stored = await asyncio.to_thread(store.upload, audio, MediaKind.voice_note, declared_type=content_type)
        except (MediaStoreError, MediaRejected) as exc:
            log.warning("voice_not_stored", reason=str(exc)[:120])
            return
        self.session.add(MediaRecord.from_stored(stored))

    async def timer(self, conversation_id: uuid.UUID, run_id: str, kind: e.InternalKind) -> None:
        conv = await self.lock(conversation_id)
        if conv is None:
            return
        await self.handle(conv, e.Internal(kind, run_id), trigger=f"timer:{run_id}:{kind}")


def merge_items(existing: list[dict[str, Any]], changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply a customer's changes to their list: a line about an item already on it
    replaces that line ("stockfish 2000" sets the spend for "stockfish"); others are added."""
    merged = [dict(i) for i in existing]

    def key(item: dict[str, Any]) -> tuple[str, str]:
        if item.get("item_id"):
            return ("id", str(item["item_id"]))
        words = normalize(str(item.get("text", ""))).split()
        return ("text", " ".join(w for w in words if not w.isdigit()))

    for change in changes:
        target = key(change)
        for i, item in enumerate(merged):
            if key(item) == target:
                merged[i] = change
                break
        else:
            merged.append(change)
    return merged
