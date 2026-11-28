"""Write the API's OpenAPI schema to backend/openapi.json (web types are generated from it)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("JOBS_MODE", "off")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app


def main() -> int:
    schema = create_app().openapi()
    out = Path(__file__).resolve().parents[1] / "openapi.json"
    text = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    if "--check" in sys.argv:
        if not out.exists() or out.read_text() != text:
            print("backend/openapi.json is out of date: run `make types`", file=sys.stderr)
            return 1
        print("openapi.json is up to date")
        return 0
    out.write_text(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
