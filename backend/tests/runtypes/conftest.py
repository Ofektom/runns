"""Run-type fixtures: the test-only courier is registered for a test and enabled in settings."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.catalog.config_store import SettingsView, default_settings
from app.runtypes import registry

from .courier import CourierRunType


@pytest.fixture
def courier() -> Iterator[CourierRunType]:
    registry.register(CourierRunType)
    try:
        yield registry.get("courier")  # type: ignore[misc]
    finally:
        registry.unregister("courier")


@pytest.fixture
def courier_settings(courier: CourierRunType) -> SettingsView:
    return default_settings().with_overrides(run_types__enabled=["market", "courier"])
