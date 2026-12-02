"""D69: the harness and instruction changes of M8f, offline (FunctionModel, FEMA fixture, temporary SQLite).

- P3: an identical tool call repeated within one run gets the evidence with a notice, then a corrective retry
  that asks for the final answer; the Sonnet loop (the same rank_hubs call repeated 6x after other calls,
  C13/C14 E04/E16) now ends in a complete answer within the request limit instead of `UsageLimitExceeded`.
- P4: a final answer that cites no evidence and only announces a retrieval gets one corrective retry.
- I1/I5: corrective tool and grounding messages point at per-hazard requests and at evidence already held.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import agent, grounding, metrics
from app.config import Settings
from app.contracts import Category, HazardCode, MetricRequest
from app.main import create_app
from tests.fema_fixture import fema_transport
from tests.test_api import ask, final, new_conversation

TOP3 = {"metric": {"metric_id": "aggregate_building_loss_rate"}, "limit": 3}
OTHER_CALLS = [  # distinct calls made before the loop (the E16 pattern: a few different rankings first)
    {"metric": {"metric_id": "aggregate_building_loss_rate", "category": "Flood"}},
    {"metric": {"metric_id": "aggregate_building_loss_rate", "category": "Hurricane"}},
    {"metric": {"metric_id": "aggregate_building_loss_rate"}, "limit": 1},
]
ANSWER = "Houston, Miami and St. Louis have the highest building-loss index."

Part = ToolReturnPart | RetryPromptPart
Step = Callable[[list[ToolReturnPart], list[Part], AgentInfo], ModelResponse]


def _current(messages: list) -> tuple[list[ToolReturnPart], list[Part]]:
    """(rank_hubs results, retries) since the latest user prompt, i.e. this run only. Pydantic AI 2.x returns
    a tool's or the output's ModelRetry to the model as a ToolReturnPart with the corrective text."""
    start = max(
        i
        for i, m in enumerate(messages)
        if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
    )
    returns: list[ToolReturnPart] = []
    retries: list[Part] = []
    for m in messages[start:]:
        if not isinstance(m, ModelRequest):
            continue
        for part in m.parts:
            if (
                isinstance(part, ToolReturnPart)
                and part.tool_name == "rank_hubs"
                and isinstance(part.content, dict)
            ):
                returns.append(part)
            elif isinstance(part, RetryPromptPart | ToolReturnPart):
                retries.append(part)
    return returns, retries


def _model(step: Step, seen: list[Any]) -> FunctionModel:
    def respond(messages: list, info: AgentInfo) -> ModelResponse:
        returns, retries = _current(messages)
        seen[:] = [*returns, *retries]
        return step(returns, retries, info)

    return FunctionModel(respond)


def _client(tmp_path: Path, step: Step, seen: list[Any]) -> TestClient:
    settings = Settings(db_path=tmp_path / "app.db")
    return TestClient(create_app(settings, model=_model(step, seen), transport=fema_transport()))


def _rank(args: dict) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart("rank_hubs", args)])


def _tool_events(view: dict) -> list[tuple[str, str]]:
    return [
        (e["status"], e.get("evidence_id") or "") for e in view["trace"]["events"] if e["kind"] == "tool_call"
    ]


def _model_requests(view: dict) -> int:
    return sum(e["kind"] == "model_request" for e in view["trace"]["events"])


def sonnet_loop(repeats: int = 6) -> Step:
    """The C14 E16 pattern: the top-3 ranking, three other rankings, then the same top-3 call `repeats` times
    before answering. Like the live model it stops repeating once told to answer (a corrective retry)."""

    def step(returns: list[ToolReturnPart], retries: list[Part], info: AgentInfo) -> ModelResponse:
        if any("Repeated call" in str(r.content) for r in retries):
            return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])
        plan = [TOP3, *OTHER_CALLS, *([TOP3] * repeats)]
        done = len(returns) + len(retries)
        if done < len(plan):
            return _rank(plan[done])
        return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])

    return step


# ------------------------------------------------------------------------------------------ P3 repeat guard


def test_d69_sonnet_loop_without_the_guard_reaches_the_request_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduction (the guard disabled): 4 distinct calls + 6 identical repeats + the answer need 11 model
    requests > request_limit 10, so the run stops partial with the 'limit of steps' banner (C13/C14)."""
    monkeypatch.setattr(agent, "REPEAT_RETRY_AT", 10**6)
    seen: list[Any] = []
    with _client(tmp_path, sonnet_loop(), seen) as client:
        view = ask(client, new_conversation(client), "Compare the three highest-risk hubs")
    assert view["status"] == "partial"
    assert view["error"]["code"] == "LIMIT"
    assert _model_requests(view) == Settings().request_limit


