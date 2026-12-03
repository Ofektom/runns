"""The web E2E fee fixture is the seed's fees: regenerate it when the seed changes."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dump_public_fees.py"


def test_web_fee_fixture_matches_the_seed() -> None:
    spec = importlib.util.spec_from_file_location("dump_public_fees", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.OUT.read_text() == module.build(), "run: cd backend && uv run python scripts/dump_public_fees.py"
