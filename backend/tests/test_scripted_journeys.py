"""M6 journeys through the HTTP API with the no-key scripted model (`MODEL_ID=function:scripted`), the FEMA
fixture transport and a temporary database. Also: no model request on app load, CSV export endpoint, the
partial/failed states, and the output validator rejecting incompatible components."""

from __future__ import annotations

import csv
import io
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import agent, store
from app.config import Settings
from app.contracts import Matrix
from app.main import create_app
from tests.fema_fixture import fema_handler, fema_transport
from tests.openmeteo_fixture import is_openmeteo, openmeteo_handler

GOLDEN = ["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]


@pytest.fixture
def scripted(tmp_path):
    log: list[httpx.Request] = []
    weather, fema = openmeteo_handler(), fema_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request)
        return weather(request) if is_openmeteo(request) else fema(request)

    settings = Settings(
        db_path=tmp_path / "app.db", model_id="function:scripted", today_override=date(2026, 12, 2)
    )
    with TestClient(create_app(settings, transport=httpx.MockTransport(handler))) as client:
        yield client, settings, log


def ask(client: TestClient, cid: str, text: str) -> dict:
    r = client.post(f"/api/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def new_conversation(client: TestClient) -> str:
    return client.post("/api/conversations", json={}).json()["id"]


def tool_events(view: dict) -> list[tuple[str, str]]:
    return [(e["name"], e["status"]) for e in view["trace"]["events"] if e["kind"] == "tool_call"]


def by_type(view: dict, type_: str) -> list[dict]:
    return [c for c in view["components"] if c["type"] == type_]


def test_app_load_makes_no_model_request(tmp_path, monkeypatch):
    """The welcome screen loads /api/health and /api/hubs only; neither may build or run a model."""

    def forbidden(*args, **kwargs):
        raise AssertionError("model touched on app load")

    monkeypatch.setattr(agent, "build_model", forbidden)
    monkeypatch.setattr(agent, "analyst_agent", forbidden)
    settings = Settings(db_path=tmp_path / "app.db", model_id="function:scripted")
    with TestClient(create_app(settings, transport=fema_transport())) as client:
        health = client.get("/api/health")
        hubs = client.get("/api/hubs")
    assert health.status_code == 200 and health.json()["model_id"] == "function:scripted"
    assert sorted(h["hub_id"] for h in hubs.json()) == sorted(GOLDEN)
    assert {h["census_region"] for h in hubs.json()} == {"Midwest", "South", "West"}


def test_j1_network_ranking_then_why_houston(scripted):
    client, settings, log = scripted
    cid = new_conversation(client)
    view = ask(client, cid, "Which distribution hubs are most at risk?")
    assert view["status"] == "complete"
    assert tool_events(view) == [("rank_hubs", "ok")]
    chart, table = by_type(view, "bar_chart")[0], by_type(view, "table")[0]
    assert [p["label"] for p in chart["series"][0]["points"]][0] == "Houston, TX"
    assert [r["hub_id"] for r in table["rows"]] == GOLDEN
    stored = Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, ["E1"])["E1"])
    key = stored.columns[0].key
    assert [p["cell"]["value"] for p in chart["series"][0]["points"]] == [
        r.cells[key].value for r in stored.rows
    ]
    assert view["suggestions"][0] == "Why is Houston ranked first?"
    assert view["sources"] and view["limitations"]
    assert "Houston" in view["answer_markdown"]

    why = ask(client, cid, "Why is Houston ranked first?")
    assert why["status"] == "complete"
    assert tool_events(why) == [("analyze_hub", "ok")]  # M2: the hazard breakdown of the hub
    breakdown = why["components"][0]
    assert breakdown["type"] == "breakdown" and {r["hub_id"] for r in breakdown["rows"]} == {"houston"}
    assert breakdown["rows"][0]["hazard"] == "IFLD"  # largest driver first
    assert "Houston" in why["answer_markdown"]
    assert len(log) == 1  # FEMA records cached: the breakdown needs no new source request


def test_j2_compare_then_change_view_without_tools(scripted):
    client, _, log = scripted
    cid = new_conversation(client)
    view = ask(client, cid, "Compare Miami and Houston in terms of hurricane and flood exposure.")
    assert view["status"] == "complete"
    assert [name for name, _ in tool_events(view)] == ["compare_hubs"]  # M2: one comparison, 3 hazards
    (chart,) = by_type(view, "bar_chart")
    values = {
        col["key"]: {r["hub_id"]: r["cells"][col["key"]]["value"] for r in chart["rows"]}
        for col in chart["columns"]
    }
    assert values["building_loss_rate:HRCN"]["miami"] > values["building_loss_rate:HRCN"]["houston"]
    assert values["building_loss_rate:IFLD"]["houston"] > values["building_loss_rate:IFLD"]["miami"]
    assert values["building_loss_rate:CFLD"]["miami"] > values["building_loss_rate:CFLD"]["houston"]
    requests_before = len(log)

    table = ask(client, cid, "Show this as a table instead")
    assert table["status"] == "complete"
    assert tool_events(table) == []  # presentation change: no tool call, no source request
    assert len(log) == requests_before
    assert [c["type"] for c in table["components"]] == ["table"]
    assert [c["evidence_id"] for c in table["components"]] == [chart["evidence_id"]]
    assert table["components"][0]["rows"] == chart["rows"]


