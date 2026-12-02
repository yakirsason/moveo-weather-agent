"""M4b acceptance: conversations and evidence reuse, offline (scripted / FunctionModel, FEMA + Open-Meteo
fixtures, temporary SQLite, TODAY_OVERRIDE=2026-12-02).

- view change without a tool call or source request, values equal to the earlier evidence;
- follow-up after a reload (history replayed), also after a partial run and a run stopped mid-tool;
- another conversation's evidence is rejected with a corrective retry;
- an identical request is reused (traceable), a hub revision or dataset-version change prevents reuse;
- deleting a conversation during an in-flight run (D40, proposed option b) gives no 500;
- QA-08 evidence index + reuse rules, QA-10 identifier check, QA-12 recency check and effective period.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo

from app import agent, grounding, presentation, store
from app.config import Settings
from app.contracts import Matrix
from app.main import create_app
from tests.fema_fixture import fema_handler
from tests.openmeteo_fixture import is_openmeteo, openmeteo_handler
from tests.test_agent_fema import Step, answer, call, events, retry_texts, scripted
from tests.test_agent_integration import composed_body

TODAY = date(2026, 12, 2)
AGG = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
GOLDEN = ["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]


class Env:
    """An app on a database that survives restarts (`reopen`), with a shared source-request log."""

    def __init__(self, tmp_path, model=None, **settings):
        self.settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY, **settings)
        self.log: list[httpx.Request] = []
        self._clients: list[TestClient] = []
        self.client = self.reopen(model)

    def _handler(self, request: httpx.Request) -> httpx.Response:
        self.log.append(request)
        weather = openmeteo_handler(fallback=composed_body)
        return weather(request) if is_openmeteo(request) else fema_handler()(request)

    def reopen(self, model=None) -> TestClient:
        """A fresh app process on the same database (browser close + server restart)."""
        for c in self._clients:
            c.__exit__(None, None, None)
        self._clients.clear()
        if model is None:
            self.settings = self.settings.model_copy(update={"model_id": "function:scripted"})
        client = TestClient(
            create_app(self.settings, model=model, transport=httpx.MockTransport(self._handler))
        )
        client.__enter__()
        self._clients.append(client)
        self.client = client
        return client

    def new(self) -> str:
        return self.client.post("/api/conversations", json={}).json()["id"]

    def ask(self, cid: str, text: str) -> dict:
        r = self.client.post(f"/api/conversations/{cid}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        return r.json()

    def evidence(self, cid: str, eid: str) -> Matrix:
        return Matrix.model_validate_json(store.get_evidence(self.settings.db_path, cid, [eid])[eid])

    def close(self) -> None:
        for c in self._clients:
            c.__exit__(None, None, None)


@pytest.fixture
def env_factory(tmp_path):
    envs: list[Env] = []

    def make(model=None, **settings) -> Env:
        env = Env(tmp_path / f"e{len(envs)}", model, **settings)
        envs.append(env)
        return env

    yield make
    for e in envs:
        e.close()


def kinds(view: dict) -> list[tuple[str, str]]:
    return [(e["kind"], e["status"]) for e in view["trace"]["events"]]


def repairs(view: dict) -> list[str]:
    return [
        e["detail"]
        for e in view["trace"]["events"]
        if (e["kind"], e["status"]) == ("output_repair", "rejected")
    ]


# --------------------------------------------------------------------------- view options (P6)


def test_top_three_as_bar_chart_needs_no_tool_and_no_source_request(env_factory):
    env = env_factory()
    cid = env.new()
    first = env.ask(cid, "Which distribution hubs are most at risk?")
    requests_before = len(env.log)

    view = env.ask(cid, "Show only the top three as a bar chart")

    assert view["status"] == "complete"
    assert kinds(view) == [("model_request", "ok")]  # one model request, no tool call
    assert len(env.log) == requests_before  # no source request
    (chart,) = view["components"]
    assert (chart["type"], chart["evidence_id"]) == ("bar_chart", first["components"][0]["evidence_id"])
    stored = env.evidence(cid, chart["evidence_id"])
    key = stored.columns[0].key
    assert [r["hub_id"] for r in chart["rows"]] == GOLDEN[:3]
    expected = [r.cells[key].value for r in stored.rows[:3]]
    assert [p["cell"]["value"] for p in chart["series"][0]["points"]] == expected  # equal to the evidence
    assert [r["cells"][key]["value"] for r in chart["rows"]] == expected
    assert first["components"][0]["rows"][:3] == chart["rows"]


def test_scripted_compare_without_hazards_then_table(env_factory):
    """Found in the M4b UI run: the welcome starter "Compare Miami and Houston" (an aggregate comparison,
    whose context nests the dominant hazard per column) failed in scripted mode."""
    env = env_factory()
    cid = env.new()
    view = env.ask(cid, "Compare Miami and Houston")
    assert view["status"] == "complete", view["error"]
    table = env.ask(cid, "Show this as a table instead")
    assert table["status"] == "complete" and all(k != "tool_call" for k, _ in kinds(table))


# --------------------------------------------------------------------------- history replay (D18, A4)


def test_follow_up_after_reload_and_resume_with_the_scripted_model(env_factory):
    """J5 in scripted mode: the follow-up needs the earlier turn's tool results, which only the replayed
    history provides (the scripted model reads them from the messages)."""
    env = env_factory()
    cid = env.new()
    first = env.ask(cid, "Which distribution hubs are most at risk?")
    env.reopen()
    resumed = env.client.get(f"/api/conversations/{cid}").json()
    assert [r["run_id"] for r in resumed["runs"]] == [first["run_id"]]
    follow = env.ask(cid, "Show only the top three as a bar chart")
    assert follow["status"] == "complete" and follow["seq"] == 2
    assert follow["components"][0]["evidence_id"] == "E1"
    assert all(k != "tool_call" for k, _ in kinds(follow))


def test_follow_up_after_a_partial_run_uses_its_kept_messages(env_factory):
    env = env_factory()
    cid = env.new()
    partial = env.ask(cid, "Rank the hubs [scripted-partial]")
    assert partial["status"] == "partial"
    env.reopen()
    follow = env.ask(cid, "Show this as a table instead")
    assert follow["status"] == "complete", follow
    assert [c["evidence_id"] for c in follow["components"]] == ["E1"]  # the partial run's evidence


def test_run_stopped_mid_tool_does_not_break_the_next_question(env_factory):
    """A run stopped with unanswered tool calls (here: the tool-call limit) leaves a history Pydantic AI
    would refuse before a new prompt; the replay repairs it."""
    rank = call("rank_hubs", AGG)

    def two_calls(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart("rank_hubs", AGG), ToolCallPart("get_hubs", {})])

    script: dict[str, list[Step]] = {
        "first": [two_calls],
        "second": [
            rank,
            answer("Houston ranks first.", ["E1"], [{"type": "table", "evidence_id": "E1"}]),
        ],
    }
    env = env_factory(scripted(script), tool_calls_limit=1)
    cid = env.new()
    first = env.ask(cid, "first")
    assert first["status"] in ("failed", "partial") and first["error"]["code"] == "LIMIT"
    stored = store.load_history_runs(env.settings.db_path, cid)
    raw = ModelMessagesTypeAdapter.validate_json(stored[0].messages_json)
    called = {p.tool_call_id for m in raw if isinstance(m, ModelResponse) for p in m.parts}
    answered = {getattr(p, "tool_call_id", None) for m in raw if isinstance(m, ModelRequest) for p in m.parts}
    assert len(called - answered) == 2  # the stored messages keep the unanswered tool calls as they were

    second = env.ask(cid, "second")
    assert second["status"] == "complete", second

    history = agent._load_history(env.settings.db_path, cid)
    assert isinstance(history[0], ModelRequest)
    assert any(
        isinstance(m, ModelResponse)
        and any(isinstance(p, TextPart) and "without a final answer" in p.content for p in m.parts)
        for m in history
    )  # the unfinished first question is marked as such


def test_history_ending_with_unanswered_tool_calls_is_repaired(env_factory):
    """Stored messages that end with tool calls and no results (a run cut off between the model response and
    its tool execution) would make Pydantic AI refuse the next prompt; the replay closes them out."""
    script: dict[str, list[Step]] = {"next": [answer("No numbers needed here.", [])]}
    env = env_factory(scripted(script))
    cid = env.new()
    run_id, _ = store.start_run(env.settings.db_path, cid, "cut off")
    cut = [
        ModelRequest(parts=[UserPromptPart("cut off")]),
        ModelResponse(parts=[ToolCallPart("rank_hubs", AGG, tool_call_id="c1")]),
    ]
    store.finish_run(
        env.settings.db_path,
        run_id,
        status="failed",
        answer_json=None,
        model_messages_json=ModelMessagesTypeAdapter.dump_json(cut).decode(),
        model_id="test",
        usage_json=None,
        error_json=None,
    )
    view = env.ask(cid, "next")
    assert view["status"] == "complete", view["error"]


# --------------------------------------------------------------------------- isolation and reuse (C4, D27)


def test_foreign_evidence_reference_is_rejected_then_repaired(env_factory):
    compare = {
        "hubs": {"hub_ids": ["miami", "houston"]},
        "metrics": [{"metric_id": "aggregate_building_loss_rate"}],
    }
    corrections: list[str] = []

    def fixed(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        corrections.extend(retry_texts(msgs))
        return answer("Houston ranks first.", ["E1"], [{"type": "table", "evidence_id": "E1"}])(info, msgs)

    script: dict[str, list[Step]] = {
        "a1": [call("rank_hubs", AGG), answer("Ranking.", ["E1"])],
        "a2": [call("compare_hubs", compare), answer("Comparison.", ["E2"])],
        "b1": [call("rank_hubs", AGG), answer("Ranking.", ["E1"])],
        # E2 exists only in conversation A
        "b2": [answer("Comparison.", ["E2"], [{"type": "bar_chart", "evidence_id": "E2"}]), fixed],
    }
    env = env_factory(scripted(script))
    a, b = env.new(), env.new()
    env.ask(a, "a1")
    env.ask(a, "a2")
    env.ask(b, "b1")
    view = env.ask(b, "b2")
    assert view["status"] == "complete"
    assert [c["evidence_id"] for c in view["components"]] == ["E1"]
    (repair,) = repairs(view)
    assert "Unknown evidence ids ['E2']" in repair and "E1" in repair
    assert any("Unknown evidence ids ['E2']" in c for c in corrections)
    # The evidence API is scoped the same way.
    assert env.client.get(f"/api/conversations/{b}/evidence/E2.csv").status_code == 404
    assert env.client.get(f"/api/conversations/{a}/evidence/E2.csv").status_code == 200


def test_identical_request_is_reused_and_traceable(env_factory):
    script: dict[str, list[Step]] = {
        q: [call("rank_hubs", AGG), answer("Houston ranks first.", ["E1"])] for q in ("first", "again")
    }
    env = env_factory(scripted(script))
    cid = env.new()
    env.ask(cid, "first")
    again = env.ask(cid, "again")
    (tool,) = [e for e in again["trace"]["events"] if e["kind"] == "tool_call"]
    assert (tool["status"], tool["evidence_id"]) == ("reused", "E1")  # identifiable and traceable
    assert [e for e, _ in store.evidence_index(env.settings.db_path, cid)] == ["E1"]  # not duplicated
    assert len(env.log) == 1


def test_hub_revision_prevents_reuse_and_old_evidence_keeps_its_snapshot(env_factory):
    script: dict[str, list[Step]] = {
        "before": [call("rank_hubs", AGG), answer("Ranking.", ["E1"])],
        "after": [call("rank_hubs", AGG), answer("Ranking.", ["E2"])],
    }
    env = env_factory(scripted(script))
    cid = env.new()
    env.ask(cid, "before")
    renamed = env.client.patch("/api/hubs/denver", json={"name": "Denver DC"})
    assert renamed.status_code == 200 and renamed.json()["revision"] == 2
    after = env.ask(cid, "after")
    assert events(after) == [("rank_hubs", "ok")]  # new evidence, not reused
    old, new = env.evidence(cid, "E1"), env.evidence(cid, "E2")
    assert {r.hub_id: r.hub_name for r in old.rows}["denver"] == "Denver, CO"
    assert {r.hub_id: r.hub_name for r in new.rows}["denver"] == "Denver DC"
    assert {s.hub_id: s.revision for s in new.hub_snapshots}["denver"] == 2


def test_dataset_version_change_prevents_reuse(env_factory, monkeypatch):
    script: dict[str, list[Step]] = {
        q: [call("rank_hubs", AGG), answer("Ranking.", [eid])] for q, eid in (("v1", "E1"), ("v2", "E2"))
    }
    env = env_factory(scripted(script))
    cid = env.new()
    assert events(env.ask(cid, "v1")) == [("rank_hubs", "ok")]
    monkeypatch.setattr(agent, "FEMA_EXPECTED_VERSION", "NRI release after December 2025")
    assert events(env.ask(cid, "v2")) == [("rank_hubs", "ok")]  # a different dataset version: no reuse


# --------------------------------------------------------------------------- D40: delete during a run


def test_deleting_the_conversation_during_a_run_is_safe(env_factory, monkeypatch):
    """D40 (approved, option b): the user deletes the conversation while its question runs. The request
    gets a clear 404 (no 500); the in-flight run makes no orphaned or failing writes (one guarded attempt that
    writes nothing, then none, and no finish_run); nothing of the deleted conversation is recreated; other
    conversations are untouched."""
    holder: dict[str, str] = {}
    writes: list[tuple[str, str]] = []

    def delete_then_call(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
        store.delete_conversation(env.settings.db_path, holder["cid"])  # the user deletes it meanwhile
        holder["deleted"] = "yes"
        return ModelResponse(parts=[ToolCallPart("rank_hubs", AGG)])

    script: dict[str, list[Step]] = {
        "other": [call("rank_hubs", AGG), answer("Houston ranks first.", ["E1"])],
        "q": [delete_then_call],
    }
    env = env_factory(scripted(script))
    other = env.new()
    env.ask(other, "other")
    holder["cid"] = cid = env.new()

    for name in ("add_event", "add_evidence", "finish_run"):
        original = getattr(store, name)

        def spy(*args, _original=original, _name=name, **kwargs):
            if "deleted" not in holder:
                return _original(*args, **kwargs)
            try:
                result = _original(*args, **kwargs)
            except store.RunMissingError:
                writes.append((_name, "refused"))
                raise
            writes.append((_name, "written"))
            return result

        monkeypatch.setattr(store, name, spy)

    r = env.client.post(f"/api/conversations/{cid}/messages", json={"text": "q"})
    assert r.status_code == 404 and "deleted" in r.json()["detail"]
    assert writes == [("add_event", "refused")]  # the first trace write is refused; nothing after it
    assert env.client.get(f"/api/conversations/{cid}").status_code == 404
    with store.connect(env.settings.db_path) as conn:
        rows = conn.execute(
            "SELECT (SELECT COUNT(*) FROM conversations WHERE id = ?), (SELECT COUNT(*) FROM runs WHERE"
            " conversation_id = ?), (SELECT COUNT(*) FROM run_events WHERE conversation_id = ?)",
            (cid, cid, cid),
        ).fetchone()
    assert tuple(rows) == (0, 0, 0)  # nothing recreated
    kept = env.client.get(f"/api/conversations/{other}").json()
    assert len(kept["runs"]) == 1 and kept["runs"][0]["status"] == "complete"


def test_a_question_to_a_conversation_deleted_before_its_run_starts_is_refused(tmp_path):
    db = tmp_path / "app.db"
    store.init_db(db)
    conversation = store.create_conversation(db, "gone")
    store.delete_conversation(db, conversation.id)
    with pytest.raises(store.RunMissingError):
        store.start_run(db, conversation.id, "q")
    with pytest.raises(store.RunMissingError):
        store.add_event(db, run_id="nope", conversation_id=conversation.id, kind="tool_call", status="ok")
    assert (
        store.finish_run(
            db,
            "nope",
            status="complete",
            answer_json=None,
            model_messages_json=None,
            model_id=None,
            usage_json=None,
            error_json=None,
        )
        is False
    )


# --------------------------------------------------------------------------- QA-08: evidence index + reuse


def test_evidence_index_lists_hubs_labels_and_effective_period(env_factory):
    seen: list[ModelMessage] = []
    snow = {
        "metric": {"metric_id": "snowfall_percentage", "period": {"relative": "last_calendar_year"}},
        "hubs": {"hub_ids": ["denver", "minneapolis"]},
    }
    script: dict[str, list[Step]] = {
        "snow": [call("rank_hubs", snow), answer("Minneapolis had the larger snow-day share.", ["E1"])],
        # QA-08: the follow-up is answered from E1 without a tool call
        "which was lower?": [answer("Denver had the lower snow-day share in 2025.", ["E1"])],
    }
    env = env_factory(scripted(script, seen))
    cid = env.new()
    env.ask(cid, "snow")
    follow = env.ask(cid, "which was lower?")
    assert follow["status"] == "complete" and all(k != "tool_call" for k, _ in kinds(follow))
    instructions = next(m.instructions for m in seen if isinstance(m, ModelRequest) and m.instructions)
    (line,) = [ln for ln in instructions.splitlines() if ln.startswith("- E1:")]
    assert "hubs minneapolis, denver" in line  # row order = rank order
    assert 'snowfall_percentage:2025 = "Snow-day share' in line
    assert "effective period 2025-01-01..2025-12-31" in line
    assert "Before calling a tool, check the evidence index" in instructions
    assert "Proactive analysis stays welcome" in instructions


# --------------------------------------------------------------------------- QA-10: identifiers


IDS = grounding.identifiers(GOLDEN)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Denver had a 9.32% `snowfall_percentage` last year.", ["snowfall_percentage"]),
        ("Over last_n_years the share rose.", ["last_n_years"]),
        ("St. Louis (st_louis) ranks third.", ["st_louis"]),
        ("The hub `denver` leads.", ["denver"]),
        ("Values for (denver) and [miami].", ["denver", "miami"]),
        ("See snowfall_days:2025 for details.", ["snowfall_days"]),
        ("Use `total_snowfall:2021-2025`.", ["total_snowfall:2021-2025", "total_snowfall"]),
        ("I called rank_hubs to check.", ["rank_hubs"]),
        ("An unknown `foo_bar` key.", ["foo_bar"]),
        ("Houston is driven by IFLD, Miami by HRCN.", ["HRCN", "IFLD"]),
        ("Coastal flooding (CFLD) matters in Miami.", ["CFLD"]),
        ("The ranking (E1) and the comparison in E2.", ["E1", "E2"]),
        ("### hazard_frequency", ["hazard_frequency"]),
        (
            "Uses aggregate_building_loss_rate & building_loss_rate.",
            ["aggregate_building_loss_rate", "building_loss_rate"],
        ),
    ],
)
def test_internal_identifiers_are_found(text, expected):
    assert sorted(grounding.internal_identifiers(text, IDS)) == sorted(expected)


@pytest.mark.parametrize(
    "text",
    [
        "Denver had a 9.32% snow-day share in 2025.",
        "St. Louis, Miami and Houston lead the building-loss index.",
        "Inland Flooding drives Houston; Hurricane drives Miami. Hail is minor.",
        "Year-to-date coverage is 98%; the last five complete years are 2021-2025.",
        "Dallas is less exposed to snow days than Denver.",
        "Freezing days (Tmin below 0 °C) and the `%/yr` unit.",
    ],
)
def test_readable_text_passes(text):
    assert grounding.internal_identifiers(text, IDS) == []


def test_identifier_in_the_answer_is_rejected_then_repaired(env_factory):
    snow = {
        "metric": {"metric_id": "snowfall_percentage", "period": {"relative": "last_calendar_year"}},
        "hubs": {"hub_ids": ["denver"]},
    }
    leaky = "`denver` had 9.32% of days with snow (`snowfall_percentage`, last_calendar_year; E1)."
    clean = "Denver had snow on 9.32% of days in 2025, based on modelled ERA5 data."
    script: dict[str, list[Step]] = {
        "q": [call("rank_hubs", snow), answer(leaky, ["E1"]), answer(clean, ["E1"])]
    }
    env = env_factory(scripted(script))
    view = env.ask(env.new(), "q")
    assert view["status"] == "complete" and view["answer_markdown"] == clean
    (repair,) = repairs(view)
    assert "Internal identifiers" in repair
    assert all(i in repair for i in ("denver", "snowfall_percentage", "last_calendar_year", "E1"))


def test_identifier_in_a_suggestion_is_rejected(env_factory):
    def with_suggestion(text: str, suggestion: str) -> Step:
        def step(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
            out = {"answer": text, "evidence_ids": ["E1"], "suggestions": [suggestion]}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, out)])

        return step

    script: dict[str, list[Step]] = {
        "q": [
            call("rank_hubs", AGG),
            with_suggestion("Houston ranks first.", "Analyze hub st_louis"),
            with_suggestion("Houston ranks first.", "Why does St. Louis rank third?"),
        ]
    }
    env = env_factory(scripted(script))
    view = env.ask(env.new(), "q")
    assert view["status"] == "complete" and view["suggestions"] == ["Why does St. Louis rank third?"]
    assert "st_louis" in repairs(view)[0]


# --------------------------------------------------------------------------- QA-12: effective period


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("Data until yesterday shows 30 freezing days.", ["until yesterday"]),
        ("Values through today.", ["through today"]),
        ("The record is up to date.", ["up to date"]),
        ("ERA5 values as of today.", ["as of today"]),
        ("ERA5 only covers past dates up to the present.", ["up to the present"]),
        ("Effective period 2026-01-01 to 2026-12-01; coverage 331 of 335 days.", []),
        ("Year-to-date values for 2026.", []),
    ],
)
def test_recency_claims(text, flagged):
    assert grounding.recency_claims(text) == flagged


def test_recency_claim_about_weather_is_rejected_then_repaired(env_factory):
    ytd = {
        "metric": {"metric_id": "freezing_days", "period": {"relative": "year_to_date"}},
        "hubs": {"hub_ids": ["denver"]},
    }
    wrong = "Denver has had its freezing days counted with ERA5 data until yesterday."
    right = "Denver's freezing days for 2026-01-01 to 2026-12-01; the latest days have no ERA5 value yet."
    script: dict[str, list[Step]] = {
        "q": [call("rank_hubs", ytd), answer(wrong, ["E1"]), answer(right, ["E1"])]
    }
    env = env_factory(scripted(script))
    view = env.ask(env.new(), "q")
    assert view["status"] == "complete" and view["answer_markdown"] == right
    (repair,) = repairs(view)
    assert "until yesterday" in repair and "effective period" in repair
    assert "PARTIAL_COVERAGE" in {lim["code"] for lim in view["limitations"]}


def test_future_period_answer_may_not_claim_data_up_to_the_present(env_factory):
    """Live QA 7a: for "Denver snow days in 2027" the answer said ERA5 "only covers past dates up to the
    present". There is no weather evidence (the period is rejected), so the check applies to any answer."""
    wrong = "ERA5 only covers past dates up to the present, so 2027 has no data."
    right = (
        "2027 has not happened yet: the latest day that can be requested is 2026-12-01, and ERA5 values for "
        "the last days before it are usually not published yet."
    )
    script: dict[str, list[Step]] = {"q": [answer(wrong, []), answer(right, [])]}
    env = env_factory(scripted(script))
    view = env.ask(env.new(), "q")
    assert view["status"] == "complete" and view["answer_markdown"] == right
    assert "up to the present" in repairs(view)[0]


