"""M5b: reliability and the Analysis Trace, offline (FunctionModel / scripted model + MockTransport).

The M5 acceptance table (docs/implementation-plan.md §M5):
- deadline exceeded -> `partial`, evidence preserved, `run_error` event;
- one hub's source fails -> that row is `unavailable` (typed `source_error`), with a warning (QA-17);
- repair exhausted -> degraded `partial` (no LLM text, readable status);
- provider failure before any tool -> `failed`, with a `model_request` error event;
- any retry -> the attempt counter shows no duplicated retry layers.
Plus the trace content (QA-09 arguments, tokens, usage; QA-11 truthful tool status; QA-13 cache outcomes) and
the M8b finding (a run whose only tool call was `reused` ends `partial`, not `failed`).
"""

from __future__ import annotations

import asyncio
import json
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import agent, metrics, store
from app.config import Settings
from app.contracts import CellStatus, ErrorCode, Matrix, SourceErrorCode
from app.main import create_app
from app.sources.fema import FemaClient
from tests.fema_fixture import fema_handler
from tests.openmeteo_fixture import is_openmeteo, openmeteo_handler, synthetic_body
from tests.test_api import _turn, call, final, model_from, new_conversation

RANK_ALL = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
SNOW_2025 = {"metric_id": "snowfall_days", "period": {"start": "2025-01-01", "end": "2025-12-31"}}
TODAY = date(2026, 12, 2)


def ask(client: TestClient, cid: str, text: str) -> dict:
    r = client.post(f"/api/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def events(view: dict, kind: str | None = None) -> list[dict]:
    return [e for e in view["trace"]["events"] if kind is None or e["kind"] == kind]


def evidence(settings: Settings, cid: str, eid: str) -> Matrix:
    return Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, [eid])[eid])


def client_for(tmp_path, model, handler, **settings_kw) -> tuple[TestClient, Settings]:
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY, **settings_kw)
    return TestClient(create_app(settings, model=model, transport=httpx.MockTransport(handler))), settings


def sources(*, fail_hubs: set[str] | None = None, log: list | None = None, fema=None, weather_fallback=None):
    weather = openmeteo_handler(fail_hubs=fail_hubs, fallback=weather_fallback)
    fema = fema or fema_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        return weather(request) if is_openmeteo(request) else fema(request)

    return handler


