"""[M4] Conversation management through the HTTP API, offline (FunctionModel + FEMA MockTransport + temporary
SQLite): list, detail (resume), rename, delete, 404s, isolation, a fixed number of SQL statements for the
detail, and a follow-up that works after the app is restarted (reload)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ModelResponse, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import presentation, store
from app.config import Settings
from app.main import create_app
from tests.fema_fixture import fema_transport
from tests.test_api import GOLDEN, RANK_ALL, _turn, call, final, model_from
from tests.test_store_conversations import _CountingConnection


def script(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    if "most at risk" in prompt:
        if not returned:
            return call("rank_hubs", RANK_ALL)
        return final(info, "Houston ranks first.", ["E1"], [{"type": "table", "evidence_id": "E1"}])
    if "top 3" in prompt:
        return final(info, "Top three.", ["E1"], [{"type": "table", "evidence_id": "E1", "top_n": 3}])
    raise AssertionError(prompt)


@pytest.fixture
def env(tmp_path) -> Iterator[tuple[TestClient, Settings, list[httpx.Request]]]:
    log: list[httpx.Request] = []
    settings = Settings(db_path=tmp_path / "app.db")
    with TestClient(create_app(settings, model=model_from(script), transport=fema_transport(log))) as client:
        yield client, settings, log


def new_conversation(client: TestClient, title: str | None = None) -> str:
    r = client.post("/api/conversations", json={"title": title} if title else {})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def ask(client: TestClient, conversation_id: str, text: str) -> dict:
    r = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def detail(client: TestClient, conversation_id: str) -> dict:
    r = client.get(f"/api/conversations/{conversation_id}")
    assert r.status_code == 200, r.text
    return r.json()


@contextmanager
def counted_statements(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Statements sent by the store while the context is open (see test_store_conversations)."""
    seen: list[str] = []
    real_connect = store.connect

    @contextmanager
    def counting(db_path):  # type: ignore[no-untyped-def]
        with real_connect(db_path) as conn:
            yield _CountingConnection(conn, seen)

    with monkeypatch.context() as m:
        m.setattr(store, "connect", counting)
        yield seen


# --------------------------------------------------------------------------- list


def test_list_newest_activity_first_with_summary(env):
    client, _, _ = env
    a = new_conversation(client, "Risk ranking")
    b = new_conversation(client, "Empty")
    ask(client, a, "Which distribution hubs are most at risk?")
    ask(client, a, "Show only the top 3")

    items = client.get("/api/conversations").json()

    assert [i["id"] for i in items] == [a, b]
    first = items[0]
    assert (first["title"], first["run_count"], first["last_question"]) == (
        "Risk ranking",
        2,
        "Show only the top 3",
    )
    assert first["last_activity_at"] >= first["created_at"]
    assert (items[1]["run_count"], items[1]["last_question"]) == (0, None)
    assert items[1]["last_activity_at"] == items[1]["created_at"]


def test_list_pagination_and_validation(env):
    client, _, _ = env
    ids = [new_conversation(client, str(i)) for i in range(3)]
    everything = [i["id"] for i in client.get("/api/conversations").json()]
    assert sorted(everything) == sorted(ids)
    page = client.get("/api/conversations", params={"limit": 2, "offset": 1}).json()
    assert [i["id"] for i in page] == everything[1:3]
    assert client.get("/api/conversations", params={"limit": 0}).status_code == 422
    assert client.get("/api/conversations", params={"limit": 201}).status_code == 422
    assert client.get("/api/conversations", params={"offset": -1}).status_code == 422


# --------------------------------------------------------------------------- detail (resume)


def test_detail_returns_every_run_view_in_order(env):
    client, settings, _ = env
    cid = new_conversation(client, "Resume me")
    first = ask(client, cid, "Which distribution hubs are most at risk?")
    second = ask(client, cid, "Show only the top 3")

    body = detail(client, cid)

    assert (body["id"], body["title"]) == (cid, "Resume me")
    assert [r["seq"] for r in body["runs"]] == [1, 2]
    # The resumed views are exactly what the message endpoint returned (same evidence, same values).
    assert body["runs"] == [first, second]
    assert [r["hub_id"] for r in body["runs"][1]["components"][0]["rows"]] == GOLDEN[:3]
    # ...and identical to building each run on its own through the store.
    assert body["runs"] == [
        presentation.build_run_view(settings.db_path, r["run_id"]).model_dump(mode="json")
        for r in body["runs"]
    ]


def test_detail_of_new_conversation_has_no_runs(env):
    client, _, _ = env
    cid = new_conversation(client)
    assert detail(client, cid)["runs"] == []


def test_detail_uses_a_fixed_number_of_statements(env, monkeypatch):
    client, _, _ = env
    one, three = new_conversation(client), new_conversation(client)
    ask(client, one, "Which distribution hubs are most at risk?")
    for text in ("Which distribution hubs are most at risk?", "Show only the top 3", "Show only the top 3"):
        ask(client, three, text)

    counts = []
    for cid in (one, three):
        with counted_statements(monkeypatch) as seen:
            assert len(detail(client, cid)["runs"]) in (1, 3)
        counts.append(len(seen))
    assert counts == [2, 2]  # runs (joined to the conversation) + events; no per-run queries