def test_scripted_answer_states_the_effective_clipped_period(env_factory):
    env = env_factory()
    cid = env.new()
    view = env.ask(cid, "How many freezing days did Denver have in 2026?")
    assert view["status"] == "complete", view
    text = view["answer_markdown"]
    assert "Effective period: 2026-01-01 to 2026-12-01" in text and "requested to 2026-12-31" in text
    assert grounding.recency_claims(text) == []
    codes = {lim["code"] for lim in view["limitations"]}
    assert {"PERIOD_CLIPPED", "PARTIAL_COVERAGE"} <= codes


# --------------------------------------------------------------------------- live QA follow-ups (M4b)


def test_comparison_with_swapped_values_is_detected():
    """Live QA: "Denver slightly exceeded Chicago in 2023 (45 days vs. 29 days)" where Chicago had 45 and
    Denver 29. Both numbers are grounded; the attribution is wrong."""
    allowed = grounding.Allowed(hub_names={"denver": ["denver"], "chicago": ["chicago"]})
    values = {"denver": {29.0, 34.0}, "chicago": {45.0, 52.0}}
    swapped = "Denver slightly exceeded Chicago in 2023 (45 days vs. 29 days)."
    assert grounding.misattributed_comparisons(swapped, allowed, values) == [swapped]
    contradicted = "Chicago had fewer snow days than Denver (45 vs 29)."
    assert grounding.misattributed_comparisons(contradicted, allowed, values) == [contradicted]
    for fine in (
        "Chicago exceeded Denver in 2023 (45 days vs. 29 days).",
        "Denver had fewer snow days than Chicago (29 vs 45).",
        "Chicago had 45 snow days in 2023, Denver 29.",
        "Denver and Chicago both had snow (values in the table).",
    ):
        assert grounding.misattributed_comparisons(fine, allowed, values) == [], fine