def rank_then_answer(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    if not returned:
        return call("rank_hubs", RANK_ALL)
    return final(info, "Houston ranks first.", ["E1"], [{"type": "table", "evidence_id": "E1"}])


# =========================================================================== M5 acceptance table


def test_deadline_exceeded_is_partial_with_evidence_and_run_error(tmp_path):
    async def slow_after_tool(messages: list, info: AgentInfo) -> ModelResponse:
        _, returned, _ = _turn(messages)
        if not returned:
            return call("rank_hubs", RANK_ALL)
        await asyncio.sleep(10)  # the model "hangs" after the tool: the run deadline fires
        raise AssertionError("unreachable")

    client, settings = client_for(tmp_path, FunctionModel(slow_after_tool), sources(), run_deadline_s=1.5)
    with client:
        cid = new_conversation(client)
        view = ask(client, cid, "Which hubs are most at risk?")
    assert view["status"] == "partial"
    assert view["error"] == {
        "code": "DEADLINE",
        "message": agent.RUN_ERROR_TEXT[ErrorCode.DEADLINE],
        "retryable": True,
    }
    assert [c["evidence_id"] for c in view["components"]] == ["E1"]  # evidence preserved
    assert view["answer_markdown"] is None  # degraded: no LLM text
    run_errors = events(view, "run_error")
    assert len(run_errors) == 1 and run_errors[0]["status"] == "error"
    assert run_errors[0]["detail"] == "RunTimedOut: the analysis exceeded its 1.5 s deadline"
    assert view["trace"]["usage"]["requests"] == 1  # usage of partial runs is reported (M5b)


def test_one_hub_source_failure_is_an_unavailable_row_with_a_warning(tmp_path):
    """QA-17 + QA-11: Miami's Open-Meteo fetch fails (HTTP 503 after the retries); Denver's period has no data
    yet (all nulls). The two read differently, the tool is `partial` with the reason, and the answer carries a
    source warning. The failed evidence is not reused: asking again fetches again."""
    no_data = {"metric_id": "snowfall_days", "period": {"start": "2025-01-01", "end": "2025-12-31"}}

    def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
        if not returned:
            return call(
                "rank_hubs", {"metric": no_data, "hubs": {"hub_ids": ["chicago", "miami", "detroit"]}}
            )
        eid = "E1" if "again" not in prompt else "E2"
        return final(info, "Chicago had the most snow days.", [eid], [{"type": "table", "evidence_id": eid}])

    def nulls(request: httpx.Request) -> dict:
        return synthetic_body(request, null_from=date(2025, 1, 1))

    down = {"miami"}

    def detroit_without_data(request: httpx.Request) -> httpx.Response:
        handler = sources(fail_hubs=down)
        if is_openmeteo(request) and request.url.params["latitude"].startswith("42.3"):  # Detroit
            return httpx.Response(200, json=nulls(request))
        return handler(request)

    client, settings = client_for(tmp_path, model_from(script), detroit_without_data, source_max_retries=0)
    with client:
        cid = new_conversation(client)
        view = ask(client, cid, "Snow days in 2025?")
        assert view["status"] == "complete"
        stored = evidence(settings, cid, "E1")
        reasons = {e.hub_id: e.reason for e in stored.excluded}
        miami_cell = next(e for e in stored.excluded if e.hub_id == "miami").cells["snowfall_days:2025"]
        assert miami_cell.status == CellStatus.UNAVAILABLE
        assert miami_cell.source_error == SourceErrorCode.UNAVAILABLE
        assert reasons["miami"] == "unavailable: Open-Meteo was temporarily unavailable; try again later"
        assert reasons["detroit"] == "no weather data for the period (unavailable)"  # no data: not a failure
        detroit_cell = next(e for e in stored.excluded if e.hub_id == "detroit").cells["snowfall_days:2025"]
        assert detroit_cell.source_error is None
        assert [r.hub_id for r in stored.rows] == ["chicago"]

        (tool,) = events(view, "tool_call")
        assert tool["status"] == "partial" and tool["evidence_id"] == "E1"  # QA-11: never plain ok
        assert "Miami" in tool["detail"] and "try again later" in tool["detail"]
        failed = [r for r in tool["source_requests"] if not r["ok"]]
        assert len(failed) == 1 and failed[0]["error_code"] == "SOURCE_UNAVAILABLE"

        (issue,) = view["source_issues"]
        assert issue["source"] == "Open-Meteo" and issue["code"] == "SOURCE_UNAVAILABLE"
        assert issue["hubs"] == ["Miami, FL"] and issue["retryable"] is True
        assert issue["message"] == (
            "Open-Meteo was temporarily unavailable for Miami, FL. "
            "Its values are shown as unavailable; try again later."
        )
        table = view["components"][0]
        excluded = {e["hub_id"]: e for e in table["excluded"]}
        assert excluded["miami"]["cells"]["snowfall_days:2025"]["source_error"] == "SOURCE_UNAVAILABLE"

        down.clear()  # the source recovered: the partial evidence is not reused, the request is made again
        again = ask(client, cid, "Snow days in 2025, again?")
    (tool,) = events(again, "tool_call")
    assert tool["status"] == "ok" and tool["evidence_id"] == "E2"
    assert again["source_issues"] == []


def test_whole_source_outage_marks_the_tool_failed_and_the_run_still_completes(tmp_path):
    """QA-11 / D41: FEMA down for every hub -> the tool is `failed` (nothing retrieved) with a readable
    reason; the run itself completes (source failures stay row-level: no run-level `ErrorCode.SOURCE`)."""
    client, settings = client_for(
        tmp_path,
        model_from(rank_then_answer),
        lambda r: httpx.Response(503),
        source_max_retries=0,
    )
    with client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert view["status"] == "complete"
    (tool,) = events(view, "tool_call")
    assert tool["status"] == "failed"
    assert "FEMA National Risk Index was temporarily unavailable" in tool["detail"]
    assert {c for e in view["components"][0]["excluded"] for c in [e["reason"]]} == {
        "unavailable: FEMA National Risk Index was temporarily unavailable; try again later"
    }
    (issue,) = view["source_issues"]
    assert len(issue["hubs"]) == 8 and "Houston, TX" in issue["hubs"]
    assert "SOURCE" not in ErrorCode.__members__


def test_repair_exhausted_is_a_degraded_partial(tmp_path):
    def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
        if not returned:
            return call("rank_hubs", RANK_ALL)
        return final(info, "x", ["E9"], [{"type": "table", "evidence_id": "E9"}])  # never valid

    client, _ = client_for(tmp_path, model_from(script), sources())
    with client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert view["status"] == "partial"
    assert view["error"]["code"] == "OUTPUT_INVALID"
    assert view["error"]["message"] == agent.RUN_ERROR_TEXT[ErrorCode.OUTPUT_INVALID]
    assert "E9" not in view["error"]["message"]  # no raw validation text in the banner
    assert view["answer_markdown"] is None and view["caveats"] == []
    assert [c["title"] for c in view["components"]] == ["Partial result: Building-loss index"]
    repairs = [e for e in events(view, "output_repair") if e["status"] == "rejected"]
    assert repairs and "E9" in repairs[0]["detail"]  # the raw reason stays in the trace


def test_provider_failure_before_any_tool_is_failed_with_a_model_request_event(tmp_path):
    def broken(messages: list, info: AgentInfo) -> ModelResponse:
        raise ModelAPIError("gemini", "503 Service Unavailable (internal detail)")

    client, _ = client_for(tmp_path, FunctionModel(broken), sources())
    with client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert view["status"] == "failed" and view["components"] == []
    assert view["error"] == {
        "code": "PROVIDER",
        "message": agent.RUN_ERROR_TEXT[ErrorCode.PROVIDER],
        "retryable": True,
    }
    model_errors = [e for e in events(view, "model_request") if e["status"] == "error"]
    assert len(model_errors) == 1 and "internal detail" in model_errors[0]["detail"]
    assert "internal detail" not in json.dumps(view["error"])


def test_a_retry_is_counted_once_no_duplicated_retry_layers(tmp_path):
    """FEMA answers 503, 503, then 200: exactly 3 HTTP attempts, 2 recorded retries with their reasons, and
    the tool is ok (the retries recovered)."""
    log: list[httpx.Request] = []
    good = fema_handler()
    answers = iter([httpx.Response(503), httpx.Response(503)])

    def flaky(request: httpx.Request) -> httpx.Response:
        log.append(request)
        return next(answers, None) or good(request)

    client, _ = client_for(tmp_path, model_from(rank_then_answer), flaky)
    with client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert view["status"] == "complete"
    (tool,) = events(view, "tool_call")
    assert tool["status"] == "ok"
    (request,) = tool["source_requests"]
    assert request["attempts"] == 3 == len(log)
    assert [r["reason"] for r in request["retries"]] == ["SOURCE_UNAVAILABLE", "SOURCE_UNAVAILABLE"]
    assert [r["wait_ms"] for r in request["retries"]] == [500, 1000]
    assert request["ok"] is True and request["source"] == "fema_nri"


# =========================================================================== trace content (QA-09/13)


def test_trace_shows_arguments_tokens_durations_and_usage(tmp_path):
    client, _ = client_for(tmp_path, model_from(rank_then_answer), sources())
    with client:
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    (tool,) = events(view, "tool_call")
    assert json.loads(tool["arguments"]) == {
        "metric": {"metric_id": "aggregate_building_loss_rate"},
        "order": "desc",
    }
    assert tool["duration_ms"] is not None
    requests = events(view, "model_request")
    assert len(requests) == 2 and all(r["input_tokens"] > 0 and r["output_tokens"] > 0 for r in requests)
    assert requests[0]["detail"] == "called rank_hubs" and requests[1]["detail"] == "wrote the answer"
    usage = view["trace"]["usage"]
    assert usage["requests"] == 2
    assert usage["input_tokens"] == sum(r["input_tokens"] for r in requests)
    assert usage["output_tokens"] == sum(r["output_tokens"] for r in requests)
    assert usage["cost_usd"] is None  # a test model has no price: no estimate, never 0


def test_usage_cost_comes_from_the_price_table(tmp_path, monkeypatch):
    """A priced model id gets an estimated cost (usage.py); kept in the trace only (D44)."""
    monkeypatch.setattr(agent, "build_model", lambda settings: model_from(rank_then_answer))
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY)  # google:gemini-4-hydrogen
    with TestClient(create_app(settings, transport=httpx.MockTransport(sources()))) as client:
        monkeypatch.setattr(agent, "build_model_settings", lambda s: None)
        view = ask(client, new_conversation(client), "Which hubs are most at risk?")
    usage = view["trace"]["usage"]
    assert usage["model_id"] == "google:gemini-4-hydrogen"
    assert usage["cost_usd"] == pytest.approx(
        (usage["input_tokens"] * 1.5 + usage["output_tokens"] * 7.5) / 1_000_000
    )


