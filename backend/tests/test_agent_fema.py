"""M2 tools end to end through the HTTP API, offline: scripted FunctionModel, FEMA MockTransport fixture,
temporary SQLite. Covers compare_hubs, analyze_hub, get_metrics, rank_hubs filters / limit / order, and
corrective retries for invalid arguments (the model sees the correction and recovers)."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import store
from app.config import Settings
from app.contracts import AgentAnswer, HubBreakdownContext, Matrix, MatrixKind
from app.main import create_app
from tests.fema_fixture import fema_transport

Step = Callable[[AgentInfo, list[ModelMessage]], ModelResponse]
MIAMI_HOUSTON = {
    "hubs": {"hub_ids": ["miami", "houston"]},
    "metrics": [{"metric_id": "building_loss_rate", "hazard": h} for h in ("HRCN", "IFLD", "CFLD")],
}


def call(name: str, args: dict) -> Step:
    return lambda info, msgs: ModelResponse(parts=[ToolCallPart(name, args)])


def answer(text: str, ids: list[str], components: list[dict] | None = None) -> Step:
    def step(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        out = {"answer": text, "evidence_ids": ids, "components": components or []}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, out)])

    return step


def scripted(script: dict[str, list[Step]], seen: list[ModelMessage] | None = None) -> FunctionModel:
    """Each prompt has a list of steps; step n answers the n-th model request since that prompt."""

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        idx = max(
            i
            for i, m in enumerate(messages)
            if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
        )
        prompt = next(p.content for p in messages[idx].parts if isinstance(p, UserPromptPart))
        turn = messages[idx:]
        if seen is not None:
            seen[:] = turn
        n = sum(1 for m in turn if isinstance(m, ModelResponse))
        return script[prompt][n](info, turn)

    return FunctionModel(fn)


def retry_texts(messages: list[ModelMessage]) -> list[str]:
    """Corrections sent back to the model (Pydantic AI 2.x: a ToolReturnPart with `retry` set; older
    versions: RetryPromptPart)."""
    texts = []
    for m in messages:
        if not isinstance(m, ModelRequest):
            continue
        for p in m.parts:
            if isinstance(p, RetryPromptPart):
                texts.append(p.model_response())
            elif isinstance(p, ToolReturnPart) and p.retry is not None:
                texts.append(str(p.content))
    return texts


def tool_returns(messages: list[ModelMessage], name: str) -> list:
    return [
        p.content
        for m in messages
        if isinstance(m, ModelRequest)
        for p in m.parts
        if isinstance(p, ToolReturnPart) and p.tool_name == name
    ]


@pytest.fixture
def run(tmp_path):
    """run(script, *prompts) -> (last RunView, settings, conversation id, FEMA request log, last turn)."""
    clients = []

    def _run(script: dict[str, list[Step]], *prompts: str):
        log: list[httpx.Request] = []
        seen: list[ModelMessage] = []
        settings = Settings(db_path=tmp_path / f"app{len(clients)}.db")
        client = TestClient(create_app(settings, model=scripted(script, seen), transport=fema_transport(log)))
        client.__enter__()
        clients.append(client)
        cid = client.post("/api/conversations", json={}).json()["id"]
        view = None
        for prompt in prompts:
            r = client.post(f"/api/conversations/{cid}/messages", json={"text": prompt})
            assert r.status_code == 200, r.text
            view = r.json()
        return view, settings, cid, log, seen

    yield _run
    for c in clients:
        c.__exit__(None, None, None)


def events(view: dict, kind: str = "tool_call") -> list[tuple[str, str]]:
    return [(e["name"], e["status"]) for e in view["trace"]["events"] if e["kind"] == kind]


def evidence(settings: Settings, cid: str, eid: str) -> Matrix:
    return Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, [eid])[eid])


# --------------------------------------------------------------------------- the M2 tools


def test_compare_hubs_miami_vs_houston(run):
    prompt = "Compare Miami and Houston in terms of hurricane and flood exposure."
    script = {
        prompt: [
            call("compare_hubs", MIAMI_HOUSTON),
            answer(
                "Miami leads on hurricane and coastal flooding; Houston on inland flooding.",
                ["E1"],
                [{"type": "table", "evidence_id": "E1"}],
            ),
        ]
    }
    view, settings, cid, log, _ = run(script, prompt)
    assert view["status"] == "complete", view
    stored = evidence(settings, cid, "E1")
    assert stored.kind == MatrixKind.COMPARISON
    table = view["components"][0]
    assert [r["hub_id"] for r in table["rows"]] == ["miami", "houston"]
    for row, srow in zip(table["rows"], stored.rows, strict=True):
        assert {k: c["value"] for k, c in row["cells"].items()} == {k: c.value for k, c in srow.cells.items()}
    assert stored.context.highest == {
        "building_loss_rate:HRCN": ["miami"],
        "building_loss_rate:IFLD": ["houston"],
        "building_loss_rate:CFLD": ["miami"],
    }
    assert ("compare_hubs", "ok") in events(view)
    assert len(log) == 1  # one consolidated FEMA request


def test_analyze_hub_dallas_ranks_among_all_active_hubs(run):
    prompt = "Why is the Dallas hub's weather disruption risk high?"
    script = {
        prompt: [
            call("analyze_hub", {"hub_id": "dallas"}),
            answer(
                "Dallas ranks 5 of 8; tornado and hail stand out.",
                ["E1"],
                [{"type": "table", "evidence_id": "E1"}],
            ),
        ]
    }
    view, settings, cid, log, seen = run(script, prompt)
    assert view["status"] == "complete", view
    stored = evidence(settings, cid, "E1")
    ctx = stored.context
    assert isinstance(ctx, HubBreakdownContext)
    assert (ctx.index_rank.rank, ctx.index_rank.of) == (5, 8)
    assert (ctx.hazard_ranks["TRND"].rank, ctx.hazard_ranks["HAIL"].rank) == (1, 2)
    assert len(stored.rows) == 10 and stored.rows[0].hazard == "IFLD"
    assert len(stored.hub_snapshots) == 8
    # The model receives the ranks in the compact matrix (it never computes them itself).
    returned = tool_returns(seen, "analyze_hub")[0]
    assert returned["context"]["index_rank"]["rank"] == 5 and "hub_snapshots" not in returned
    assert len(log) == 1  # all 8 counties in one consolidated request


def test_get_metrics_describes_units_without_evidence(run):
    prompt = "What does hazard frequency mean?"
    script = {
        prompt: [
            call("get_metrics", {"metric_ids": ["hazard_frequency"]}),
            answer("Frequencies use hazard-specific units.", []),
        ]
    }
    view, settings, cid, log, seen = run(script, prompt)
    assert view["status"] == "complete"
    assert events(view) == [("get_metrics", "ok")]
    assert store.run_evidence_ids(settings.db_path, view["run_id"]) == []
    info = tool_returns(seen, "get_metrics")[0][0].model_dump(mode="json")
    assert info["hazard_units"]["WNTW"] == "days/yr, 2005-2024" and info["release_based"] is True
    assert log == []  # no source request


def test_rank_hubs_region_filters_limit_and_order(run):
    prompt = "Midwest hubs with a winter index above 0.0003, lowest first, top 1"
    args = {
        "metric": {"metric_id": "aggregate_building_loss_rate"},
        "hubs": {
            "region": "Midwest",
            "filters": [
                {
                    "metric": {"metric_id": "aggregate_building_loss_rate", "category": "Winter"},
                    "op": "gt",
                    "value": 3,  # D79: $3 per $1M (0.0003 %/yr)
                }
            ],
        },
        "order": "asc",
        "limit": 1,
    }
    script = {
        prompt: [
            call("rank_hubs", args),
            answer("Detroit.", ["E1"], [{"type": "table", "evidence_id": "E1"}]),
        ]
    }
    view, settings, cid, _, _ = run(script, prompt)
    table = view["components"][0]
    # Midwest winter index ($ per $1M): Detroit 7.21 > St. Louis 5.34 > Chicago 2.69 > Minneapolis 2.57.
    assert [r["hub_id"] for r in table["rows"]] == ["detroit"]  # asc, top 1 of {detroit, st_louis}
    assert {e["hub_id"] for e in table["excluded"]} == {"chicago", "minneapolis"}
    assert all("aggregate building loss rate (Winter), not > 3" in e["reason"] for e in table["excluded"])
    stored = evidence(settings, cid, "E1")
    assert [c.key for c in stored.columns] == [
        "aggregate_building_loss_rate",
        "aggregate_building_loss_rate:winter",
    ]
    assert stored.context.order == "asc" and stored.context.limit == 1 and len(stored.context.filters) == 1


def test_different_filters_are_not_reused_but_identical_requests_are(run):
    def ranked(value: float) -> dict:
        return {
            "metric": {"metric_id": "aggregate_building_loss_rate"},
            "hubs": {
                "filters": [
                    {
                        "metric": {"metric_id": "building_loss_rate", "hazard": "HAIL"},
                        "op": "gt",
                        "value": value,
                    }
                ]
            },
        }

    script = {
        "first": [call("rank_hubs", ranked(200)), answer("a", ["E1"])],
        "second": [call("rank_hubs", ranked(100)), answer("b", ["E2"])],
        "third": [call("rank_hubs", ranked(100)), answer("c", ["E2"])],
    }
    view, settings, cid, log, _ = run(script, "first", "second", "third")
    assert view["status"] == "complete"
    assert events(view) == [("rank_hubs", "reused")]
    e1, e2 = evidence(settings, cid, "E1"), evidence(settings, cid, "E2")
    assert len(e2.rows) > len(e1.rows)
    assert len(log) == 1  # FEMA records cached after the first request


# --------------------------------------------------------------------------- corrective retries


@pytest.mark.parametrize(
    ("tool", "bad", "good", "expected"),
    [
        (
            "compare_hubs",
            {**MIAMI_HOUSTON, "group_by": "year"},
            MIAMI_HOUSTON,
            "FEMA NRI metrics are release-based",
        ),
        (
            "compare_hubs",
            {
                "hubs": {"region": "Midwest"},
                "metrics": [{"metric_id": "hazard_frequency", "category": "Winter"}],
            },
            {
                "hubs": {"region": "Midwest"},
                "metrics": [{"metric_id": "hazard_frequency", "hazard": h} for h in ("WNTW", "CWAV")],
            },
            "never summed across hazards",
        ),
        (
            "rank_hubs",
            {
                "metric": {"metric_id": "aggregate_building_loss_rate"},
                "hubs": {"filters": [{"metric": {"metric_id": "freezing_days"}, "op": "gt", "value": 30}]},
            },
            {"metric": {"metric_id": "aggregate_building_loss_rate"}},
            "freezing_days needs a 'period'",
        ),
        ("analyze_hub", {"hub_id": "seattle"}, {"hub_id": "dallas"}, "Unknown hub id 'seattle'"),
        (
            "get_metrics",
            {"metric_ids": ["risk_score"]},
            {"metric_ids": None},
            "Unknown metric ids ['risk_score']",
        ),
    ],
)
def test_invalid_arguments_get_a_corrective_retry(run, tool, bad, good, expected):
    corrections: list[str] = []

    def fix(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        corrections.extend(retry_texts(msgs))
        return ModelResponse(parts=[ToolCallPart(tool, good)])

    ids = [] if tool == "get_metrics" else ["E1"]
    script = {"q": [call(tool, bad), fix, answer("ok", ids)]}
    view, settings, cid, _, _ = run(script, "q")
    assert view["status"] == "complete", view
    assert events(view) == [(tool, "rejected"), (tool, "ok")]
    rejected = next(e for e in view["trace"]["events"] if e["status"] == "rejected")
    assert expected in rejected["detail"]
    assert corrections and expected in corrections[0]  # the model saw the correction
    if ids:
        assert evidence(settings, cid, "E1").evidence_id == "E1"


def test_schema_invalid_filter_operator_is_a_validation_retry(run):
    bad = {
        "metric": {"metric_id": "aggregate_building_loss_rate"},
        "hubs": {
            "filters": [{"metric": {"metric_id": "aggregate_building_loss_rate"}, "op": "eq", "value": 1}]
        },
    }
    script = {
        "q": [call("rank_hubs", bad), call("rank_hubs", {"metric": bad["metric"]}), answer("ok", ["E1"])]
    }
    view, *_ = run(script, "q")
    assert view["status"] == "complete"
    assert ("rank_hubs", "rejected") in events(view, "tool_validation")
    assert events(view) == [("rank_hubs", "ok")]


def test_too_many_metric_columns_including_filters_is_rejected(tmp_path):
    settings = Settings(db_path=tmp_path / "app.db", max_metric_columns=2)
    req = {
        "hubs": {
            "filters": [{"metric": {"metric_id": "aggregate_building_loss_rate"}, "op": "gt", "value": 0}]
        },
        "metrics": [{"metric_id": "building_loss_rate", "hazard": h} for h in ("HAIL", "TRND")],
    }
    script = {"q": [call("compare_hubs", req), answer("Too many columns.", [])]}
    with TestClient(create_app(settings, model=scripted(script), transport=fema_transport())) as client:
        cid = client.post("/api/conversations", json={}).json()["id"]
        view = client.post(f"/api/conversations/{cid}/messages", json={"text": "q"}).json()
    rejected = [e for e in view["trace"]["events"] if e["status"] == "rejected"]
    assert len(rejected) == 1 and "Too many metric columns (3, including filters)" in rejected[0]["detail"]


# --------------------------------------------------------------------------- M12 (P6): display-only keys


def test_m12_p6_display_only_column_keys_are_ignored_not_rejected(run):
    """Audit P6: Haiku (14 round-3 repairs) and one Gemini run wrote `hub_name`, `rank`, `period_label`,
    `hub_id` or `hazard` into a component's columns; each rejection burned the single output repair. They are
    row attributes every component already shows, so they are dropped; the answer passes first time."""
    prompt = "Which hubs have the highest building-loss index?"
    rank = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
    component = {
        "type": "table",
        "evidence_id": "E1",
        "columns": ["rank", "hub_name", "hub_id", "aggregate_building_loss_rate", "period_label", "hazard"],
        "sort": {"column": "rank", "order": "asc"},
    }
    script = {prompt: [call("rank_hubs", rank), answer("Houston leads the ranking.", ["E1"], [component])]}
    view, settings, cid, _, _ = run(script, prompt)
    assert view["status"] == "complete", view
    assert events(view, "output_repair") == []  # accepted first time, no repair used
    (table,) = view["components"]
    assert [c["key"] for c in table["columns"]] == ["aggregate_building_loss_rate"]
    assert table["rows"][0]["hub_id"] == "houston" and table["rows"][0]["rank"] == 1  # still shown
    stored = AgentAnswer.model_validate_json(store.get_run(settings.db_path, view["run_id"])["answer_json"])
    assert (
        stored.components[0].columns == ["aggregate_building_loss_rate"] and stored.components[0].sort is None
    )


def test_m12_p6_unknown_column_keys_are_still_rejected(run):
    prompt = "Which hubs have the highest building-loss index?"
    rank = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
    bad = {"type": "table", "evidence_id": "E1", "columns": ["hub_name", "loss_index"]}
    good = {"type": "table", "evidence_id": "E1", "columns": ["hub_name"]}  # only display keys: every column
    corrections: list[str] = []

    def fixed(info, msgs):
        corrections.extend(retry_texts(msgs))
        return answer("Houston leads the ranking.", ["E1"], [good])(info, msgs)

    script = {prompt: [call("rank_hubs", rank), answer("Houston leads.", ["E1"], [bad]), fixed]}
    view, _, _, _, _ = run(script, prompt)
    assert view["status"] == "complete", view
    assert [status for _, status in events(view, "output_repair")] == ["rejected"]  # one repair
    assert any("Unknown column keys ['loss_index']" in c for c in corrections), corrections
    (table,) = view["components"]
    assert [c["key"] for c in table["columns"]] == ["aggregate_building_loss_rate"]


# --------------------------------------------------------------------------- D79: shown precision


def test_d79_over_precise_numbers_are_stored_as_shown(run):
    """D79 (coordinator item 2): a cited value written with more decimals than the table shows is replaced
    by its shown text after validation, with no extra model call and no output repair; other numbers stay."""
    prompt = "Which hubs have the highest building-loss index?"
    rank = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
    table = {"type": "table", "evidence_id": "E1"}
    text = "Houston leads at $1,894.784 per $1M (rank 1 of 8), ahead of Miami at $1,637 per $1M."
    script = {prompt: [call("rank_hubs", rank), answer(text, ["E1"], [table])]}
    view, settings, _, _, _ = run(script, prompt)
    assert view["status"] == "complete", view
    assert events(view, "output_repair") == []
    expected = "Houston leads at $1,895 per $1M (rank 1 of 8), ahead of Miami at $1,637 per $1M."
    assert view["answer_markdown"] == expected
    stored = AgentAnswer.model_validate_json(store.get_run(settings.db_path, view["run_id"])["answer_json"])
    assert stored.answer == expected  # the stored answer, the display and copied text agree


def test_d79_numbers_from_the_question_are_never_rewritten(run):
    prompt = "Is Houston's building-loss index above $1,894.784 per $1M?"
    rank = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
    text = "Yes: Houston's index is $1,894.784 per $1M, the highest of the 8 hubs."
    script = {
        prompt: [call("rank_hubs", rank), answer(text, ["E1"], [{"type": "table", "evidence_id": "E1"}])]
    }
    view, _, _, _, _ = run(script, prompt)
    assert view["status"] == "complete", view
    assert view["answer_markdown"] == text


def test_d79_evidence_reuse_key_carries_the_units_version(monkeypatch):
    from app import agent, metrics

    payload = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
    now = agent._request_key("rank_hubs", payload)
    monkeypatch.setattr(metrics, "EVIDENCE_UNITS_VERSION", "before-D79")
    assert agent._request_key("rank_hubs", payload) != now  # %/yr evidence is never reused for $ per $1M