def test_d69_sonnet_loop_ends_in_a_complete_answer_within_the_limit(tmp_path: Path) -> None:
    """P3: the first identical repeat returns E1 with a notice, the second gets a corrective retry; the model
    answers. 7 model requests (4 distinct calls, 2 repeats, the answer), well within request_limit 10."""
    seen: list[Any] = []
    with _client(tmp_path, sonnet_loop(), seen) as client:
        view = ask(client, new_conversation(client), "Compare the three highest-risk hubs")
    assert view["status"] == "complete", view["error"]
    assert view["components"][0]["evidence_id"] == "E1"
    assert _model_requests(view) == 7 <= Settings().request_limit
    statuses = [s for s, _ in _tool_events(view)]
    assert statuses == ["ok", "ok", "ok", "ok", "reused", "rejected"]
    results = [r.content for r in seen if isinstance(r.content, dict)]
    notice = results[4]
    assert notice["notice"].startswith("Already retrieved as E1 in this run")
    assert notice["evidence_id"] == "E1" and notice["rows"], "the evidence is still returned with the notice"
    retry = next(str(r.content) for r in seen if not isinstance(r.content, dict))
    assert "Write the final answer now" in retry and "E1" in retry


def test_d69_a_model_that_ignores_the_guard_still_completes_and_is_never_failed_by_it(tmp_path: Path) -> None:
    """The literal case: the same call repeated 6x, ignoring every notice and retry, then the answer. The
    guard only retries while the tool has a retry left (A6), so it alternates retry and notice and never turns
    the loop into an 'exceeded max retries' failure; the run completes within the limit."""

    def stubborn(returns: list[ToolReturnPart], retries: list[Part], info: AgentInfo) -> ModelResponse:
        if len(returns) + len(retries) < 1 + 6:
            return _rank(TOP3)
        return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])

    seen: list[Any] = []
    with _client(tmp_path, stubborn, seen) as client:
        view = ask(client, new_conversation(client), "Compare the three highest-risk hubs")
    assert view["status"] == "complete", view["error"]
    assert _model_requests(view) == 8 <= Settings().request_limit
    statuses = [s for s, _ in _tool_events(view)]
    assert statuses == ["ok", "reused", "rejected", "reused", "rejected", "reused", "rejected"]


def test_d69_reuse_in_a_follow_up_run_is_unchanged(tmp_path: Path) -> None:
    """Reusing an identical call from an EARLIER run of the conversation is ordinary reuse: the full result,
    no notice (the counter is per run)."""

    def once(returns: list[ToolReturnPart], retries: list[Part], info: AgentInfo) -> ModelResponse:
        if not returns:
            return _rank(TOP3)
        return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])

    seen: list[Any] = []
    with _client(tmp_path, once, seen) as client:
        cid = new_conversation(client)
        first = ask(client, cid, "Top three hubs?")
        second = ask(client, cid, "Top three hubs again?")
    assert [s for s, _ in _tool_events(first)] == ["ok"]
    assert [s for s, _ in _tool_events(second)] == ["reused"]
    assert second["status"] == "complete"
    returned = [r.content for r in seen if isinstance(r.content, dict)]
    assert len(returned) == 1 and "notice" not in returned[0]


# ------------------------------------------------------------------------------------------ P4 fetch promise


def test_d69_fetch_promise_without_evidence_gets_one_corrective_retry(tmp_path: Path) -> None:
    """P4 (C10 E03): 'I need to pull ... data before I can give you ...' with no evidence is not an answer;
    one corrective retry makes the model call the tool and answer from it."""

    def step(returns: list[ToolReturnPart], retries: list[Part], info: AgentInfo) -> ModelResponse:
        if not returns and not retries:
            text = "I need to pull the building-loss data for the hubs before I can give you the ranking."
            return final(info, text, [])
        if not returns:  # after the corrective retry
            return _rank(TOP3)
        return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])

    seen: list[Any] = []
    with _client(tmp_path, step, seen) as client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert view["status"] == "complete", view["error"]
    repairs = [e for e in view["trace"]["events"] if e["kind"] == "output_repair"]
    assert repairs and "announces a data retrieval" in repairs[0]["detail"]
    assert view["components"][0]["evidence_id"] == "E1"


