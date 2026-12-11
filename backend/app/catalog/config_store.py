"""Read business settings and the current fee rules (CLAUDE.md rule 13).

Values come from the `settings` and `fee_rules` tables. A setting missing from the table
falls back to its seed default (and logs once), so a new key works before `make seed`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypeVar

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import seed_data
from app.catalog.fee_rules import (
    BandsRule,
    CollectionRule,
    FlatRule,
    PercentCapRule,
    PercentFlatCapRule,
    ThresholdRule,
    _Rule,
    parse_rule,
)
from app.catalog.models import FeeRule, Setting

log = structlog.get_logger(__name__)

SEED_DEFAULTS: dict[str, Any] = {key: value for key, value, _ in seed_data.SETTINGS}
_warned: set[str] = set()

R = TypeVar("R", bound=_Rule)


class SettingsView:
    """A snapshot of the settings table, read once per request or job."""

    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        if key in self._values:
            return self._values[key]
        if key in SEED_DEFAULTS:
            if key not in _warned:
                _warned.add(key)
                log.warning("setting_missing_using_default", key=key)
            return SEED_DEFAULTS[key]
        raise KeyError(f"unknown setting {key}")

    def get_int(self, key: str) -> int:
        value = self.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} must be an integer")
        return value

    def get_bool(self, key: str) -> bool:
        value = self.get(key)
        if not isinstance(value, bool):
            raise TypeError(f"setting {key} must be true or false")
        return value

    def get_str(self, key: str) -> str:
        value = self.get(key)
        if not isinstance(value, str):
            raise TypeError(f"setting {key} must be text")
        return value

    def with_overrides(self, **values: Any) -> SettingsView:
        """A copy with some keys replaced (tests and what-if pricing)."""
        return SettingsView({**self._values, **{k.replace("__", "."): v for k, v in values.items()}})


async def load_settings(session: AsyncSession) -> SettingsView:
    rows = (await session.execute(select(Setting.key, Setting.value))).all()
    return SettingsView({str(key): value for key, value in rows})


def default_settings() -> SettingsView:
    """The seed defaults alone (pure unit tests and sample calculations)."""
    return SettingsView(dict(SEED_DEFAULTS))


@dataclass(frozen=True)
class ActiveRule:
    code: str
    version: int
    rule: _Rule


class FeeRules:
    """The fee rules in force, zone-specific ones taking precedence over global ones."""

    def __init__(self, rules: dict[str, ActiveRule]) -> None:
        self._rules = rules

    def get(self, code: str, kind: type[R]) -> R:
        active = self._rules.get(code)
        if active is None:
            raise KeyError(f"no fee rule {code} in force")
        if not isinstance(active.rule, kind):
            raise TypeError(f"fee rule {code} is not a {kind.__name__}")
        return active.rule

    def bands(self, code: str) -> BandsRule:
        return self.get(code, BandsRule)

    def flat(self, code: str) -> FlatRule:
        return self.get(code, FlatRule)

    def percent_cap(self, code: str) -> PercentCapRule:
        return self.get(code, PercentCapRule)

    def threshold(self, code: str) -> ThresholdRule:
        return self.get(code, ThresholdRule)

    def collection(self, collection_channel: str) -> CollectionRule:
        """The collection fee for a payment channel (`web_checkout` | `dva`)."""
        code = f"collection_fee.{collection_channel}"
        active = self._rules.get(code)
        if active is None:
            raise KeyError(f"no fee rule {code} in force")
        if not isinstance(active.rule, PercentCapRule | PercentFlatCapRule):
            raise TypeError(f"fee rule {code} is not a collection fee")
        return active.rule

    def has(self, code: str) -> bool:
        return code in self._rules

    def versions(self) -> dict[str, int]:
        return {code: r.version for code, r in sorted(self._rules.items())}

    def with_defaults(self, defaults: dict[str, dict[str, Any]]) -> FeeRules:
        """Add rules that are not in force yet, as version 0 (a run type's own seed rules in tests)."""
        extra = {code: ActiveRule(code, 0, parse_rule(code, rule)) for code, rule in defaults.items()}
        return FeeRules({**extra, **self._rules})


async def load_fee_rules(session: AsyncSession, zone_id: Any = None, at: datetime | None = None) -> FeeRules:
    now = at or datetime.now(UTC)
    stmt = (
        select(FeeRule)
        .where(FeeRule.effective_from <= now)
        .where(or_(FeeRule.effective_to.is_(None), FeeRule.effective_to > now))
        .where(or_(FeeRule.zone_id.is_(None), FeeRule.zone_id == zone_id))
        .order_by(FeeRule.code, FeeRule.version)
    )
    chosen: dict[str, tuple[bool, ActiveRule]] = {}
    for row in (await session.execute(stmt)).scalars():
        zoned = row.zone_id is not None
        current = chosen.get(row.code)
        # Prefer a zone-specific rule; within the same scope, the highest version wins.
        if current is None or (zoned, row.version) >= (current[0], current[1].version):
            chosen[row.code] = (zoned, ActiveRule(row.code, row.version, parse_rule(row.code, row.rule)))
    return FeeRules({code: active for code, (_, active) in chosen.items()})


def default_fee_rules() -> FeeRules:
    """The seeded rules, version 1 (pure unit tests and sample calculations)."""
    return FeeRules({code: ActiveRule(code, 1, parse_rule(code, rule)) for code, _zone, rule in seed_data.FEE_RULES})
