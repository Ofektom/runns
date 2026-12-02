"""Append real customer lists to the golden set, anonymised (`make import-golden FILE=lists.txt`).

Input: lists separated by a line of `---` (or two blank lines). Phone numbers and email
addresses are masked; lines that carry a name, an address or contact details are dropped.
Entries are written with `expected: TODO` and skipped by the tests until someone fills
in what each line should become.

python -m app.parsing.golden lists.txt [tests/parsing/golden/lists.yaml]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from app.parsing.rules import mask_phone_numbers

DEFAULT_OUT = Path(__file__).resolve().parents[2] / "tests" / "parsing" / "golden" / "lists.yaml"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_HANDLE = re.compile(r"(?<!\w)@\w+")
_PERSONAL = re.compile(
    r"^\s*(?:my name|name|from|address|deliver(?:y)? to|send to|call|phone|tel|landmark|house|no\.?\s*\d+)\b",
    re.IGNORECASE,
)
_SPLIT = re.compile(r"^\s*-{3,}\s*$|\n\s*\n\s*\n", re.MULTILINE)
_ID = re.compile(r"^- id: imported-(\d+)\s*$", re.MULTILINE)


def anonymise(text: str) -> str:
    kept = []
    for line in text.splitlines():
        if _PERSONAL.match(line):
            continue
        line = _HANDLE.sub("[handle]", _EMAIL.sub("[email]", mask_phone_numbers(line))).rstrip()
        if line.strip():
            kept.append(line)
    return "\n".join(kept)


def split_lists(raw: str) -> list[str]:
    return [chunk.strip("\n") for chunk in _SPLIT.split(raw) if chunk and chunk.strip()]


def entries_yaml(lists: list[str], first_number: int) -> str:
    out = []
    for offset, text in enumerate(lists):
        body = "\n".join(f"    {line}" for line in text.splitlines())
        out.append(f"\n- id: imported-{first_number + offset:04d}\n  expected: TODO\n  text: |\n{body}\n  expect: []\n")
    return "".join(out)


def import_golden(source: Path, out: Path = DEFAULT_OUT) -> int:
    lists = [a for a in (anonymise(chunk) for chunk in split_lists(source.read_text())) if a]
    existing = out.read_text() if out.exists() else ""
    numbers = [int(n) for n in _ID.findall(existing)]
    with out.open("a") as handle:
        handle.write(entries_yaml(lists, max(numbers, default=0) + 1))
    return len(lists)


def main(argv: list[str]) -> int:
    if not 1 <= len(argv) <= 2:
        print("usage: python -m app.parsing.golden LISTS.txt [OUT.yaml]", file=sys.stderr)
        return 2
    count = import_golden(Path(argv[0]), Path(argv[1]) if len(argv) == 2 else DEFAULT_OUT)
    print(f"appended {count} lists with expected: TODO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
