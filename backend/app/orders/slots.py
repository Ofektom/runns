"""Delivery slots (settings `orders.slots`, `orders.next_day_cutoff`, Africa/Lagos).

Next-day delivery is the default: before the cutoff, "tomorrow" is the next day; after
it, the day after. Same-day runs stay off until Phase 3 adds the float check.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.catalog.config_store import SettingsView

LAGOS = ZoneInfo("Africa/Lagos")


class UnknownSlot(ValueError):
    pass


@dataclass(frozen=True)
class Slot:
    key: str
    label: str
    deliver_by: str  # "13:00", Africa/Lagos
    date: date


def _cutoff(settings: SettingsView) -> time:
    hours, minutes = settings.get_str("orders.next_day_cutoff").split(":")
    return time(int(hours), int(minutes))


def delivery_date(now: datetime, settings: SettingsView) -> date:
    local = now.astimezone(LAGOS)
    days = 1 if local.time() < _cutoff(settings) else 2
    return local.date() + timedelta(days=days)


def available_slots(now: datetime, settings: SettingsView) -> list[Slot]:
    day = delivery_date(now, settings)
    rows: list[dict[str, Any]] = settings.get("orders.slots")
    return [Slot(r["key"], r["label"], r["deliver_by"], day) for r in rows]


def resolve_slot(key: str | None, now: datetime, settings: SettingsView) -> Slot:
    """The chosen slot, or the first one when none was chosen (WhatsApp default)."""
    slots = available_slots(now, settings)
    if key is None:
        return slots[0]
    for slot in slots:
        if slot.key == key:
            return slot
    raise UnknownSlot(key)
