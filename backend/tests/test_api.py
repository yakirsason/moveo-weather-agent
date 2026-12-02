"""End to end through the HTTP API, offline: FunctionModel (scripted model), MockTransport (FEMA fixture),
temporary SQLite. Proves the table equals stored evidence, the trace is written by Hooks, evidence is
reused, and evidence ids are validated per conversation."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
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

from app import store
from app.config import Settings
from app.contracts import Matrix
from app.hubs import HubRegistry, load_registry
from app.main import create_app
from app.sources.fema import FEMA_ATTRIBUTION
from tests.fema_fixture import fema_transport

GOLDEN = ["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]
FUNCTION_TOOLS = {"get_hubs", "rank_hubs"}  # output-tool returns can share the next prompt's request
RANK_ALL = {"metric": {"metric_id": "aggregate_building_loss_rate"}}

Script = Callable[[str, list[str], AgentInfo, int], ModelResponse]


def _turn(messages: list) -> tuple[str, list[str], int]:
    """(current prompt, tool names returned since it, number of retry prompts since it)."""
    idx = max(
        i
        for i, m in enumerate(messages)
        if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
    )
    prompt = next(p.content for p in messages[idx].parts if isinstance(p, UserPromptPart))
    returned = [
        p.tool_name
        for m in messages[idx:]
        if isinstance(m, ModelRequest)
        for p in m.parts
        if isinstance(p, ToolReturnPart) and p.tool_name in FUNCTION_TOOLS
    ]
    retries = sum(
        1
        for m in messages[idx + 1 :]
        if isinstance(m, ModelRequest)
        for p in m.parts
        if isinstance(p, RetryPromptPart)
        or (isinstance(p, ToolReturnPart) and p.tool_name not in FUNCTION_TOOLS)
    )
    return prompt, returned, retries


def model_from(script: Script) -> FunctionModel:
    def fn(messages: list, info: AgentInfo) -> ModelResponse:
        prompt, returned, retries = _turn(messages)
        return script(prompt, returned, info, retries)

    return FunctionModel(fn)  # no stream_function: any streamed request would fail


def final(
    info: AgentInfo, answer: str, ids: list[str], components: list[dict] | None = None
) -> ModelResponse:
    return ModelResponse(
        parts=[
            ToolCallPart(
                info.output_tools[0].name,
                {"answer": answer, "evidence_ids": ids, "components": components or []},
            )
        ]
    )


def call(name: str, args: dict) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(name, args)])


def analyst(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    if "most at risk" in prompt or "again" in prompt:
        if not returned:
            return call("rank_hubs", RANK_ALL)
        return final(info, "Houston ranks first.", ["E1"], [{"type": "table", "evidence_id": "E1"}])
    if "top 3" in prompt:
        return final(info, "Top three.", ["E1"], [{"type": "table", "evidence_id": "E1", "top_n": 3}])
    if "hallucinate" in prompt:
        eid = "E9" if retries == 0 else "E1"
        return final(info, "x", [eid], [{"type": "table", "evidence_id": eid}])
    if "foreign" in prompt:
        return final(info, "x", ["E1"], [{"type": "table", "evidence_id": "E1"}])
    raise AssertionError(prompt)


@pytest.fixture
def env(tmp_path):
    log: list[httpx.Request] = []
    settings = Settings(db_path=tmp_path / "app.db")
    app = create_app(settings, model=model_from(analyst), transport=fema_transport(log))
    with TestClient(app) as client:
        yield client, settings, log


def ask(client: TestClient, conversation_id: str, text: str) -> dict:
    r = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def new_conversation(client: TestClient) -> str:
    r = client.post("/api/conversations", json={})
    assert r.status_code == 201
    return r.json()["id"]


def test_ranking_question_end_to_end(env):
    client, settings, log = env
    cid = new_conversation(client)
    view = ask(client, cid, "Which distribution hubs are most at risk?")
    assert view["status"] == "complete", view
    table = view["components"][0]
    assert table["evidence_id"] == "E1"
    assert [r["hub_id"] for r in table["rows"]] == GOLDEN
    assert [r["rank"] for r in table["rows"]] == list(range(1, 9))
    # The table is exactly the stored evidence (no model numbers).
    stored = Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, ["E1"])["E1"])
    key = stored.columns[0].key
    assert [r["cells"][key]["value"] for r in table["rows"]] == [r.cells[key].value for r in stored.rows]
    assert stored.evidence_id == "E1"
    assert view["sources"][0]["attribution_text"] == FEMA_ATTRIBUTION
    assert view["sources"][0]["dataset_version"] == "December 2025"
    codes = {lim["code"] for lim in view["limitations"]}
    assert {"BUILDING_INDEX_NOT_DISRUPTION", "POTENTIAL_HAZARD_OVERLAP"} <= codes
    kinds = [(e["kind"], e["status"]) for e in view["trace"]["events"]]
    assert kinds.count(("model_request", "ok")) == 2  # written by the Hooks capability
    assert ("tool_call", "ok") in kinds
    assert next(e for e in view["trace"]["events"] if e["kind"] == "tool_call")["evidence_id"] == "E1"
    assert len(log) == 1


def test_follow_up_reuses_evidence_and_identical_request_is_reused(env):
    client, _, log = env
    cid = new_conversation(client)
    ask(client, cid, "Which distribution hubs are most at risk?")
    view = ask(client, cid, "Show only the top 3")
    assert view["status"] == "complete"
    assert [r["hub_id"] for r in view["components"][0]["rows"]] == GOLDEN[:3]
    assert all(e["kind"] != "tool_call" for e in view["trace"]["events"])  # no new tool call
    again = ask(client, cid, "Rank them again")
    tool_events = [e for e in again["trace"]["events"] if e["kind"] == "tool_call"]
    assert [e["status"] for e in tool_events] == ["reused"]
    assert again["components"][0]["evidence_id"] == "E1"
    assert len(log) == 1  # FEMA fetched once


def test_unknown_evidence_is_rejected_then_repaired(env):
    client, _, _ = env
    cid = new_conversation(client)
    ask(client, cid, "Which distribution hubs are most at risk?")
    view = ask(client, cid, "hallucinate an id")
    assert view["status"] == "complete"
    assert view["components"][0]["evidence_id"] == "E1"
    assert ("output_repair", "rejected") in [(e["kind"], e["status"]) for e in view["trace"]["events"]]


def test_evidence_from_another_conversation_is_not_accepted(env):
    client, _, _ = env
    a = new_conversation(client)
    ask(client, a, "Which distribution hubs are most at risk?")
    b = new_conversation(client)
    view = ask(client, b, "foreign evidence please")  # cites E1, which exists only in conversation a
    assert view["status"] == "failed"
    assert view["error"]["code"] == "OUTPUT_INVALID"
    assert view["components"] == []


def test_source_outage_gives_unavailable_rows_not_numbers(tmp_path):
    settings = Settings(db_path=tmp_path / "app.db", source_max_retries=0)
    app = create_app(
        settings, model=model_from(analyst), transport=httpx.MockTransport(lambda r: httpx.Response(503))
    )
    with TestClient(app) as client:
        cid = new_conversation(client)
        view = ask(client, cid, "Which distribution hubs are most at risk?")
    table = view["components"][0]
    assert table["rows"] == []
    assert len(table["excluded"]) == 8 and all("unavailable" in e["reason"] for e in table["excluded"])
    assert "INCOMPLETE_DATA" in {lim["code"] for lim in view["limitations"]}


def test_unknown_conversation_and_validation(env):
    client, _, _ = env
    assert client.post("/api/conversations/nope/messages", json={"text": "hi"}).status_code == 404
    cid = new_conversation(client)
    assert client.post(f"/api/conversations/{cid}/messages", json={"text": ""}).status_code == 422
    assert (
        client.post(f"/api/conversations/{cid}/messages", json={"text": "x", "extra": 1}).status_code == 422
    )


def test_hubs_endpoint(env):
    client, _, _ = env
    hubs = client.get("/api/hubs").json()
    assert [h["hub_id"] for h in hubs] == sorted(GOLDEN)


def test_hooks_do_not_force_streamed_requests(tmp_path):
    """The Hooks capability must leave agent.run() on the non-streaming request path (FunctionModel has no
    stream_function, so a streamed request would raise), while still recording model_request events."""
    calls: list[str] = []

    class Recording(FunctionModel):
        async def request(self, *args, **kwargs):  # type: ignore[override]
            calls.append("request")
            return await super().request(*args, **kwargs)

        def request_stream(self, *args, **kwargs):  # type: ignore[override]
            calls.append("request_stream")
            return super().request_stream(*args, **kwargs)

    def fn(messages: list, info: AgentInfo) -> ModelResponse:
        prompt, returned, retries = _turn(messages)
        return analyst(prompt, returned, info, retries)

    settings = Settings(db_path=tmp_path / "app.db")
    with TestClient(create_app(settings, model=Recording(fn), transport=fema_transport())) as client:
        cid = new_conversation(client)
        view = ask(client, cid, "Which distribution hubs are most at risk?")
    assert view["status"] == "complete"
    assert calls == ["request", "request"]
    assert sum(e["kind"] == "model_request" for e in view["trace"]["events"]) == 2


def test_run_messages_are_persisted_for_history(env):
    client, settings, _ = env
    cid = new_conversation(client)
    view = ask(client, cid, "Which distribution hubs are most at risk?")
    run = store.get_run(settings.db_path, view["run_id"])
    messages = json.loads(run["model_messages_json"])
    # user prompt, rank_hubs call, its return, final-output call, final-output acknowledgement
    assert len(messages) == 5
    assert run["model_id"]


def _big_registry(n: int) -> HubRegistry:
    base = load_registry().list_active()
    return HubRegistry(
        [
            base[i % len(base)].model_copy(update={"hub_id": f"hub_{i:02d}", "name": f"Hub {i}"})
            for i in range(n)
        ]
    )


def test_more_than_eight_hubs_full_matrix_stored_model_rows_capped(tmp_path):
    seen: list[dict] = []

    def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
        if not returned:
            return call("rank_hubs", RANK_ALL)
        return final(info, "Ranked.", ["E1"], [{"type": "table", "evidence_id": "E1"}])

    def fn(messages: list, info: AgentInfo) -> ModelResponse:
        seen.extend(
            p.content
            for m in messages
            if isinstance(m, ModelRequest)
            for p in m.parts
            if isinstance(p, ToolReturnPart) and p.tool_name == "rank_hubs"
        )
        return script(*_turn(messages)[:2], info, 0)

    settings = Settings(db_path=tmp_path / "app.db", model_rows_cap=10)
    app = create_app(
        settings, model=FunctionModel(fn), transport=fema_transport(), registry=_big_registry(25)
    )
    with TestClient(app) as client:
        cid = new_conversation(client)
        view = ask(client, cid, "Which distribution hubs are most at risk?")
    assert view["status"] == "complete"
    assert len(view["components"][0]["rows"]) == 25  # UI gets the full stored matrix
    assert len(seen[0]["rows"]) == 10 and seen[0]["rows_truncated"] == 15  # model gets a compact form
    assert "hub_snapshots" not in seen[0] and "sources" not in seen[0]


def test_hub_count_bound_and_unknown_hub_are_rejected(tmp_path):
    def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
        if retries == 0:
            args = RANK_ALL if "all" in prompt else {**RANK_ALL, "hubs": {"hub_ids": ["atlantis"]}}
            return call("rank_hubs", args)
        return final(info, "Could not rank.", [])

    def fn(messages: list, info: AgentInfo) -> ModelResponse:
        prompt, returned, retries = _turn(messages)
        return script(prompt, returned, info, retries + len(returned))  # a rejection comes back as a return

    settings = Settings(db_path=tmp_path / "app.db", max_matrix_hubs=20)
    app = create_app(
        settings, model=FunctionModel(fn), transport=fema_transport(), registry=_big_registry(25)
    )
    with TestClient(app) as client:
        for prompt, expected in (
            ("rank all hubs", "Too many hubs (25)"),
            ("rank atlantis", "Unknown hub id"),
        ):
            view = ask(client, new_conversation(client), prompt)
            rejected = [
                e for e in view["trace"]["events"] if (e["kind"], e["status"]) == ("tool_call", "rejected")
            ]
            assert len(rejected) == 1 and expected in rejected[0]["detail"], view["trace"]
            assert view["status"] == "complete" and view["components"] == []
