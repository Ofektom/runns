"""Write the website's fee bands, as `GET /v1/public/fees` returns them for the seed, to
web/e2e/fixtures/fees.json. The web E2E tests serve this file as the mocked API, and
tests/test_public_fees_fixture.py fails when the seed changes and the file wasn't regenerated.

Run: cd backend && uv run python scripts/dump_public_fees.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("JOBS_MODE", "off")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.catalog.config_store import default_fee_rules, default_settings
from app.public.router import fees_out

OUT = Path(__file__).resolve().parents[2] / "web" / "e2e" / "fixtures" / "fees.json"


def build() -> str:
    return json.dumps(fees_out(default_settings(), default_fee_rules()).model_dump(mode="json"), indent=2) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(build())
    print(f"wrote {OUT}")
