"""Architecture boundary rules, enforced as tests (docs/dev-workflow.md §5, docs/architecture.md §3)."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
MODULES = sorted(APP.rglob("*.py"))
SOURCES_DIR = APP / "sources"
PURE_CORE = ["engine.py", "metrics.py", "periods.py"]


def _id(path: Path) -> str:
    return path.relative_to(APP).as_posix()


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


@pytest.mark.parametrize("path", MODULES, ids=_id)
def test_only_agent_imports_pydantic_ai(path: Path) -> None:
    if _id(path) != "agent.py":
        assert not _uses(path, "pydantic_ai"), f"{_id(path)} must not import pydantic_ai (A1 boundary)"


@pytest.mark.parametrize("path", MODULES, ids=_id)
def test_only_sources_package_does_outbound_http(path: Path) -> None:
    if SOURCES_DIR in path.parents:
        return
    for package in ("httpx", "urllib.request", "requests", "aiohttp", "http.client"):
        assert not _uses(path, package), (
            f"{_id(path)} must not import {package} (HTTP boundary: app/sources/)"
        )


def test_sources_package_exists() -> None:
    assert (SOURCES_DIR / "__init__.py").exists()
    assert not (APP / "sources.py").exists(), "sources is a package (app/sources/), not a module"


@pytest.mark.parametrize("name", PURE_CORE)
def test_deterministic_core_is_pure(name: str) -> None:
    path = APP / name
    if not path.exists():
        pytest.skip(f"{name} not created yet")
    for forbidden in (
        "app.store",
        "app.agent",
        "app.main",
        "app.sources",
        "app.presentation",
        "sqlite3",
        "anyio",
        "fastapi",
        "pydantic_ai",
        "httpx",
    ):
        assert not _uses(path, forbidden), f"{name} must not import {forbidden}"


@pytest.mark.parametrize("name", ["loading.py", "alerts.py"])
def test_shared_loading_and_alerts_stay_below_the_agent(name: str) -> None:
    """D70: the alert check reuses the tools' source loading without the Pydantic AI layer."""
    path = APP / name
    for forbidden in ("app.agent", "app.main", "pydantic_ai"):
        assert not _uses(path, forbidden), f"{name} must not import {forbidden}"
