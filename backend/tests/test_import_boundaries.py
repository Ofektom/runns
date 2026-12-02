"""Import boundaries (spec §3.1, CLAUDE.md rule 7), checked by scanning the AST of `app/`.

- The core packages never import a concrete run type, only `app.runtypes.base` and `.registry`.
- Nothing outside `app/channels/whatsapp/` imports it, except `app/main.py` (mounts the router)
  and `app/jobs/` (registers its jobs).
- Run types never import any channel.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
CORE = ("orders", "pricing", "conversation", "channels", "payments", "customers", "catalog", "ledger", "escrow")
RUNTYPE_SHARED = {"app.runtypes", "app.runtypes.base", "app.runtypes.registry"}


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _modules() -> list[tuple[str, set[str]]]:
    return [(str(p.relative_to(APP)), _imports(p)) for p in sorted(APP.rglob("*.py"))]


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def _concrete_runtype(name: str) -> bool:
    return _within(name, "app.runtypes") and not any(
        name == shared or (shared != "app.runtypes" and _within(name, shared)) for shared in RUNTYPE_SHARED
    )


def test_core_never_imports_a_concrete_run_type() -> None:
    offenders = [
        (rel, name)
        for rel, names in _modules()
        if rel.split("/")[0] in CORE
        for name in names
        if _concrete_runtype(name)
    ]
    assert offenders == []


def test_only_main_and_jobs_import_the_whatsapp_channel() -> None:
    allowed = ("channels/whatsapp/", "main.py", "jobs/")
    offenders = [
        (rel, name)
        for rel, names in _modules()
        if not rel.startswith(allowed)
        for name in names
        if _within(name, "app.channels.whatsapp")
    ]
    assert offenders == []


def test_run_types_never_import_a_channel() -> None:
    offenders = [
        (rel, name)
        for rel, names in _modules()
        if rel.startswith("runtypes/")
        for name in names
        if _within(name, "app.channels")
    ]
    assert offenders == []


def test_the_scan_sees_a_violation() -> None:
    """Guard against a scan that silently matches nothing."""
    tree = "from app.runtypes.market.quote import build_quote\nimport app.channels.whatsapp.client\n"
    names = set()
    for node in ast.walk(ast.parse(tree)):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    assert any(_concrete_runtype(n) for n in names)
    assert any(_within(n, "app.channels.whatsapp") for n in names)
    assert not _concrete_runtype("app.runtypes.base")
    assert not _concrete_runtype("app.runtypes.registry")
    assert not _concrete_runtype("app.runtypes")
