"""Run-type fixtures. `courier` (the test-only run type) lives in tests/conftest.py."""

from __future__ import annotations

from typing import Any

import pytest

from app.catalog.config_store import SettingsView, default_settings


@pytest.fixture
def courier_settings(courier: Any) -> SettingsView:
    return default_settings().with_overrides(run_types__enabled=["market", "courier"])
