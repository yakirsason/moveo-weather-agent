"""M2/M3 integration through the HTTP API, offline (scripted FunctionModel, recorded FEMA + Open-Meteo
fixtures, TODAY_OVERRIDE=2026-12-02): E15 weather filter, E16 rank-then-history, mixed FEMA + weather and
multi-period comparisons, group_by rules, filter-aware reuse, D32 period from context / clarification, D33
clipping, and the D36 regression (a rank derived from a comparison table is rejected and corrected)."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo

from app import store
from app.config import Settings
from app.contracts import Matrix, MatrixKind, TimeSeriesContext
from app.main import create_app
from tests.fema_fixture import fema_handler
from tests.openmeteo_fixture import (
    RECORDED,
    body,
    hub_for,
    is_openmeteo,
    openmeteo_handler,
    requested_range,
    synthetic_body,
)
from tests.test_agent_fema import Step, answer, call, events, retry_texts, scripted
from tests.test_fema_analytics import CASES

LAST_YEAR = {"relative": "last_calendar_year"}
FIVE_YEARS = {"relative": "last_n_years", "n": 5}
FREEZING_GT_30 = {"metric": {"metric_id": "freezing_days", "period": LAST_YEAR}, "op": "gt", "value": 30}
AGG = {"metric_id": "aggregate_building_loss_rate"}


def composed_body(request: httpx.Request) -> dict:
    """Recorded fixtures for 2021-2025 requests (stitched from the 2021-2024 and 2025 recordings); synthetic
    data with ERA5-delay nulls for anything else (e.g. 2026)."""
    hub = hub_for(request)
    start, end = requested_range(request)
    pieces = [(s, e) for (h, s, e) in RECORDED if h == hub and start <= s and e <= end]
    if pieces and min(s for s, _ in pieces) == start and max(e for _, e in pieces) == end:
        bodies = [body(hub, s, e) for s, e in sorted(pieces)]
        merged = json.loads(json.dumps(bodies[0]))
        for extra in bodies[1:]:
            for key, values in extra["daily"].items():
                merged["daily"][key].extend(values)
        return merged
    return synthetic_body(request, null_from=date(2026, 11, 27))


@pytest.fixture
def run(tmp_path):
    clients = []

    def _run(script: dict[str, list[Step]], *prompts: str, seen: list | None = None):
        log: list[httpx.Request] = []
        weather = openmeteo_handler(fallback=composed_body)
        fema = fema_handler()

        def handler(request: httpx.Request) -> httpx.Response:
            log.append(request)
            return weather(request) if is_openmeteo(request) else fema(request)

        settings = Settings(db_path=tmp_path / f"app{len(clients)}.db", today_override=date(2026, 12, 2))
        client = TestClient(
            create_app(settings, model=scripted(script, seen), transport=httpx.MockTransport(handler))
        )
        client.__enter__()
        clients.append(client)
        cid = client.post("/api/conversations", json={}).json()["id"]
        views = []
        for prompt in prompts:
            r = client.post(f"/api/conversations/{cid}/messages", json={"text": prompt})
            assert r.status_code == 200, r.text
            views.append(r.json())
        return views, settings, cid, log

    yield _run
    for c in clients:
        c.__exit__(None, None, None)


def evidence(settings: Settings, cid: str, eid: str) -> Matrix:
    return Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, [eid])[eid])


# --------------------------------------------------------------------------- E15 and E16


def test_e15_weather_threshold_filter_ranked_by_fema_index(run):
    q = CASES["E15"]["prompt"]
    args = {"metric": AGG, "hubs": {"filters": [FREEZING_GT_30]}}
    text = "St. Louis ranks first among the hubs with more than 30 freezing days; Dallas (29) is excluded."
    (view,), settings, cid, _ = run(
        {q: [call("rank_hubs", args), answer(text, ["E1"], [{"type": "table", "evidence_id": "E1"}])]}, q
    )
    assert view["status"] == "complete", view
    expect = CASES["E15"]["expect"]
    table = view["components"][0]
    assert [r["hub_id"] for r in table["rows"]] == expect["ordered_hubs"]
    assert {e["hub_id"]: e["reason"] for e in table["excluded"]} == {
        e["hub_id"]: e["reason"] for e in expect["excluded"]
    }
    assert {"FEMA National Risk Index (Counties)", "Open-Meteo Historical Weather API (ERA5)"} >= {
        s["name"] for s in view["sources"]
    } or len(view["sources"]) == 2
    e1 = evidence(settings, cid, "E1")
    assert e1.columns[1].key == "freezing_days:2025" and e1.columns[1].label == "Freezing days — 2025"


def test_e16_rank_top_three_then_yearly_snowfall_history(run):
    q = CASES["E16"]["prompt"]
    top3 = ["houston", "miami", "st_louis"]
    history = {
        "hubs": {"hub_ids": top3},
        "metrics": [{"metric_id": "total_snowfall", "period": FIVE_YEARS}],
        "group_by": "year",
    }
    script = {
        q: [
            call("rank_hubs", {"metric": AGG, "limit": 3}),
            call("compare_hubs", history),
            answer(
                "Houston, Miami and St. Louis: yearly snowfall 2021-2025 (descriptive).",
                ["E1", "E2"],
                [{"type": "table", "evidence_id": "E1"}, {"type": "table", "evidence_id": "E2"}],
            ),
        ]
    }
    (view,), settings, cid, log = run(script, q)
    assert view["status"] == "complete", view
    e2 = evidence(settings, cid, "E2")
    spec = CASES["E16"]["expect"]["evidence"][0]
    assert e2.kind == MatrixKind.TIME_SERIES and isinstance(e2.context, TimeSeriesContext)
    assert e2.context.period_labels == spec["period_labels"] and len(e2.rows) == spec["row_count"]
    assert {r.hub_id for r in e2.rows} == set(spec["hub_ids"]) and e2.columns[0].group_by == "year"
    assert (str(e2.columns[0].period.start), str(e2.columns[0].period.end)) == ("2021-01-01", "2025-12-31")
    assert "DESCRIPTIVE_NOT_TREND" in {lim["code"] for lim in view["limitations"]}
    assert sum(1 for r in log if is_openmeteo(r)) == 3  # one request per hub for 2021-2025


# --------------------------------------------------------------------------- comparisons


def test_mixed_fema_and_weather_multi_period_comparison(run):
    args = {
        "hubs": {"hub_ids": ["denver", "minneapolis"]},
        "metrics": [
            AGG,
            {"metric_id": "snowfall_percentage", "period": LAST_YEAR},
            {"metric_id": "snowfall_days", "period": LAST_YEAR},
            {"metric_id": "freezing_days", "period": LAST_YEAR},
        ],
    }
    text = (
        "Minneapolis had 52 snow days in 2025 versus Denver's 34; Denver has the higher building-loss index."
    )
    (view,), settings, cid, _ = run({"q": [call("compare_hubs", args), answer(text, ["E1"])]}, "q")
    assert view["status"] == "complete", view
    e1 = evidence(settings, cid, "E1")
    assert [c.key for c in e1.columns] == [
        "aggregate_building_loss_rate",
        "snowfall_percentage:2025",
        "snowfall_days:2025",
        "freezing_days:2025",
    ]
    assert e1.context.highest["snowfall_days:2025"] == ["minneapolis"]
    assert e1.context.highest["aggregate_building_loss_rate"] == ["denver"]
    assert len(view["sources"]) == 2


@pytest.mark.parametrize(
    ("metrics_", "group_by", "expected"),
    [
        (
            [AGG, {"metric_id": "total_snowfall", "period": FIVE_YEARS}],
            "year",
            "FEMA NRI metrics are release-based",
        ),
        (
            [
                {"metric_id": "total_snowfall", "period": FIVE_YEARS},
                {"metric_id": "snowfall_days", "period": LAST_YEAR},
            ],
            "year",
            "one period shared by all metrics",
        ),
        (
            [{"metric_id": "total_snowfall", "period": {"relative": "last_n_years", "n": 6}}],
            "month",
            "maximum is 60 months",
        ),
    ],
)
def test_group_by_rules_are_corrective_retries(run, metrics_, group_by, expected):
    bad = {"hubs": {"hub_ids": ["denver"]}, "metrics": metrics_, "group_by": group_by}
    good = {"hubs": {"hub_ids": ["denver"]}, "metrics": [{"metric_id": "snowfall_days", "period": LAST_YEAR}]}
    (view,), *_ = run(
        {"q": [call("compare_hubs", bad), call("compare_hubs", good), answer("ok", ["E1"])]}, "q"
    )
    assert view["status"] == "complete"
    assert events(view) == [("compare_hubs", "rejected"), ("compare_hubs", "ok")]
    assert expected in next(e for e in view["trace"]["events"] if e["status"] == "rejected")["detail"]


def test_weather_filters_reuse_only_identical_requests(run):
    def ranked(value: float, period: dict) -> dict:
        flt = {"metric": {"metric_id": "freezing_days", "period": period}, "op": "gt", "value": value}
        return {"metric": AGG, "hubs": {"filters": [flt]}}

    script = {
        "a": [call("rank_hubs", ranked(30, LAST_YEAR)), answer("a", ["E1"])],
        "b": [call("rank_hubs", ranked(100, LAST_YEAR)), answer("b", ["E2"])],
        "c": [
            call("rank_hubs", ranked(30, {"start": "2025-01-01", "end": "2025-06-30"})),
            answer("c", ["E3"]),
        ],
        "d": [call("rank_hubs", ranked(30, LAST_YEAR)), answer("d", ["E1"])],
    }
    views, settings, cid, _ = run(script, "a", "b", "c", "d")
    assert [events(v) for v in views] == [[("rank_hubs", "ok")]] * 3 + [[("rank_hubs", "reused")]]
    assert len(evidence(settings, cid, "E1").rows) == 5 and len(evidence(settings, cid, "E2").rows) == 4


# --------------------------------------------------------------------------- D32 period from context / ask


def test_d32_follow_up_keeps_the_established_period(run):
    seen: list[ModelMessage] = []
    first = {
        "metric": {"metric_id": "snowfall_percentage", "period": LAST_YEAR},
        "hubs": {"hub_ids": ["denver"]},
    }
    follow = {**first, "hubs": {"hub_ids": ["minneapolis"]}}
    script = {
        "Denver snow share last year?": [
            call("rank_hubs", first),
            answer("Denver: 9.32% of days (ERA5).", ["E1"]),
        ],
        "And Minneapolis?": [
            call("rank_hubs", follow),
            answer("Minneapolis: 14.25% of days in 2025.", ["E2"]),
        ],
    }
    views, settings, cid, _ = run(script, "Denver snow share last year?", "And Minneapolis?", seen=seen)
    assert [v["status"] for v in views] == ["complete", "complete"], views
    instructions = next(m.instructions for m in seen if isinstance(m, ModelRequest) and m.instructions)
    assert "snowfall_percentage:2025" in instructions  # the established period is in the evidence index
    assert "Every weather analysis needs a period" in instructions
    assert evidence(settings, cid, "E2").columns[0].key == "snowfall_percentage:2025"


def test_d32_ambiguous_period_gets_a_question_not_numbers(run):
    q = "How many snow days did Chicago have?"
    ask = "Which period do you mean: last calendar year, the last five complete years, or this year so far?"
    (view,), settings, _, log = run({q: [answer(ask, [])]}, q)
    assert view["status"] == "complete" and view["components"] == [] and log == []
    assert store.run_evidence_ids(settings.db_path, view["run_id"]) == []


# --------------------------------------------------------------------------- D33 clipping


def test_d33_clipped_period_is_disclosed_and_kept_in_metadata(run):
    args = {
        "metric": {"metric_id": "freezing_days", "period": {"start": "2026-01-01", "end": "2026-12-31"}},
        "hubs": {"hub_ids": ["denver"]},
    }
    (view,), settings, cid, _ = run(
        {"q": [call("rank_hubs", args), answer("Partial 2026 data.", ["E1"])]}, "q"
    )
    col = evidence(settings, cid, "E1").columns[0]
    assert (str(col.period.end), str(col.requested_period.end)) == ("2026-12-01", "2026-12-31")
    codes = {lim["code"] for lim in view["limitations"]}
    assert {"PERIOD_CLIPPED", "PARTIAL_COVERAGE"} <= codes
    tool = next(e for e in view["trace"]["events"] if e["kind"] == "tool_call")
    assert "clipped" in tool["detail"]


# --------------------------------------------------------------------------- D36 regression


def test_d36_rank_derived_from_a_comparison_is_rejected_then_grounded(run):
    """The live M2 failure: from a frequency comparison (no ranks), the model claimed Dallas was '3rd of 8'
    for inland-flooding frequency. The validator rejects it; the model then computes the rank (rank_hubs)."""
    q = "Why is the Dallas hub's weather disruption risk high?"
    freq = {"hubs": {}, "metrics": [{"metric_id": "hazard_frequency", "hazard": h} for h in ("IFLD", "HAIL")]}
    claim = "Dallas averages 4.6071 event-days/yr of inland flooding, 3rd of 8 hubs."
    corrections: list[str] = []

    def fix(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        corrections.extend(retry_texts(msgs))
        return ModelResponse(
            parts=[ToolCallPart("rank_hubs", {"metric": {"metric_id": "hazard_frequency", "hazard": "IFLD"}})]
        )

    script = {q: [call("compare_hubs", freq), answer(claim, ["E1"]), fix, answer(claim, ["E1", "E2"])]}
    (view,), settings, cid, _ = run(script, q)
    assert view["status"] == "complete", view
    repairs = [
        e for e in view["trace"]["events"] if (e["kind"], e["status"]) == ("output_repair", "rejected")
    ]
    assert len(repairs) == 1 and "3rd of 8" in repairs[0]["detail"]
    assert any("3rd of 8" in c and "rank_hubs" in c for c in corrections)
    ranked = evidence(settings, cid, "E2")
    assert next(r.rank for r in ranked.rows if r.hub_id == "dallas") == 3  # now computed, not derived


def test_d33_clipped_period_in_a_grouped_history(run):
    args = {
        "hubs": {"hub_ids": ["denver"]},
        "metrics": [{"metric_id": "freezing_days", "period": {"start": "2026-01-01", "end": "2026-12-31"}}],
        "group_by": "month",
    }
    (view,), settings, cid, _ = run(
        {"q": [call("compare_hubs", args), answer("Monthly 2026 so far.", ["E1"])]}, "q"
    )
    e1 = evidence(settings, cid, "E1")
    assert (
        str(e1.columns[0].requested_period.end) == "2026-12-31" and e1.context.period_labels[-1] == "Dec 2026"
    )
    assert "PERIOD_CLIPPED" in {lim["code"] for lim in view["limitations"]}