def test_swapped_comparison_in_an_answer_is_rejected_then_repaired(env_factory):
    args = {
        "hubs": {"hub_ids": ["denver", "minneapolis"]},
        "metrics": [{"metric_id": "snowfall_days", "period": {"relative": "last_calendar_year"}}],
    }
    texts: dict[str, str] = {}

    def worded(kind: str) -> Step:
        def step(info: AgentInfo, msgs: list[ModelMessage]) -> ModelResponse:
            if not texts:  # build both texts from the stored evidence
                e1 = env.evidence(holder["cid"], "E1")
                key = e1.columns[0].key
                (lo, a), (hi, b) = sorted(
                    ((r.hub_name.split(",")[0], r.cells[key].value) for r in e1.rows), key=lambda t: t[1]
                )
                texts["wrong"] = f"{lo} had more snow days than {hi} in 2025 ({b:.0f} vs {a:.0f})."
                texts["right"] = f"{hi} had more snow days than {lo} in 2025 ({b:.0f} vs {a:.0f})."
            return answer(texts[kind], ["E1"])(info, msgs)

        return step

    holder: dict[str, str] = {}
    script: dict[str, list[Step]] = {
        "probe": [call("compare_hubs", args), answer("Snow days for both hubs.", ["E1"])],
        "q": [worded("wrong"), worded("right")],
    }
    env = env_factory(scripted(script))
    holder["cid"] = cid = env.new()
    env.ask(cid, "probe")
    view = env.ask(cid, "q")
    assert view["status"] == "complete" and view["answer_markdown"] == texts["right"]
    (repair,) = repairs(view)
    assert "Comparisons that contradict the evidence" in repair and texts["wrong"] in repair


