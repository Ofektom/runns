"""WhatsApp intake for the market run: gathers a list (typed or transcribed), a pin and an
optional market choice. Parsing and quoting happen in jobs the engine starts once both
the list and the pin are in; this handler only keeps the draft and says what's missing.
"""

from __future__ import annotations

from app.conversation.messages import InboundEvent, Reply
from app.runtypes.base import IntakeContext, IntakeResult, Place
from app.runtypes.market.copy import COPY
from app.runtypes.market.intake import NEAREST, WhatsAppDraft

MARKET_CHOICE_PREFIX = "market:"


def intake(ctx: IntakeContext, event: InboundEvent) -> IntakeResult:
    if event.is_cancel:
        return IntakeResult(draft={}, cancelled=True)
    draft = WhatsAppDraft.model_validate(dict(ctx.draft))
    replies: list[Reply] = []
    if event.kind in ("text", "transcript") and (event.text or "").strip():
        text = event.text.strip()  # type: ignore[union-attr]
        draft.list_text = f"{draft.list_text}\n{text}" if draft.list_text else text
    elif event.kind == "location" and event.lat is not None and event.lng is not None:
        landmark = (event.place_name or "").strip()[:200] or None
        draft.delivery = Place(lat=event.lat, lng=event.lng, landmark=landmark)
    elif event.kind == "choice" and (event.choice_id or "").startswith(MARKET_CHOICE_PREFIX):
        slug = event.choice_id.removeprefix(MARKET_CHOICE_PREFIX)  # type: ignore[union-attr]
        known = {m.slug: m.name for m in ctx.markets}
        if slug == NEAREST or slug in known:
            draft.market = slug
            if slug in known:
                replies.append(Reply(body=COPY.whatsapp["market_picked"].format(market=known[slug]), purpose="market"))
    missing = tuple(name for name, value in (("list", draft.list_text), ("pin", draft.delivery)) if not value)
    return IntakeResult(draft=draft.model_dump(mode="json"), missing=missing, replies=tuple(replies))