def test_cache_outcomes_and_reuse_are_visible_in_the_trace(tmp_path):
    """QA-13: the first weather request is a cache miss with one source request; the same request in another
    conversation is a cache hit with no source request; in the same conversation it is reused evidence."""

    def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
        if not returned:
            return call("rank_hubs", {"metric": SNOW_2025, "hubs": {"hub_ids": ["denver"]}})
        return final(info, "Denver.", ["E1"], [{"type": "table", "evidence_id": "E1"}])

    client, _ = client_for(tmp_path, model_from(script), sources())
    with client:
        first_cid = new_conversation(client)
        first = ask(client, first_cid, "Denver snow days 2025")
        second = ask(client, new_conversation(client), "Denver snow days 2025")
        reused = ask(client, first_cid, "Denver snow days 2025 once more")
    (miss,) = events(first, "tool_call")
    assert miss["cache"] == {"hits": 0, "misses": 1, "expired": 0, "stale_served": 0, "deduplicated": 0}
    assert len(miss["source_requests"]) == 1
    (hit,) = events(second, "tool_call")
    assert hit["cache"]["hits"] == 1 and hit["cache"]["misses"] == 0 and hit["source_requests"] == []
    (again,) = events(reused, "tool_call")
    assert again["status"] == "reused" and again["evidence_id"] == "E1" and again["cache"] is None


