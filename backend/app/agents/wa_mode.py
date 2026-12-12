"""WhatsApp agent mode (4B Part D, `features.agent_whatsapp_mode`).

A thin adapter: each message from a WhatsApp-mode agent becomes a call on the same services
the agent app uses (`dispatch.offers`, `agents.work`, `dispatch.riders`), and the result is
one short reply through `channels.agents.AgentChannel` (rule 7). No business rule lives here.

Every Runns reply is billed to the agent (`wa_messages.billed_to = agent`, taken from their
payout), so replies are consolidated: a normal order stays within `whatsapp.agent_replies_target`
(8). Item photos within `whatsapp.ack_batch_seconds` share one acknowledgement.

Proof: on accept the agent gets a 3-digit `orders.proof_code` to write on a card. The check-in
is a location pin plus a selfie with the card, within `whatsapp.m1_window_minutes`; item photos
carry the card too, with "item price" as the caption. The code is read by the vision parser;
a photo it can't read clearly is saved and waits for ops ("Photos to check" in Live orders).
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import captions, work
from app.agents.models import Agent, AgentWaState
from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint
from app.channels.agents import AgentInbound, Template, agent_channel
from app.conversation.messages import Choice, Reply
from app.core.config import get_settings
from app.dispatch import offers, presence
from app.dispatch.offers import NO_MARKET
from app.dispatch.presence import current_order
from app.media.service import store_upload
from app.media.store import MediaKind
from app.media.validation import MediaRejected
from app.notify import texts
from app.notify.models import Notification
from app.orders.models import Order, OrderItem, OrderStatus
from app.orders.purchases import item_states
from app.parsing.llm import LlmUnavailable, ParserProvider
from app.parsing.service import parser_from_settings, record_attempts

PROOF_OK = "proof-code:ok"
PROOF_REVIEW = "proof-code:review"  # sent to Photos to check (admin AI usage counts these)

log = structlog.get_logger(__name__)

WINDOW = timedelta(hours=24)
PIN_ACCURACY_M = 30  # a shared WhatsApp pin carries no accuracy; treated as a fair phone fix
ACK = "agents.wa_ack"

HELP = (
    "Runns agent commands:\n"
    "• ONLINE (then your location pin) or OFFLINE\n"
    "• ACCEPT or SKIP an offer\n"
    "• a photo with the item and price, like: pepper 1500\n"
    "• SKIP pepper (not available)\n"
    "• DONE when every item is bought\n"
    "• RIDER to hand the bags to a rider\n"
    "• your location pin at the gate, then the customer's 4-digit PIN"
)


def _naira(kobo: int) -> str:
    return f"₦{kobo / 100:,.0f}"


async def _state(session: AsyncSession, agent: Agent) -> AgentWaState:
    state = await session.get(AgentWaState, agent.id, with_for_update=True)
    if state is None:
        state = AgentWaState(agent_id=agent.id, ack_items=[])
        session.add(state)
        await session.flush()
    return state


def _open(state: AgentWaState, now: datetime) -> bool:
    return state.window_expires_at is not None and state.window_expires_at > now


async def _say(
    session: AsyncSession,
    agent: Agent,
    state: AgentWaState,
    body: str,
    *,
    key: str,
    order_id: uuid.UUID | None,
    now: datetime,
    kind: str = "text",
    choices: tuple[Choice, ...] = (),
    template: Template | None = None,
    purpose: str = "agent",
) -> bool:
    reply = Reply(body[:1000] if kind != "text" else body, kind=kind, choices=choices, purpose=purpose)  # type: ignore[arg-type]
    return await agent_channel().send_to_agent(
        session, agent, reply, key=key, order_id=order_id, window_open=_open(state, now), template=template
    )


class _Turn:
    """One inbound message: at most a couple of replies, each with its own outbox key."""

    def __init__(self, session: AsyncSession, agent: Agent, state: AgentWaState, msg: AgentInbound, now: datetime):
        self.session, self.agent, self.state, self.msg, self.now = session, agent, state, msg, now
        self.n = 0

    async def say(self, body: str, order_id: uuid.UUID | None = None, **kw: Any) -> None:
        self.n += 1
        await _say(self.session, self.agent, self.state, body, key=f"agent-wa:{self.msg.ref}:{self.n}",
                   order_id=order_id, now=self.now, **kw)  # fmt: skip


# ---- inbound ----


async def handle(
    session: AsyncSession, agent: Agent, msg: AgentInbound, *, now: datetime | None = None,
    parser: ParserProvider | None = None,
) -> None:  # fmt: skip
    """Act on one message from a WhatsApp-mode agent. The caller commits."""
    now = now or datetime.now(UTC)
    state = await _state(session, agent)
    state.window_expires_at = now + WINDOW
    turn = _Turn(session, agent, state, msg, now)
    text = (msg.text or "").strip()
    word = text.lower()
    try:
        if msg.kind == "choice" and msg.choice_id in ("accept", "skip"):
            word = msg.choice_id
        if word in ("help", "menu", "?"):
            await turn.say(HELP)
            return
        if word in ("accept", "yes", "skip", "no") and await offers.current(session, agent, now) is not None:
            await (_accept(turn) if word in ("accept", "yes") else _decline(turn))
            return
        order = await current_order(session, agent.id)
        if word in ("online", "start") and order is None:
            await turn.say("Send your location to go online.", kind="location_request")
            return
        if word in ("offline", "stop") and order is None:
            await presence.set_online(session, agent, False, now=now)
            await turn.say("You're offline. Send ONLINE when you're ready for orders.")
            return
        if msg.kind == "location" and msg.lat is not None and msg.lng is not None:
            if order is None:
                if await offers.current(session, agent, now) is not None:
                    await presence.report(session, agent, lat=msg.lat, lng=msg.lng, accuracy_m=PIN_ACCURACY_M, now=now)
                    await _accept(turn)  # the pin we asked for to accept
                    return
                await presence.set_online(session, agent, True, lat=msg.lat, lng=msg.lng, accuracy_m=PIN_ACCURACY_M,
                                          now=now)  # fmt: skip
                await turn.say("You're online. We'll message you when there's an order near you. Send OFFLINE to stop.")
                return
            await presence.report(session, agent, lat=msg.lat, lng=msg.lng, accuracy_m=PIN_ACCURACY_M, now=now)
            await _location(turn, order)
            return
        if order is None:
            await turn.say("You have no order right now. Stay online and we'll send you one.\n\n" + HELP)
            return
        if msg.kind == "image":
            await _image(turn, order, parser)
            return
        await _command(turn, order, word, text)
    except (work.WorkError, offers.OfferError) as exc:
        await turn.say(_sentence(str(exc)))
    except presence.PresenceError as exc:
        await turn.say(_sentence(str(exc)))
    except _riders_error() as exc:
        await turn.say(_sentence(str(exc)))


def _riders_error() -> type[Exception]:
    from app.dispatch.riders import RiderError

    return RiderError


def _sentence(text: str) -> str:
    text = text.strip()
    return (
        (text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else "."))
        if text
        else "Something went wrong."
    )


# ---- offers ----


async def _accept(turn: _Turn) -> None:
    view = await offers.current(turn.session, turn.agent, turn.now)
    if view is None:
        await turn.say("That offer has closed. Stay online for the next one.")
        return
    try:
        order = await offers.accept(turn.session, turn.agent, view.id, turn.now)
    except offers.OfferError as exc:
        if exc.code == "location_needed":
            await turn.say("Send your location to take this order.", kind="location_request")
            return
        raise
    if order.status in (OrderStatus.agent_assigned,) and order.proof_code is None:
        order.proof_code = f"{secrets.randbelow(900) + 100}"
    budget = await _budget_line(turn.session, order)
    await turn.say(
        f"It's yours: order {order.code}. Your proof code is {order.proof_code}. Write it on a card.\n\n"
        f"{budget}\n\nAt the market, send your location pin and a selfie holding the card.",
        order_id=order.id,
    )


async def _decline(turn: _Turn) -> None:
    view = await offers.current(turn.session, turn.agent, turn.now)
    if view is not None:
        await offers.decline(turn.session, turn.agent, view.id, turn.now)
    # No reply: a skip costs the agent nothing.


async def _budget_line(session: AsyncSession, order: Order) -> str:
    items = (
        await session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position))
    ).scalars()
    lines = [f"• {i.name}" + (f" (up to {_naira(i.cap_kobo)})" if i.cap_kobo else "") for i in items]
    return "The list:\n" + "\n".join(lines)


# ---- check-in (M1) ----


async def _location(turn: _Turn, order: Order) -> None:
    status = order.status
    if status == OrderStatus.agent_assigned and order.agent_id == turn.agent.id:
        turn.state.pin_lat, turn.state.pin_lng, turn.state.pin_at = turn.msg.lat, turn.msg.lng, turn.now
        await _try_check_in(turn, order)
        return
    if status == OrderStatus.shopping and order.agent_id == turn.agent.id:
        await _rider_pin(turn, order)
        return
    if status == OrderStatus.out_for_delivery:
        assert turn.msg.lat is not None
        assert turn.msg.lng is not None
        await work.arrive(turn.session, turn.agent, order.id, fix=GeoPoint(turn.msg.lat, turn.msg.lng),
                          accuracy_m=PIN_ACCURACY_M, now=turn.now)  # fmt: skip
        await turn.say("Arrived. Hand over the bags when the customer gives you their 4-digit PIN, then send it here.",
                       order_id=order.id)  # fmt: skip


async def _try_check_in(turn: _Turn, order: Order) -> None:
    s = turn.state
    window = timedelta(minutes=(await load_settings(turn.session)).get_int("whatsapp.m1_window_minutes"))
    if s.pin_at is None or s.selfie_at is None or s.selfie_media_id is None:
        if s.pin_at is not None and s.selfie_at is None:
            return  # waiting for the selfie: no reply (it costs the agent)
        return
    if abs(s.pin_at - s.selfie_at) > window:
        await turn.say("Send your location pin and the selfie together, within a few minutes.", order_id=order.id)
        s.pin_at = s.selfie_at = None
        return
    if s.selfie_review:
        return  # ops are checking the photo; `review_check_in` finishes it
    await _check_in(turn.session, turn.agent, s, order, turn.now, say=turn.say)


async def _check_in(
    session: AsyncSession, agent: Agent, s: AgentWaState, order: Order, now: datetime, *, say: Any
) -> None:
    assert s.pin_lat is not None
    assert s.pin_lng is not None
    assert s.selfie_media_id is not None
    started = await work.start_shopping(
        session, agent, order.id, selfie_id=s.selfie_media_id, fix=GeoPoint(s.pin_lat, s.pin_lng),
        accuracy_m=PIN_ACCURACY_M, now=now,
    )  # fmt: skip
    s.pin_at = s.selfie_at = None
    s.selfie_media_id, s.selfie_review = None, False
    bank = f" (account ending {started.bank_last4})" if started.bank_last4 else ""
    await say(
        f"Checked in. {_naira(started.first_tranche_kobo)} is on its way to your bank{bank}.\n\n"
        "Send a photo of each item with your code card in it, and the price as the caption, like: pepper 1500. "
        "Send DONE when every item is bought or skipped.",
        order_id=order.id,
    )


# ---- photos ----


async def _photo(turn: _Turn, kind: MediaKind) -> tuple[uuid.UUID, bytes] | None:
    assert turn.msg.image_ref is not None
    try:
        data, declared = await agent_channel().fetch_media(turn.msg.image_ref, get_settings().media_max_bytes)
        record = await store_upload(turn.session, data, kind, content_type=declared)
    except MediaRejected:
        await turn.say("We couldn't use that photo. Send a clear JPEG photo.")
        return None
    return record.id, data


async def _code_ok(turn: _Turn, order: Order, data: bytes, parser: ParserProvider | None) -> bool:
    """True when the photo clearly shows this order's code; False sends it to ops. Each model
    attempt goes into `ai_usage` (task proof_code); `parse_key` says which way it went."""
    reader = parser or parser_from_settings(get_settings())
    if reader is None or order.proof_code is None:
        return False
    settings = await load_settings(turn.session)
    try:
        read = await reader.read_code(data)
    except LlmUnavailable as exc:
        record_attempts(turn.session, exc.attempts, settings, task="proof_code", order_id=order.id,
                        parse_key=PROOF_REVIEW)  # fmt: skip
        return False
    minimum = settings.get_int("whatsapp.code_min_confidence_pct") / 100
    ok = read.code == order.proof_code and read.confidence >= minimum
    record_attempts(turn.session, read.attempts, settings, task="proof_code", order_id=order.id,
                    parse_key=PROOF_OK if ok else PROOF_REVIEW)  # fmt: skip
    return ok


async def _image(turn: _Turn, order: Order, parser: ParserProvider | None) -> None:
    if order.status == OrderStatus.agent_assigned and order.agent_id == turn.agent.id:
        got = await _photo(turn, MediaKind.selfie_live)
        if got is None:
            return
        media_id, data = got
        s = turn.state
        s.selfie_media_id, s.selfie_at = media_id, turn.now
        s.selfie_review = not await _code_ok(turn, order, data, parser)
        if s.selfie_review:
            await turn.say("Checking your photo. We'll message you in a moment.", order_id=order.id)
            return
        if s.pin_at is None:
            return  # waiting for the pin: no reply
        await _try_check_in(turn, order)
        return
    if order.status in (OrderStatus.shopping, OrderStatus.extra_approval) and order.agent_id == turn.agent.id:
        await _item_photo(turn, order, parser)
        return
    await turn.say("We don't need a photo now.\n\n" + HELP)


async def _open_items(session: AsyncSession, order: Order) -> list[tuple[uuid.UUID, str]]:
    states = await item_states(session, order.id)
    items = (
        await session.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position))
    ).scalars()
    return [(i.id, i.name) for i in items if states.get(i.id) not in ("bought", "skipped")]


async def _item_photo(turn: _Turn, order: Order, parser: ParserProvider | None) -> None:
    left = await _open_items(turn.session, order)
    caption = turn.msg.text or ""
    read = captions.read(caption, left)
    if read.item_id is None or read.price_kobo is None:
        names = ", ".join(n for _, n in left) or "none"
        await turn.say(f"Add the item and price as the caption, like: pepper 1500. Still to buy: {names}.",
                       order_id=order.id)  # fmt: skip
        return
    got = await _photo(turn, MediaKind.receipt)
    if got is None:
        return
    media_id, data = got
    review = not await _code_ok(turn, order, data, parser)
    spot = await _where(turn.session, turn.agent, turn.state)
    try:
        released = await work.record_purchase(
            turn.session, turn.agent, order.id, item_id=read.item_id, price_kobo=read.price_kobo, quantity_milli=None,
            photo_id=media_id, fix=spot, accuracy_m=PIN_ACCURACY_M, review=review,
            confirmed=caption.lower().rstrip().endswith(" ok"), now=turn.now,
        )  # fmt: skip
    except work.WorkError as exc:
        if exc.code == "check_purchase":
            again = "If it's right, send the photo again with OK at the end of the caption."
            await turn.say(f"{_sentence(str(exc))} {again}", order_id=order.id)
            return
        raise
    name = next(n for i, n in left if i == read.item_id)
    s = turn.state
    s.ack_items = [*s.ack_items, f"{name} {_naira(read.price_kobo)}" + (" (checking the code)" if review else "")]
    if released:
        await flush_ack(turn.session, turn.agent.id, now=turn.now, tranche=True)
        return
    if s.ack_due_at is None:
        settings = await load_settings(turn.session)
        s.ack_due_at = turn.now + timedelta(seconds=settings.get_int("whatsapp.ack_batch_seconds"))
        from app.jobs.defer import defer_in_tx

        await defer_in_tx(turn.session, ACK, scheduled_at=s.ack_due_at, agent_id=str(turn.agent.id),
                          queueing_lock=f"wa-ack:{turn.agent.id}")  # fmt: skip


async def _where(session: AsyncSession, agent: Agent, state: AgentWaState) -> GeoPoint:
    from app.dispatch import riders

    found = await riders.position(session, agent.id)
    if found is not None:
        return found[0]
    if state.pin_lat is not None and state.pin_lng is not None:
        return GeoPoint(state.pin_lat, state.pin_lng)
    raise work.WorkError("location_needed", "send your location pin first", 422)


async def flush_ack(
    session: AsyncSession, agent_id: uuid.UUID, *, now: datetime | None = None, tranche: bool = False
) -> bool:
    """One acknowledgement for the item photos saved since the last one (the `agents.wa_ack`
    job, or at once when a photo released the next money)."""
    now = now or datetime.now(UTC)
    agent = await session.get(Agent, agent_id)
    if agent is None:
        return False
    state = await _state(session, agent)
    saved, state.ack_items, due = list(state.ack_items), [], state.ack_due_at
    state.ack_due_at = None
    if not saved and not tranche:
        return False
    order = await current_order(session, agent.id)
    left = len(await _open_items(session, order)) if order else 0
    body = f"✓ {len(saved)} saved: {', '.join(saved)}." if saved else ""
    if tranche and order is not None:
        from app.escrow import service as escrow

        body += f" More money is on its way: {_naira(await escrow.released_kobo(session, order.id))} sent so far."
    body += f" {left} to go." if left else " All bought: send DONE."
    stamp = int((due or now).timestamp())
    key = f"agent-ack:{agent.id}:{stamp}:{len(saved)}:{int(tranche)}"
    return await _say(session, agent, state, body.strip(), key=key, order_id=order.id if order else None, now=now)


# ---- shopping commands, hand-off and delivery ----


async def _command(turn: _Turn, order: Order, word: str, text: str) -> None:
    me = turn.agent.id
    if order.status in (OrderStatus.shopping, OrderStatus.extra_approval) and order.agent_id == me:
        if word.startswith("skip "):
            left = await _open_items(turn.session, order)
            item_id = captions.match_item(text[5:], left)
            if item_id is None:
                await turn.say(f"Which item? Still to buy: {', '.join(n for _, n in left)}.", order_id=order.id)
                return
            await work.skip(turn.session, turn.agent, order.id, item_id, "not_available")
            state = turn.state
            state.ack_items = [*state.ack_items, f"{next(n for i, n in left if i == item_id)} skipped"]
            await flush_ack(turn.session, me, now=turn.now)
            return
        if word == "done":
            await _done(turn, order)
            return
        if word == "rider":
            await turn.say(
                "Send your location: the rider will meet you there.", order_id=order.id, kind="location_request"
            )
            return
        if word == "go":
            await work.start_delivery(turn.session, turn.agent, order.id)
            await turn.say(_head_to(order), order_id=order.id)
            return
    digits = "".join(ch for ch in word if ch.isdigit())
    if order.status == OrderStatus.arrived and len(digits) == 4 and digits == word:
        done = await work.complete(turn.session, turn.agent, order.id, digits)
        await turn.say(f"Delivered: order {done.code}. Thank you! Your fees are in your wallet.", order_id=order.id)
        return
    if order.status == OrderStatus.shopping and order.agent_id != me and len(digits) == 4 and digits == word:
        from app.dispatch import riders

        picked = await riders.pickup(turn.session, turn.agent, order.id, digits, fix=None, now=turn.now)
        await turn.say(f"Bags picked up. {_head_to(picked)}", order_id=order.id)
        return
    await turn.say(HELP, order_id=order.id)


def _head_to(order: Order) -> str:
    spot = order.details.get("delivery") or {}
    where = spot.get("landmark") or spot.get("address_text") or "the customer"
    lat, lng = spot.get("lat"), spot.get("lng")
    link = f" https://www.google.com/maps/dir/?api=1&destination={lat},{lng}" if lat and lng else ""
    return f"Head to {where}.{link} At the gate, send your location pin, then the customer's 4-digit PIN."


async def _done(turn: _Turn, order: Order) -> None:
    from app.orders import legs as order_legs

    pending = list(turn.state.ack_items)
    turn.state.ack_items, turn.state.ack_due_at = [], None
    after = await work.done_shopping(turn.session, turn.agent, order.id)
    saved = f"✓ {len(pending)} saved. " if pending else ""
    legs = await order_legs.for_order(turn.session, order.id)
    if order_legs.is_split(legs):
        await turn.say(
            f"{saved}Wait at the meeting point. We'll message you when the rider is coming.", order_id=order.id
        )
    elif after.status == OrderStatus.out_for_delivery:
        await turn.say(saved + _head_to(order), order_id=order.id)
    else:
        await turn.say(f"{saved}Send GO when you set off to the customer.", order_id=order.id)


async def _rider_pin(turn: _Turn, order: Order) -> None:
    """A pin while shopping: once every item is done it's where to meet a rider."""
    from app.dispatch import riders
    from app.orders import legs as order_legs

    if await work.items_left(turn.session, order.id):
        return  # just a position update
    assert turn.msg.lat is not None
    assert turn.msg.lng is not None
    legs = await order_legs.for_order(turn.session, order.id)
    if not order_legs.is_split(legs):
        await riders.hand_off_by_choice(turn.session, turn.agent, order.id)
    await riders.set_meeting_point(turn.session, turn.agent, order.id, lat=turn.msg.lat, lng=turn.msg.lng, label=None)
    await turn.say(
        "Looking for a rider. We'll message you when one is coming, with the hand-off code.", order_id=order.id
    )