@pytest.mark.parametrize(
    "text",
    [
        "Seattle is not one of the registered hubs, so I can't give numbers for it; it can be added through "
        "hub management. Let me know if you want to add it.",
        "Which period do you mean? I can check the last five complete years once you tell me.",
        "I can't estimate a shutdown probability: the data has no such quantity.",
    ],
)
def test_d69_answers_without_evidence_that_promise_nothing_are_accepted_first_time(
    tmp_path: Path, text: str
) -> None:
    """P4 negative: refusals, unregistered hubs and clarification questions cite no evidence legitimately."""

    def answer(returns: list[ToolReturnPart], retries: list[Part], info: AgentInfo) -> ModelResponse:
        return final(info, text, [])

    seen: list[Any] = []
    with _client(tmp_path, answer, seen) as client:
        view = ask(client, new_conversation(client), "question")
    assert view["status"] == "complete"
    assert not [e for e in view["trace"]["events"] if e["kind"] == "output_repair"]


def test_d69_fetch_promise_patterns() -> None:
    promises = [
        "I need to pull Denver's snowfall data before I can give you the percentage.",
        "Let me retrieve the freezing days first.",
        "I'll fetch the 2025 values now.",
        "First, I will look up the ranking.",
        "I am going to query the hazard frequencies.",
    ]
    for text in promises:
        assert grounding.fetch_promises(text), text
    for text in (
        "Let me know which period you mean.",
        "I can check the last five years if you like.",
        "Houston ranks first; the data was retrieved from FEMA.",
        "You may want to pull site-level records for each facility.",
    ):
        assert not grounding.fetch_promises(text), text


# ------------------------------------------------------------------------------------------ I1 / I5 messages


def test_d69_category_requests_are_corrected_per_hazard_from_the_registry() -> None:
    """I1: the corrective message names the category's hazards (from the registry) and asks for one metric
    per hazard; a single-hazard category names its hazard; an aggregate with a hazard points to the hazard
    metric."""
    cases = [
        (
            MetricRequest(metric_id="building_loss_rate", category=Category.FLOOD),
            ["IFLD + CFLD", "hazard IFLD"],
        ),
        (MetricRequest(metric_id="building_loss_rate", category=Category.HURRICANE), ["single hazard HRCN"]),
        (MetricRequest(metric_id="hazard_frequency", category=Category.WINTER), ["WNTW + CWAV + ISTM"]),
        (
            MetricRequest(metric_id="aggregate_building_loss_rate", hazard=HazardCode.HAIL),
            ["building_loss_rate with hazard HAIL"],
        ),
    ]
    for request, phrases in cases:
        with pytest.raises(metrics.MetricValidationError) as exc:
            metrics.validate(request)
        for phrase in phrases:
            assert phrase in str(exc.value), (phrase, str(exc.value))
    flood = pytest.raises(metrics.MetricValidationError)
    with flood as exc:
        metrics.validate(MetricRequest(metric_id="building_loss_rate", category=Category.FLOOD))
    assert "aggregate_building_loss_rate with the category" in str(exc.value)


def test_d69_instructions_point_at_existing_evidence_and_per_hazard_values() -> None:
    """I1-I5 are in the system rules, general (no case wording): rank from held evidence, never the same call
    twice, per-hazard values for multi-hazard categories, the other-dimension cross-check, the premise check
    for partly supported premises, and naming the hubs the answer hinges on."""
    rules = agent.SYSTEM_RULES
    for phrase in (
        "call rank_hubs only\n  when no evidence holds the rank",
        "Never call a tool again with the same arguments",
        "also report\n  each hazard's own value",
        "cross-check the other dimension briefly",
        "or supports it only in part",
        "every hub the answer to the user's question hinges on",
    ):
        assert phrase in rules, phrase
    assert "Otherwise call rank_hubs first" not in rules
    assert "Don't restate in prose what a component already lists" not in rules


def test_d69_grounding_hint_cites_held_evidence_before_calling_rank_hubs(tmp_path: Path) -> None:
    """I5: the grounding repair no longer says 'call rank_hubs' unconditionally."""
    from datetime import date

    from app.contracts import AgentAnswer
    from app.hubs import load_registry

    deps = agent.Deps(
        settings=Settings(db_path=tmp_path / "app.db"),
        db_path=tmp_path / "app.db",
        registry=load_registry(),
        fema=None,  # type: ignore[arg-type]
        conversation_id="c",
        run_id="r",
        today=date(2026, 12, 2),
    )
    output = AgentAnswer(answer="Dallas ranks 3rd of 8.", evidence_ids=[])
    problem = agent._grounding_problem(deps, output, [], None)
    assert problem is not None
    assert "cite that evidence id in evidence_ids" in problem
    assert "call rank_hubs (or analyze_hub) once if no evidence holds it" in problem
    assert "Never repeat a tool call you already made" in problem
