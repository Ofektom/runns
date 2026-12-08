"""User-facing words.

- CLAUDE.md rule 14: "escrow" is an internal word. No customer- or agent-facing copy
  (chat templates, SMS, payment messages, run-type copy, API messages) may use it.
- BRAND.md "Wording: runs": "run"/"runs" (Nigerian slang) appear only in the allow-listed
  headlines (web/copy-allowlist.json, shared with the web check:copy). Everything else
  says order, shopping, delivery or trip.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from app.runtypes import registry

APP = Path(__file__).resolve().parents[1] / "app"
COPY_MODULES = [
    APP / "conversation" / "templates.py",
    APP / "customers" / "sms.py",
    APP / "payments" / "base.py",
    APP / "notify" / "texts.py",
    *sorted((APP / "runtypes").glob("*/copy.py")),
]
# Modules whose strings reach customers as API messages (problem titles and details,
# tracking labels, chat notices).
API_MODULES = [
    APP / "orders" / "router.py",
    APP / "orders" / "live_router.py",
    APP / "orders" / "tracking.py",
    APP / "orders" / "purchases.py",
    APP / "orders" / "cancel.py",
    APP / "agents" / "router.py",
    APP / "agents" / "orders_router.py",
    APP / "agents" / "home_router.py",
    APP / "agents" / "work.py",
    APP / "agents" / "kyc.py",
    APP / "dispatch" / "offers.py",
    APP / "dispatch" / "presence.py",
    APP / "public" / "router.py",
    APP / "public" / "fees.py",
    APP / "parsing" / "router.py",
    APP / "chat" / "masking.py",
    APP / "chat" / "service.py",
    APP / "payments" / "collect.py",
    APP / "payments" / "refunds.py",
    APP / "payments" / "dva.py",
    APP / "payments" / "live.py",
    APP / "catalog" / "place_editor.py",
]
WORD = re.compile(r"escrow", re.IGNORECASE)
RUNS = re.compile(r"\bruns?\b", re.IGNORECASE)
ALLOWLIST_FILE = APP.parents[1] / "web" / "copy-allowlist.json"


def _allowed() -> set[str]:
    return {_norm(s) for s in json.loads(ALLOWLIST_FILE.read_text())["runs"]}


def _norm(text: str) -> str:
    return text.strip().strip(".!?,:;").strip().lower()


def runs_offenders(strings: list[str]) -> list[str]:
    allowed = _allowed()
    return [s for s in strings if RUNS.search(s) and _norm(s) not in allowed]


def _strings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def test_copy_modules_exist() -> None:
    assert all(path.exists() for path in COPY_MODULES)
    assert len(COPY_MODULES) >= 4


def test_no_user_facing_string_says_escrow() -> None:
    offenders = [(str(p.relative_to(APP)), s) for p in COPY_MODULES for s in _strings(p) if WORD.search(s)]
    assert offenders == []


def test_no_run_type_copy_says_escrow() -> None:
    for run_type in registry.all_types():
        assert not [text for text in run_type.copy.all_text() if WORD.search(text)], run_type.key


def test_no_api_message_says_escrow() -> None:
    offenders = [(str(p.relative_to(APP)), s) for p in API_MODULES for s in _strings(p) if WORD.search(s)]
    assert offenders == []


def test_runs_only_in_allow_listed_headlines() -> None:
    offenders = [
        (str(p.relative_to(APP)), s) for p in [*COPY_MODULES, *API_MODULES] for s in runs_offenders(_strings(p))
    ]
    assert offenders == []
    for run_type in registry.all_types():
        assert runs_offenders(list(run_type.copy.all_text())) == [], run_type.key


def test_the_runs_scan_allows_headlines_and_ignores_identifiers() -> None:
    assert runs_offenders(["Your market runs, done for you.", "run_type", "Runns", "ok"]) == []
    assert runs_offenders(["My runs", "212 runs", "Same-day runs", "Start my market run"]) == [
        "My runs",
        "212 runs",
        "Same-day runs",
        "Start my market run",
    ]


def test_the_scan_catches_the_word(tmp_path: Path) -> None:
    sample = tmp_path / "copy.py"
    sample.write_text('"""Docstrings may say escrow."""\nTEXT = "Your money is in Escrow"\n')
    assert [s for s in _strings(sample) if WORD.search(s)] == ["Your money is in Escrow"]
