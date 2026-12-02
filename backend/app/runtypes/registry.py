"""Run-type registry. `discover()` imports every sub-package of `app.runtypes`; each one
calls `register()`. `enabled()` keeps the types listed in the setting `run_types.enabled`.
"""

from __future__ import annotations

import importlib
import pkgutil

import structlog

import app.runtypes as package
from app.catalog.config_store import SettingsView
from app.catalog.fee_rules import register_rule_model
from app.runtypes.base import RunType

log = structlog.get_logger(__name__)

_types: dict[str, RunType] = {}
_discovered = False


class UnknownRunType(LookupError):
    pass


def register(cls: type[RunType]) -> type[RunType]:
    """Register a run type (usable as a class decorator). Re-registering the same class is a no-op."""
    existing = _types.get(cls.key)
    if existing is not None:
        if type(existing) is cls:
            return cls
        raise ValueError(f"run type {cls.key} is already registered by {type(existing).__name__}")
    for code, model in cls.fee_rule_models.items():
        register_rule_model(code, model)
    _types[cls.key] = cls()
    return cls


def unregister(key: str) -> None:
    """Tests only: remove a type registered for one test."""
    _types.pop(key, None)


def discover() -> dict[str, RunType]:
    global _discovered
    if not _discovered:
        for module in pkgutil.iter_modules(package.__path__):
            if module.ispkg:
                importlib.import_module(f"{package.__name__}.{module.name}")
        _discovered = True
    return dict(_types)


def get(key: str) -> RunType:
    discover()
    try:
        return _types[key]
    except KeyError:
        raise UnknownRunType(key) from None


def all_types() -> list[RunType]:
    return list(discover().values())


def enabled(settings: SettingsView) -> list[RunType]:
    registered = discover()
    keys: list[str] = list(settings.get("run_types.enabled"))
    for key in keys:
        if key not in registered:
            log.warning("run_type_enabled_but_unknown", run_type=key)
    return [registered[k] for k in keys if k in registered]


def is_enabled(key: str, settings: SettingsView) -> bool:
    return any(t.key == key for t in enabled(settings))