# ---- notices (offers and the rest) ----


def job_params(data: dict[str, Any]) -> tuple[str, str, str, str]:
    """`agent_new_job` (Utility, approved 11 Dec 2026): "Job alert for your agent account: run
    order {{1}} near {{2}} is waiting for you. Fee: ₦{{3}} for {{4}} items. …" -> (order code,
    near, the agent's fee like 1,445, item count). The template names no brand; a template
    that does takes `whatsapp.brand_name` as a parameter."""
    return (
        str(data.get("code", "")),
        str(data.get("near") or NO_MARKET),
        str(data.get("earn", "")),
        str(data.get("items", "")),
    )


def offer_text(data: dict[str, Any]) -> str:
    """The interactive offer, as on the whatsapp-agent board: "New order · RN-2046 / You earn
    ₦1,400 · 6 items, budget ₦16,700 · deliver to Ewet Housing, 0.9 km / Accept within 90
    seconds." It shows the delivery area; `near` is for job alerts only. Parts an older
    notice lacks are left out."""
    head = f"New order · {data['code']}" if data.get("code") else "New order"
    line = f"You earn ₦{data.get('earn', '')} · {data.get('items', '')} items"
    if data.get("budget"):
        line += f", budget ₦{data['budget']}"
    if data.get("area"):
        line += f" · {data.get('lead') or 'deliver to'} {data['area']}"
        if isinstance(data.get("distance_m"), int | float):
            line += f", {data['distance_m'] / 1000:.1f} km"
    return f"{head}\n{line}\nAccept within {data.get('seconds', 90)} seconds."


