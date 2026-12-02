"""The golden set: every expected row is matched or flagged "not priced", never mismatched."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.catalog.config_store import default_settings
from app.catalog.price_index import sample_index
from app.parsing.llm import FakeParser
from app.parsing.service import parse_list

GOLDEN = Path(__file__).parent / "golden" / "lists.yaml"
ENTRIES: list[dict[str, Any]] = yaml.safe_load(GOLDEN.read_text())
READY = [e for e in ENTRIES if e.get("expected") != "TODO"]
INDEX = sample_index()


def test_golden_set_is_big_enough() -> None:
    assert len(READY) >= 40
    assert len({e["id"] for e in ENTRIES}) == len(ENTRIES)


@pytest.mark.parametrize("entry", READY, ids=[e["id"] for e in READY])
async def test_golden_list(entry: dict[str, Any]) -> None:
    answers = {k.lower(): tuple(v) for k, v in (entry.get("llm") or {}).items()}
    llm = FakeParser(answers=answers)  # type: ignore[arg-type]
    outcome = await parse_list(entry["text"], index=INDEX, settings=default_settings(), llm=llm)
    rows = outcome.rows
    expected = entry["expect"]
    got = [(r.line, r.name, r.item_id and INDEX.by_id[r.item_id].slug, r.quantity_milli, r.cap_kobo) for r in rows]
    assert len(rows) == len(expected), got
    for row, want in zip(rows, expected, strict=True):
        where = f"{entry['id']}: {row.line!r} -> {got[rows.index(row)]}"
        if want.get("unpriced"):
            assert not row.resolved, where
            assert row.cap_kobo == (want["cap"] * 100 if want.get("cap") else None), where
            continue
        assert row.resolved, where
        assert INDEX.by_id[row.item_id].slug == want["item"], where  # type: ignore[index]
        if "cap" in want:
            assert (row.cap_kobo, row.quantity_milli) == (want["cap"] * 100, None), where
        else:
            assert row.cap_kobo is None, where
            assert row.quantity_milli == round(want.get("qty", 1) * 1000), where


def test_import_golden_appends_anonymised_lists_marked_todo(tmp_path: Path) -> None:
    from app.parsing.golden import import_golden

    source = tmp_path / "lists.txt"
    source.write_text(
        "My name is Ekaette Udo\ngarri 2 paint\ncall 08031234567\nugwu 1000 pls send to ima@example.com\n"
        "---\nAddress: 12 Ikot Ekpene Road\ntomatoes 2000\n"
    )
    out = tmp_path / "golden.yaml"
    out.write_text("- id: imported-0007\n  expected: TODO\n  text: x\n  expect: []\n")
    assert import_golden(source, out) == 2
    entries = yaml.safe_load(out.read_text())
    assert [e["id"] for e in entries] == ["imported-0007", "imported-0008", "imported-0009"]
    assert entries[1] == {
        "id": "imported-0008",
        "expected": "TODO",
        "text": "garri 2 paint\nugwu 1000 pls send to [email]\n",
        "expect": [],
    }
    assert entries[2]["text"] == "tomatoes 2000\n"
    assert "0803" not in out.read_text()
    assert "Ekaette" not in out.read_text()