def test_view_change_top_three_as_bar_chart(scripted):
    client, _, _ = scripted
    cid = new_conversation(client)
    ask(client, cid, "Where should we prioritize resilience investments?")
    view = ask(client, cid, "Show only the top three as a bar chart.")
    assert tool_events(view) == []
    chart = view["components"][0]
    assert chart["type"] == "bar_chart"
    assert [p["label"] for p in chart["series"][0]["points"]] == ["Houston, TX", "Miami, FL", "St. Louis, MO"]


def test_j3_denver_snowfall_last_year_then_2024_then_five_years(scripted):
    client, settings, _ = scripted
    cid = new_conversation(client)
    view = ask(client, cid, "What percentage of days in Denver last year had snowfall?")
    assert view["status"] == "complete"
    assert tool_events(view) == [("rank_hubs", "ok")]
    card = by_type(view, "metric_cards")[0]["cards"][0]
    assert card["hub_id"] == "denver" and card["label"].startswith("Snow")
    assert "snowfall_percentage" not in card["label"]  # D35: readable label, never the machine key
    assert abs(card["cell"]["value"] - 9.315068493150685) < 1e-9  # golden E03 (9.32%)
    assert card["cell"]["coverage"] == {"valid_days": 365, "expected_days": 365}
    assert {"MODELLED_WEATHER"} <= {lim["code"] for lim in view["limitations"]}
    assert any("Open-Meteo" in s["name"] for s in view["sources"])

    y2024 = ask(client, cid, "And 2024?")
    assert y2024["status"] == "complete" and tool_events(y2024) == [("rank_hubs", "ok")]
    assert "And in 2024?" not in y2024["suggestions"]  # never re-suggests the question just asked
    card24 = by_type(y2024, "metric_cards")[0]["cards"][0]
    assert card24["hub_id"] == "denver" and "2024" in card24["label"]
    stored = Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, ["E2"])["E2"])
    assert card24["cell"] == stored.rows[0].cells[stored.columns[0].key].model_dump(mode="json")

    # Yearly grouping needs compare_hubs (M2); until it exists the scripted model says so, without numbers.
    five = ask(client, cid, "Show the last five years")
    assert five["status"] == "complete"
    if five["components"]:
        assert by_type(five, "line_chart")
    else:
        assert "not available" in five["answer_markdown"]


