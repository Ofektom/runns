"""CLAUDE.md rule 14: "escrow" is an internal word. No customer- or agent-facing copy
(chat templates, SMS, payment messages, run-type copy) may use it."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from app.runtypes import registry

APP = Path(__file__).resolve().parents[1] / "app"
COPY_MODULES = [
    APP / "conversation" / "templates.py",
    APP / "customers" / "sms.py",
    APP / "payments" / "base.py",
    *sorted((APP / "runtypes").glob("*/copy.py")),
]
WORD = re.compile(r"escrow", re.IGNORECASE)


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


def test_the_scan_catches_the_word(tmp_path: Path) -> None:
    sample = tmp_path / "copy.py"
    sample.write_text('"""Docstrings may say escrow."""\nTEXT = "Your money is in Escrow"\n')
    assert [s for s in _strings(sample) if WORD.search(s)] == ["Your money is in Escrow"]
