"""[M12, D74 U21] Live progress: `GET /api/conversations/{id}/progress` returns the running run's recorded
steps while `POST …/messages` is pending (a FunctionModel held at a barrier), nothing when idle, 404 for an
unknown conversation, and never model text, result values or repair text. The run itself is unchanged: the
request stays non-streamed (the FunctionModel has no stream function)."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta

import anyio
import httpx
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import presentation, store
from app.config import Settings
from app.contracts import EventKind, EventStatus
from app.main import create_app
from tests.fema_fixture import fema_transport
from tests.test_api import RANK_ALL, _turn, call, final

ANSWER = "Houston ranks first."


def held_model(reached: threading.Event, release: threading.Event) -> FunctionModel:
    """Ranks all hubs, then waits at the barrier before writing the answer (async, so the event loop keeps
    serving the progress requests). No stream function: a streamed request would fail."""

    async def fn(messages: list, info: AgentInfo) -> ModelResponse:
        _, returned, _ = _turn(messages)
        if not returned:
            return call("rank_hubs", RANK_ALL)
        reached.set()
        while not release.is_set():
            await anyio.sleep(0.01)
        return final(info, ANSWER, ["E1"], [{"type": "table", "evidence_id": "E1"}])

    return FunctionModel(fn)


def test_progress_shows_the_running_runs_steps_and_nothing_else(tmp_path):
    reached, release = threading.Event(), threading.Event()
    settings = Settings(db_path=tmp_path / "app.db")
    app = create_app(settings, model=held_model(reached, release), transport=fema_transport([]))
    with TestClient(app) as client:
        cid = client.post("/api/conversations", json={}).json()["id"]
        other = client.post("/api/conversations", json={}).json()["id"]
        assert client.get(f"/api/conversations/{cid}/progress").json() == {
            "running": False,
            "run_id": None,
            "elapsed_ms": None,
            "steps": [],
            "hub_names": {},
            "metric_labels": {},
        }

        posted: dict[str, httpx.Response] = {}
        worker = threading.Thread(
            target=lambda: posted.update(
                r=client.post(
                    f"/api/conversations/{cid}/messages",
                    json={"text": "Which distribution hubs are most at risk?"},
                )
            )
        )
        worker.start()
        try:
            assert reached.wait(10), "the run never reached the barrier"
            during = client.get(f"/api/conversations/{cid}/progress")
            beside = client.get(f"/api/conversations/{other}/progress").json()
        finally:
            release.set()
            worker.join(10)
        after = client.get(f"/api/conversations/{cid}/progress").json()

    assert posted["r"].status_code == 200
    run = posted["r"].json()
    assert run["status"] == "complete"
    assert during.status_code == 200
    progress = during.json()
    assert progress["running"] is True
    assert progress["run_id"] == run["run_id"]
    assert progress["elapsed_ms"] >= 0
    steps = progress["steps"]
    assert [(s["kind"], s["status"]) for s in steps] == [("model_request", "ok"), ("tool_call", "ok")]
    assert steps[0]["tool_calls"] == ["rank_hubs"] and steps[0]["wrote_answer"] is False
    assert steps[0]["name"] is None  # the model name is not a step
    tool = steps[1]
    assert tool["name"] == "rank_hubs"
    assert json.loads(tool["arguments"]) == {**RANK_ALL, "order": "desc"}  # with defaults, as in the trace
    assert tool["sources"] == ["FEMA NRI"]
    assert progress["metric_labels"] == {"aggregate_building_loss_rate": "Building-loss index"}
    assert progress["hub_names"] == {}  # no hub named in the arguments
    # Never the answer, a result value or an evidence id: only what was asked.
    text = during.text
    assert ANSWER not in text and "E1" not in text
    houston = next(r for r in run["components"][0]["rows"] if r["hub_id"] == "houston")
    value = next(iter(houston["cells"].values()))["value"]
    assert str(value) not in text
    # Only this conversation's run; idle again once the run finished.
    assert beside["running"] is False and beside["steps"] == []
    assert after["running"] is False and after["steps"] == []


def test_progress_of_an_unknown_conversation_is_404(tmp_path):
    with TestClient(
        create_app(Settings(db_path=tmp_path / "app.db"), model=FunctionModel(lambda m, i: None))
    ) as c:
        r = c.get("/api/conversations/nope/progress")
    assert r.status_code == 404


def test_progress_steps_carry_no_repair_text_or_results(tmp_path):
    """Built straight from run_events: a repair's message (which quotes numbers) and evidence results never
    reach the progress view; hub names come from the arguments, labels from the metric registry."""
    db = tmp_path / "app.db"
    store.init_db(db)
    conv = store.create_conversation(db, "t")
    run_id, _ = store.start_run(db, conv.id, "Why is Houston first?")
    store.add_event(
        db,
        run_id=run_id,
        conversation_id=conv.id,
        kind=EventKind.MODEL_REQUEST.value,
        status=EventStatus.OK.value,
        name="gemini-x",
        payload_json=json.dumps({"tool_calls": ["analyze_hub"], "output_tokens": 12}),
    )
    store.add_evidence(
        db,
        run_id=run_id,
        conversation_id=conv.id,
        name="analyze_hub",
        started_at=store.now_iso(),
        duration_ms=5,
        payload_json=json.dumps({"args": {"hub_id": "houston"}, "warnings": ["secret warning 0.4242"]}),
        request_key="k",
        summary="summary 0.189",
        result_json_for=lambda eid: json.dumps({"evidence_id": eid, "value": 0.189}),
    )
    store.add_event(
        db,
        run_id=run_id,
        conversation_id=conv.id,
        kind=EventKind.MODEL_REQUEST.value,
        status=EventStatus.OK.value,
        payload_json=json.dumps({"tool_calls": ["final_result"]}),
    )
    store.add_event(
        db,
        run_id=run_id,
        conversation_id=conv.id,
        kind=EventKind.OUTPUT_REPAIR.value,
        status=EventStatus.REJECTED.value,
        error="Unsupported numbers ['0.777'] in the answer",
        payload_json=json.dumps({"answer": "Houston is 0.777"}),
    )
    started = store.get_run(db, run_id)["started_at"]
    now = datetime.fromisoformat(started) + timedelta(seconds=3)

    view = presentation.build_progress(db, conv.id, {"houston": "Houston, TX"}, now=now.astimezone(UTC))

    assert view is not None and view.running and view.elapsed_ms == 3000
    assert [(s.kind, s.status) for s in view.steps] == [
        ("model_request", "ok"),
        ("tool_call", "ok"),
        ("model_request", "ok"),
        ("output_repair", "rejected"),
    ]
    assert view.steps[0].tool_calls == ["analyze_hub"]
    assert view.steps[2].wrote_answer and view.steps[2].tool_calls == []
    assert view.hub_names == {"houston": "Houston, TX"}
    dumped = view.model_dump_json()
    for leaked in ("0.777", "0.189", "0.4242", "Unsupported", "gemini-x", "E1", "summary"):
        assert leaked not in dumped
    assert presentation.build_progress(db, "missing", {}) is None