def test_tool_results_carry_display_text_and_hazard_names(env_factory):
    seen: list[ModelMessage] = []
    compare = {
        "hubs": {"hub_ids": ["miami", "houston"]},
        "metrics": [{"metric_id": "building_loss_rate", "hazard": "HRCN"}],
    }
    script: dict[str, list[Step]] = {
        "q": [call("compare_hubs", compare), answer("Miami leads on hurricane loss.", ["E1"])]
    }
    env = env_factory(scripted(script, seen))
    cid = env.new()
    assert env.ask(cid, "q")["status"] == "complete"
    returned = next(
        p.content
        for m in seen
        if isinstance(m, ModelRequest)
        for p in m.parts
        if getattr(p, "tool_name", "") == "compare_hubs"
    )
    assert returned["hazard_names"] == {"HRCN": "Hurricane"}
    e1 = env.evidence(cid, "E1")
    column = e1.columns[0]
    shown = {r["hub_id"]: r["cells"][column.key]["shown"] for r in returned["rows"]}
    for row in e1.rows:
        cell = row.cells[column.key]
        expected = presentation.display_text(cell.value, cell.status.value, column.unit, column.decimals)
        assert shown[row.hub_id] == expected


@pytest.mark.parametrize(
    ("value", "unit", "decimals", "text"),
    [
        (0.18948, "%/yr", 4, "0.189"),  # what the table shows (3 significant digits, D38)
        (0.129554, "%/yr", 4, "0.130"),
        (0.12256, "%/yr", 4, "0.123"),
        (0.00508, "%/yr", 4, "0.00508"),
        (0.0, "%/yr", 4, "0.00"),
        (9.3151, "%", 2, "9.32"),
        (1234567.8, "USD/yr", 0, "1,234,568"),
        (29.0, "days", 0, "29"),
    ],
)
def test_display_text_matches_the_ui_formatter(value, unit, decimals, text):
    assert presentation.display_text(value, "value", unit, decimals) == text


def test_display_text_of_missing_values_is_a_status():
    assert presentation.display_text(None, "insufficient_data", "%/yr", 4) == "Insufficient data"
    assert presentation.display_text(None, "not_applicable", "%/yr", 4) == "Not applicable"


def test_instructions_ask_for_the_direct_answer_first_and_no_repeated_premise(env_factory):
    seen: list[ModelMessage] = []
    env = env_factory(scripted({"q": [answer("Houston has the highest building-loss index.", [])]}, seen))
    env.ask(env.new(), "q")
    instructions = next(m.instructions for m in seen if isinstance(m, ModelRequest) and m.instructions)
    assert "Lead with the direct answer in one or two sentences" in instructions
    assert "don't repeat it in the answer" in instructions
    assert "Quote values exactly as displayed" in instructions