def test_tools_receive_the_run_deadline(tmp_path, monkeypatch):
    """Sources get `Deadline.from_remaining(ctx.remaining_time())`: no attempt or retry outlives the run."""
    seen: list = []
    original = FemaClient.counties

    async def spy(self, fips, *, deadline=None):
        seen.append(deadline)
        return await original(self, fips, deadline=deadline)

    monkeypatch.setattr(FemaClient, "counties", spy)
    client, _ = client_for(tmp_path, model_from(rank_then_answer), sources(), run_deadline_s=30)
    with client:
        ask(client, new_conversation(client), "Which hubs are most at risk?")
    assert len(seen) == 1 and seen[0] is not None and 0 < seen[0].remaining() <= 30


def test_reused_only_run_ending_in_an_error_is_partial(tmp_path):
    """M8b finding: the second run's only tool call is `reused`; the provider then fails. The reused evidence
    is on screen, so the run is `partial` (not `failed`)."""
    settings = Settings(db_path=tmp_path / "app.db", model_id="function:scripted", today_override=TODAY)
    with TestClient(create_app(settings, transport=httpx.MockTransport(sources()))) as client:
        cid = new_conversation(client)
        ask(client, cid, "Which hubs are most at risk?")
        view = ask(client, cid, "[scripted-partial] Which hubs are most at risk?")
    assert [(e["status"], e["evidence_id"]) for e in events(view, "tool_call")] == [("reused", "E1")]
    assert view["status"] == "partial"
    assert [c["evidence_id"] for c in view["components"]] == ["E1"]
    assert view["error"]["message"] == agent.RUN_ERROR_TEXT[ErrorCode.PROVIDER]


def test_run_error_texts_are_readable_and_retry_rules_match_the_http_layer():
    from app.sources.http import SourceError

    assert set(agent.RUN_ERROR_TEXT) == set(ErrorCode)
    for code in SourceErrorCode:
        assert SourceError("x", code=code).retryable == (code in metrics.RETRYABLE_SOURCE_ERRORS)
        assert metrics.SOURCE_ERROR_TEXT[code]