def test_csv_export_matches_component_view(scripted):
    client, settings, _ = scripted
    cid = new_conversation(client)
    ask(client, cid, "Which distribution hubs are most at risk?")
    view = ask(client, cid, "Show only the top three as a table")
    component = view["components"][0]
    r = client.get(component["csv_url"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="E1.csv"' in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert text.startswith("# Evidence E1 (ranking)")
    assert "# Attribution: This product uses the Federal Emergency Management Agency" in text
    rows = list(csv.DictReader(io.StringIO("\n".join(x for x in text.splitlines() if not x.startswith("#")))))
    key = component["columns"][0]["key"]
    assert [x["hub_name"] for x in rows] == [x["hub_name"] for x in component["rows"]]
    assert [x["hub_id"] for x in component["rows"]] == GOLDEN[:3]
    assert [float(x["value"]) for x in rows] == [x["cells"][key]["value"] for x in component["rows"]]
    # other conversation, unknown evidence, mismatched or invalid view
    other = new_conversation(client)
    assert client.get(f"/api/conversations/{other}/evidence/E1.csv").status_code == 404
    assert client.get(f"/api/conversations/{cid}/evidence/E9.csv").status_code == 404
    bad = f"/api/conversations/{cid}/evidence/E1.csv?view="
    assert client.get(bad + "%7B%22evidence_id%22%3A%22E2%22%7D").status_code == 422
    assert client.get(bad + "not-json").status_code == 422
    assert client.get(f"/api/conversations/{cid}/evidence/E1.csv").status_code == 200  # whole matrix


def test_failed_and_partial_states(scripted):
    client, _, _ = scripted
    failed = ask(client, new_conversation(client), "[scripted-fail] Which hubs are most at risk?")
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "PROVIDER" and failed["error"]["retryable"] is True
    assert failed["components"] == [] and failed["answer_markdown"] is None

    partial = ask(client, new_conversation(client), "[scripted-partial] Which hubs are most at risk?")
    assert partial["status"] == "partial"
    assert partial["answer_markdown"] is None  # degraded: no LLM text
    assert [c["title"] for c in partial["components"]] == ["Partial result: Building-loss index"]
    assert [r["hub_id"] for r in partial["components"][0]["rows"]] == GOLDEN


def test_output_validator_rejects_incompatible_component(tmp_path):
    """line_chart on a ranking is rejected with a corrective message, then repaired to a bar_chart."""
    attempts: list[str] = []

    def fn(messages: list, info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            return ModelResponse(
                parts=[ToolCallPart("rank_hubs", {"metric": {"metric_id": "aggregate_building_loss_rate"}})]
            )
        type_ = "line_chart" if not attempts else "bar_chart"
        attempts.append(type_)
        answer = {"answer": "x", "evidence_ids": ["E1"], "components": [{"type": type_, "evidence_id": "E1"}]}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, answer)])

    settings = Settings(db_path=tmp_path / "app.db")
    with TestClient(create_app(settings, model=FunctionModel(fn), transport=fema_transport())) as client:
        view = ask(client, new_conversation(client), "rank")
    assert attempts == ["line_chart", "bar_chart"]
    repair = [e for e in view["trace"]["events"] if e["kind"] == "output_repair"]
    assert repair and "line_chart needs a time_series" in repair[0]["detail"]
    assert view["status"] == "complete" and view["components"][0]["type"] == "bar_chart"


def test_help_answer_for_unknown_question(scripted):
    client, _, _ = scripted
    view = ask(client, new_conversation(client), "Hello there")
    assert view["status"] == "complete" and view["components"] == []
    assert len(view["suggestions"]) == 3


def test_j4_threshold_filter_ranks_qualifying_hubs_and_names_the_excluded(scripted):
    """J4 / E15 through the scripted model: rank_hubs with a freezing-days filter (2025), exclusions named."""
    client, _, _ = scripted
    cid = new_conversation(client)
    ask(client, cid, "Which distribution hubs are most at risk?")
    view = ask(client, cid, "Which of them had more than 30 freezing days last year?")
    assert view["status"] == "complete"
    assert tool_events(view) == [("rank_hubs", "ok")]
    table = by_type(view, "table")[0]
    assert [r["hub_id"] for r in table["rows"]] == ["st_louis", "denver", "chicago", "minneapolis", "detroit"]
    excluded = {e["hub_id"]: e["reason"] for e in table["excluded"]}
    assert set(excluded) == {"dallas", "houston", "miami"}
    assert "29" in excluded["dallas"]
    assert "Only hubs that meet the threshold are ranked" in view["answer_markdown"]


def test_starter_comparison_without_hazard_words_completes(scripted):
    """Regression (found by the M8 browser suite): compare_hubs on the aggregate index returns a per-column
    `dominant` context (column -> hub -> hazard); the scripted model must read it instead of failing."""
    client, _, _ = scripted
    view = ask(client, new_conversation(client), "Compare Miami and Houston")
    assert view["status"] == "complete", view["error"]
    assert tool_events(view) == [("compare_hubs", "ok")]
    assert [c["type"] for c in view["components"]] == ["bar_chart"]


def test_d50_breakdown_component_shows_the_context_ranks_and_shares(scripted):
    """D50 / QA-16: the breakdown component carries the hub's index rank and each hazard's share and rank,
    exactly as stored in the analyze_hub evidence context."""
    client, settings, _ = scripted
    cid = new_conversation(client)
    ask(client, cid, "Which distribution hubs are most at risk?")
    view = ask(client, cid, "Why is Houston ranked first?")
    (component,) = [c for c in view["components"] if c["matrix_kind"] == "hub_breakdown"][:1]
    stored = Matrix.model_validate_json(
        store.get_evidence(settings.db_path, cid, [component["evidence_id"]])[component["evidence_id"]]
    )
    ctx = stored.context
    b = component["breakdown"]
    assert b["hub_id"] == "houston" == ctx.hub_id
    assert b["index_rank"] == ctx.index_rank.model_dump(mode="json") and b["index_rank"]["rank"] == 1
    assert b["index"]["value"] == ctx.index.value
    for hazard, share in ctx.shares.items():
        assert b["hazards"][hazard.value]["share"] == share
    for hazard, rank in ctx.hazard_ranks.items():
        assert b["hazards"][hazard.value]["rank"] == rank.model_dump(mode="json")