async def notice(session: AsyncSession, agent: Agent, row: Notification) -> bool:
    """Send a queued agent notice by WhatsApp instead of push. Offers get Accept / Skip buttons,
    or the `agent_new_job` template when the agent's 24-hour window is closed."""
    now = datetime.now(UTC)
    state = await _state(session, agent)
    title = texts.AGENT[row.kind][0]
    data = {k: v for k, v in row.data.items() if isinstance(v, str | int | float)}
    try:
        title, text, _sms = texts.render(texts.AGENT, row.kind, data)
    except (KeyError, IndexError):
        text = title
    key = f"notice:{row.id}"
    if row.kind == "offer":
        settings = await load_settings(session)
        template = Template(settings.get_str("whatsapp.agent_job_template"), job_params(data), button_payload="accept")
        return await _say(
            session, agent, state, offer_text(data), key=key, order_id=row.order_id, now=now, kind="buttons",
            choices=(Choice("accept", "Accept"), Choice("skip", "Skip")), template=template, purpose="offer",
        )  # fmt: skip
    return await _say(session, agent, state, text, key=key, order_id=row.order_id, now=now, purpose=row.kind)


# ---- ops: photos to check ----


async def review_check_in(session: AsyncSession, agent_id: uuid.UUID, *, accepted: bool) -> None:
    """Ops looked at a check-in selfie whose code wasn't clear."""
    agent = await session.get_one(Agent, agent_id)
    state = await _state(session, agent)
    if state.selfie_media_id is None or not state.selfie_review:
        raise work.WorkError("not_found", "no check-in photo waiting", 404)
    now = datetime.now(UTC)
    order = await current_order(session, agent.id)
    key = f"agent-review:{state.selfie_media_id}"

    async def say(body: str, order_id: uuid.UUID | None = None) -> None:
        await _say(session, agent, state, body, key=key, order_id=order_id, now=now)

    if not accepted or order is None:
        state.selfie_media_id, state.selfie_at, state.selfie_review = None, None, False
        await say(
            "We couldn't see your code card. Send the selfie again, holding the card clearly.",
            order.id if order else None,
        )
        return
    state.selfie_review = False
    if state.pin_at is None:
        await say("Photo checked. Now send your location pin.", order.id)
        return
    await _check_in(session, agent, state, order, now, say=say)