def test_conversations_are_isolated(env):
    client, _, _ = env
    a, b = new_conversation(client, "a"), new_conversation(client, "b")
    ask(client, a, "Which distribution hubs are most at risk?")
    ask(client, b, "Which distribution hubs are most at risk?")
    ask(client, b, "Show only the top 3")

    da, db = detail(client, a), detail(client, b)

    assert {r["conversation_id"] for r in da["runs"]} == {a}
    assert {r["conversation_id"] for r in db["runs"]} == {b}
    assert len(da["runs"]) == 1 and len(db["runs"]) == 2
    run_ids_a = {r["run_id"] for r in da["runs"]}
    assert run_ids_a.isdisjoint(r["run_id"] for r in db["runs"])
    # Each conversation numbers its own evidence; b's E1 is its own result, not a's.
    assert da["runs"][0]["components"][0]["evidence_id"] == "E1"
    assert db["runs"][0]["components"][0]["evidence_id"] == "E1"
    assert {e["evidence_id"] for r in db["runs"] for e in r["trace"]["events"] if e["evidence_id"]} == {"E1"}


# --------------------------------------------------------------------------- rename


def test_rename(env):
    client, _, _ = env
    cid = new_conversation(client, "Old")
    r = client.patch(f"/api/conversations/{cid}", json={"title": "  Winter exposure  "})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Winter exposure"
    assert r.json()["updated_at"] >= r.json()["created_at"]
    assert detail(client, cid)["title"] == "Winter exposure"
    assert client.get("/api/conversations").json()[0]["title"] == "Winter exposure"
    for bad in ({"title": ""}, {"title": "   "}, {"title": "x" * 201}, {}, {"title": "ok", "extra": 1}):
        assert client.patch(f"/api/conversations/{cid}", json=bad).status_code == 422, bad


# --------------------------------------------------------------------------- delete


def test_delete_removes_only_that_conversation_and_keeps_the_source_cache(env):
    client, settings, log = env
    a, b = new_conversation(client, "a"), new_conversation(client, "b")
    ask(client, a, "Which distribution hubs are most at risk?")
    ask(client, b, "Which distribution hubs are most at risk?")
    b_before = detail(client, b)
    assert len(log) == 1  # FEMA fetched once, served from source_cache for b

    assert client.delete(f"/api/conversations/{a}").status_code == 204

    assert client.get(f"/api/conversations/{a}").status_code == 404
    assert [i["id"] for i in client.get("/api/conversations").json()] == [b]
    assert detail(client, b) == b_before
    with store.connect(settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs WHERE conversation_id = ?", (a,)).fetchone()[0] == 0
        assert (
            conn.execute("SELECT COUNT(*) FROM run_events WHERE conversation_id = ?", (a,)).fetchone()[0] == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM source_cache").fetchone()[0] > 0
    # A new conversation still uses the cached source data (no new FEMA request).
    c = new_conversation(client)
    assert ask(client, c, "Which distribution hubs are most at risk?")["status"] == "complete"
    assert len(log) == 1
    assert client.delete(f"/api/conversations/{a}").status_code == 404


# --------------------------------------------------------------------------- unknown ids


def test_unknown_conversation_is_404_everywhere(env):
    client, _, _ = env
    assert client.get("/api/conversations/nope").status_code == 404
    assert client.patch("/api/conversations/nope", json={"title": "x"}).status_code == 404
    assert client.delete("/api/conversations/nope").status_code == 404


# --------------------------------------------------------------------------- follow-up after reload (J5)


def test_follow_up_after_reload_works(tmp_path):
    """Close the app (as a browser close + server restart would), reopen on the same database, resume the
    conversation from its detail and ask a follow-up: history is restored and the earlier evidence is used
    with no new tool call or source request."""
    settings = Settings(db_path=tmp_path / "app.db")
    log: list[httpx.Request] = []
    with TestClient(create_app(settings, model=model_from(script), transport=fema_transport(log))) as client:
        cid = new_conversation(client, "Before reload")
        first = ask(client, cid, "Which distribution hubs are most at risk?")
    assert first["status"] == "complete" and len(log) == 1

    prompts_seen: list[list[str]] = []

    def recording(messages: list, info: AgentInfo) -> ModelResponse:
        prompts_seen.append(
            [
                p.content
                for m in messages
                if isinstance(m, ModelRequest)
                for p in m.parts
                if isinstance(p, UserPromptPart)
            ]
        )
        prompt, returned, retries = _turn(messages)
        return script(prompt, returned, info, retries)

    with TestClient(
        create_app(settings, model=FunctionModel(recording), transport=fema_transport(log))
    ) as client:
        resumed = detail(client, cid)
        assert [r["run_id"] for r in resumed["runs"]] == [first["run_id"]]
        assert resumed["runs"][0] == first
        follow_up = ask(client, cid, "Show only the top 3")

    assert follow_up["status"] == "complete", follow_up
    assert follow_up["seq"] == 2
    assert prompts_seen[0] == ["Which distribution hubs are most at risk?", "Show only the top 3"]  # history
    assert all(e["kind"] != "tool_call" for e in follow_up["trace"]["events"])  # earlier evidence used
    assert [r["hub_id"] for r in follow_up["components"][0]["rows"]] == GOLDEN[:3]
    first_values = [r["cells"] for r in first["components"][0]["rows"][:3]]
    assert [r["cells"] for r in follow_up["components"][0]["rows"]] == first_values
    assert len(log) == 1  # no new source request
