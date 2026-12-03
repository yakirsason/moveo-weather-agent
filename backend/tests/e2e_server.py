"""Deterministic backend for the browser E2E suite (D28; frontend/playwright.config.ts starts it).

    python -m tests.e2e_server --port 8040      (from backend/)

The real FastAPI app with:
- the scripted model (`function:scripted`, no API key, $0);
- a fresh temporary SQLite database per start (deleted on exit);
- `TODAY_OVERRIDE=2026-12-02` (the clock of the golden values);
- an httpx MockTransport that replays the recorded fixtures, so no request leaves the machine:
  FEMA NRI (the 8 seed hubs + Shelby County, TN), Open-Meteo Geocoding and Census (Memphis onboarding), and
  the Open-Meteo ERA5 archive. Archive days covered by a recording (`tests/fixtures/openmeteo/`: all hubs
  2025, Denver 2024, Houston/Miami/St. Louis 2021-2024) are served from it; any other day (e.g. Denver
  2021-2023, or a newly added hub) gets M3's clearly synthetic series (`openmeteo_fixture.synthetic_body`).
  Specs assert only values that come from recordings. Any other host fails loudly.
- [M12, D74 U21] a question containing `[slow]` holds every model response for SLOW_S seconds (an async
  wait, so the server keeps answering), so the live-progress journey can watch the steps arrive.

Never imported by the app; test-only (it lives in tests/ and is not collected by pytest).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from datetime import date
from functools import cache
from pathlib import Path

import httpx
import uvicorn
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agent import scripted_model
from app.config import Settings
from app.hubs import load_registry
from app.main import create_app
from tests import geocoding_fixture
from tests.openmeteo_fixture import FIXTURES, RECORDED, requested_range, synthetic_body

TODAY = date(2026, 12, 2)
SEED_HUBS = {(h.lat, h.lon): h.hub_id for h in load_registry().list_active()}


@cache
def _recorded_days(hub_id: str) -> tuple[dict[str, dict[str, float | None]], dict[str, object]]:
    """date -> {variable: value} over every recording of the hub, plus the grid fields of a recording."""
    days: dict[str, dict[str, float | None]] = {}
    grid: dict[str, object] = {}
    for (hub, _, _), name in RECORDED.items():
        if hub != hub_id:
            continue
        body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        daily = body["daily"]
        for i, day in enumerate(daily["time"]):
            days[day] = {k: v[i] for k, v in daily.items() if k != "time"}
        grid = {k: body[k] for k in ("latitude", "longitude", "elevation")}
    return days, grid


def archive_body(request: httpx.Request) -> dict:
    """Recorded values where they exist, the synthetic series elsewhere (see the module docstring)."""
    body = synthetic_body(request)
    lat, lon = float(request.url.params["latitude"]), float(request.url.params["longitude"])
    hub_id = SEED_HUBS.get((lat, lon))
    if hub_id is None:
        return body
    recorded, grid = _recorded_days(hub_id)
    daily = body["daily"]
    hits = 0
    for i, day in enumerate(daily["time"]):
        values = recorded.get(day)
        if values is None:
            continue
        hits += 1
        for variable, value in values.items():
            daily[variable][i] = value
    if hits:
        body.update(grid)
    start, end = requested_range(request)
    print(f"[e2e] archive {hub_id} {start}..{end}: {hits}/{len(daily['time'])} recorded days", flush=True)
    return body


# FEMA (seed hubs + Shelby County), Open-Meteo Geocoding and Census; unknown hosts raise.
_recorded_sources = geocoding_fixture.handler()


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "archive-api.open-meteo.com":
        return httpx.Response(200, json=archive_body(request))
    return _recorded_sources(request)


SLOW_MARKER = "[slow]"
SLOW_S = 1.5


def _prompt(messages: list[ModelMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, ModelRequest):
            for part in message.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    return part.content
    return ""


def slow_scripted_model() -> FunctionModel:
    """The scripted model; a `[slow]` question waits SLOW_S seconds before each response (not streamed)."""
    inner = scripted_model()

    async def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if SLOW_MARKER in _prompt(messages):
            await asyncio.sleep(SLOW_S)
        return inner.function(messages, info)

    return FunctionModel(respond, model_name="scripted")


def build_app(db_dir: Path):
    settings = Settings(
        model_id="function:scripted",
        db_path=db_dir / "e2e.db",
        today_override=TODAY,
        source_max_retries=0,
    )
    return create_app(settings, model=slow_scripted_model(), transport=httpx.MockTransport(handler))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8040)
    args = parser.parse_args(argv)
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    db_dir = Path(tempfile.mkdtemp(prefix="weather-e2e-"))
    print(f"[e2e] scripted model, TODAY_OVERRIDE={TODAY}, database {db_dir}", flush=True)
    try:
        uvicorn.run(build_app(db_dir), host=args.host, port=args.port, log_level="warning")
    finally:
        shutil.rmtree(db_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