async def photos_to_check(session: AsyncSession) -> list[dict[str, Any]]:
    from app.orders.models import OrderPurchase

    out: list[dict[str, Any]] = []
    selfies = (
        await session.execute(
            select(AgentWaState, Agent)
            .join(Agent, Agent.id == AgentWaState.agent_id)
            .where(AgentWaState.selfie_review.is_(True), AgentWaState.selfie_media_id.is_not(None))
        )
    ).all()
    for state, agent in selfies:
        order = await current_order(session, agent.id)
        out.append({"kind": "check_in", "id": str(agent.id), "media_id": str(state.selfie_media_id),
                    "agent": agent.first_name or agent.display_name, "order_code": order.code if order else None,
                    "proof_code": order.proof_code if order else None, "at": state.selfie_at})  # fmt: skip
    rows = (
        await session.execute(
            select(OrderPurchase, Order, OrderItem)
            .join(Order, Order.id == OrderPurchase.order_id)
            .join(OrderItem, OrderItem.id == OrderPurchase.order_item_id)
            .where(OrderPurchase.proof_status == "review")
        )
    ).all()
    for purchase, order, item in rows:
        out.append({"kind": "purchase", "id": str(purchase.id), "media_id": str(purchase.photo_media_id),
                    "agent": None, "order_code": order.code, "proof_code": order.proof_code,
                    "item": item.name, "price_kobo": purchase.price_kobo, "at": purchase.recorded_at})  # fmt: skip
    return out
