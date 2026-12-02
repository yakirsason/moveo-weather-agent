"""Architecture boundary rules, enforced as tests (docs/dev-workflow.md §5)."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
MODULES = sorted(APP.glob("*.py"))


def imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _uses(path: Path, package: str) -> bool:
    return any(m == package or m.startswith(package + ".") for m in imported_modules(path))


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_only_agent_imports_pydantic_ai(path: Path) -> None:
    if path.name != "agent.py":
        assert not _uses(path, "pydantic_ai"), f"{path.name} must not import pydantic_ai (A1 boundary)"


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_only_sources_does_outbound_http(path: Path) -> None:
    if path.name != "sources.py":
        for package in ("httpx", "urllib.request", "requests", "aiohttp"):
            assert not _uses(path, package), f"{path.name} must not import {package} (HTTP boundary)"


@pytest.mark.parametrize("name", ["engine.py", "metrics.py"])
def test_deterministic_core_is_pure(name: str) -> None:
    path = APP / name
    if not path.exists():
        pytest.skip(f"{name} not created yet")
    for forbidden in ("app.store", "app.agent", "app.main", "app.sources"):
        assert not _uses(path, forbidden), f"{name} must not import {forbidden}"
