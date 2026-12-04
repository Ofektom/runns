"""When an order is delivered (Africa/Lagos).

"As soon as possible" (slot `now`) is the default (founder, 2026-12-03): the agent starts
when the order is paid. It is offered only while all of these hold:
- `orders.same_day_enabled` (the master switch) is on;
- the time is inside `orders.now_hours` (markets open, last order for today);
- the float check passes (`app.orders.float_gate`, CLAUDE.md rule 19).
Otherwise the customer books ahead.

"Book ahead" offers the scheduled slots in `orders.slots`: today's, when same-day is on and
they're at least `orders.book_ahead_lead_minutes` away, then the next delivery day's
(before `orders.next_day_cutoff` that's tomorrow; after it, the day after).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.catalog.config_store import SettingsView

LAGOS = ZoneInfo("Africa/Lagos")
NOW = "now"


class UnknownSlot(ValueError):
    pass


@dataclass(frozen=True)
class Slot:
    key: str  # "now", or "<scheduled key>" for the next delivery day, "today-<key>" for later today
    label: str
    deliver_by: str | None  # "13:00" (Africa/Lagos); None for "now" (the ETA comes from matching)
    date: date
    kind: Literal["now", "scheduled"] = "scheduled"


def _hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def delivery_date(now: datetime, settings: SettingsView) -> date:
    """The next day with scheduled slots: tomorrow before the cutoff, the day after past it."""
    local = now.astimezone(LAGOS)
    days = 1 if local.time() < _hhmm(settings.get_str("orders.next_day_cutoff")) else 2
    return local.date() + timedelta(days=days)


def now_open(now: datetime, settings: SettingsView) -> bool:
    """Inside the hours when "as soon as possible" can be ordered."""
    hours = settings.get("orders.now_hours")
    local = now.astimezone(LAGOS).time()
    return _hhmm(hours["open"]) <= local < _hhmm(hours["close"])


def now_available(now: datetime, settings: SettingsView, *, float_ok: bool) -> bool:
    return settings.get_bool("orders.same_day_enabled") and now_open(now, settings) and float_ok


def _part(key: str) -> str:
    return key.replace("_", " ")


def available_slots(now: datetime, settings: SettingsView, *, float_ok: bool = False) -> list[Slot]:
    local = now.astimezone(LAGOS)
    rows: list[dict[str, Any]] = settings.get("orders.slots")
    out: list[Slot] = []
    if now_available(now, settings, float_ok=float_ok):
        out.append(Slot(NOW, "As soon as possible", None, local.date(), "now"))
    if settings.get_bool("orders.same_day_enabled") and float_ok:
        lead = timedelta(minutes=settings.get_int("orders.book_ahead_lead_minutes"))
        for r in rows:
            by = datetime.combine(local.date(), _hhmm(r["deliver_by"]), LAGOS)
            if by - local >= lead:
                out.append(Slot(f"today-{r['key']}", f"This {_part(r['key'])}", r["deliver_by"], local.date()))
    day = delivery_date(now, settings)
    word = "Tomorrow" if day == local.date() + timedelta(days=1) else f"{day:%A}"
    out.extend(Slot(r["key"], f"{word} {_part(r['key'])}", r["deliver_by"], day) for r in rows)
    return out


def resolve_slot(key: str | None, now: datetime, settings: SettingsView, *, float_ok: bool = False) -> Slot:
    """The chosen slot, or the first one when none was chosen ("now" when it's available)."""
    slots = available_slots(now, settings, float_ok=float_ok)
    if key is None:
        return slots[0]
    for slot in slots:
        if slot.key == key:
            return slot
    raise UnknownSlot(key)
