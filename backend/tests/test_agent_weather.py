"""Weather through the agent and HTTP API, offline (FunctionModel + recorded Open-Meteo/FEMA fixtures):
'last year' resolves to 2025 under the eval clock, the follow-up 'and 2024?' to 2024, a 1930 request is
corrected via ModelRetry without any source request, and identical weather requests reuse evidence."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.function import AgentInfo

from app import store
from app.config import Settings
from app.contracts import Matrix
from app.main import create_app
from tests.fema_fixture import fema_handler
from tests.openmeteo_fixture import is_openmeteo, openmeteo_handler
from tests.test_api import ask, call, final, model_from, new_conversation

LAST_YEAR = {"relative": "last_calendar_year"}
DENVER = {"hub_ids": ["denver"]}


def snow_pct(period: dict) -> dict:
    return {"metric": {"metric_id": "snowfall_percentage", "period": period}, "hubs": DENVER}


def analyst(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    if "last year" in prompt:
        if not returned:
            return call("rank_hubs", snow_pct(LAST_YEAR))
        return final(
            info, "Modelled (ERA5): 9.32% of days in 2025.", ["E1"], [{"type": "table", "evidence_id": "E1"}]
        )
    if "2024" in prompt:
        if not returned:
            return call("rank_hubs", snow_pct({"start": "2024-01-01", "end": "2024-12-31"}))
        return final(info, "2024 for Denver.", ["E2"], [{"type": "table", "evidence_id": "E2"}])
    if "1930" in prompt:
        if not returned:  # a ModelRetry comes back as the tool's return part
            return call(
                "rank_hubs",
                {
                    "metric": {
                        "metric_id": "snowfall_days",
                        "period": {"start": "1930-01-01", "end": "1930-12-31"},
                    },
                    "hubs": DENVER,
                },
            )
        return final(info, "ERA5 data starts in 1940, so 1930 is not available.", [])
    if "no period" in prompt:
        if not returned:  # a ModelRetry comes back as the tool's return part
            return call("rank_hubs", {"metric": {"metric_id": "freezing_days"}})
        return final(info, "x", [])
    raise AssertionError(prompt)


@pytest.fixture
def env(tmp_path):
    log: list[httpx.Request] = []
    weather_handler = openmeteo_handler()
    fema = fema_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request)
        return weather_handler(request) if is_openmeteo(request) else fema(request)

    settings = Settings(db_path=tmp_path / "app.db", today_override=date(2026, 12, 2))
    app = create_app(settings, model=model_from(analyst), transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        yield client, settings, log


def evidence(settings: Settings, cid: str, eid: str) -> Matrix:
    return Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, [eid])[eid])


def test_last_year_then_2024_follow_up(env):
    client, settings, log = env
    cid = new_conversation(client)
    view = ask(client, cid, "What percentage of days in Denver last year had snowfall?")
    assert view["status"] == "complete", view
    e1 = evidence(settings, cid, "E1")
    col = e1.columns[0]
    assert col.key == "snowfall_percentage:2025"
    assert (col.period.start, col.period.end) == (date(2025, 1, 1), date(2025, 12, 31))
    cell = e1.rows[0].cells[col.key]
    assert cell.value == pytest.approx(34 / 365 * 100) and round(cell.value, 2) == 9.32
    assert (cell.coverage.valid_days, cell.coverage.expected_days) == (365, 365)
    table = view["components"][0]
    assert table["rows"][0]["cells"][col.key]["value"] == cell.value  # the UI shows the stored evidence
    assert view["sources"][0]["dataset_version"] == "ERA5" and "Open-Meteo" in view["sources"][0]["name"]
    assert "MODELLED_WEATHER" in {lim["code"] for lim in view["limitations"]}
    assert len(log) == 1 and log[0].url.params["models"] == "era5"

    view = ask(client, cid, "And in 2024?")
    assert view["status"] == "complete", view
    e2 = evidence(settings, cid, "E2")
    assert e2.columns[0].key == "snowfall_percentage:2024"
    assert e2.columns[0].period.start == date(2024, 1, 1) and e2.columns[0].period.end == date(2024, 12, 31)
    assert e2.rows[0].cells["snowfall_percentage:2024"].coverage.expected_days == 366
    assert len(log) == 2

    again = ask(client, cid, "What percentage of days in Denver last year had snowfall?")
    assert [e["status"] for e in again["trace"]["events"] if e["kind"] == "tool_call"] == ["reused"]
    assert len(log) == 2


def test_1930_request_is_corrected_without_numbers_or_source_requests(env):
    client, settings, log = env
    cid = new_conversation(client)
    view = ask(client, cid, "How many snow days did Denver have in 1930?")
    assert view["status"] == "complete", view
    rejected = [e for e in view["trace"]["events"] if e["kind"] == "tool_call" and e["status"] == "rejected"]
    assert len(rejected) == 1 and "1940-01-01" in rejected[0]["detail"]
    assert view["components"] == [] and log == []
    assert store.run_evidence_ids(settings.db_path, view["run_id"]) == []


def test_weather_metric_without_period_is_corrected(env):
    client, _, log = env
    cid = new_conversation(client)
    view = ask(client, cid, "freezing days, no period")
    rejected = [e for e in view["trace"]["events"] if e["kind"] == "tool_call" and e["status"] == "rejected"]
    assert len(rejected) == 1 and "needs a 'period'" in rejected[0]["detail"]
    assert log == []
