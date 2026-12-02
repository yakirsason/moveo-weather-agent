"""[M4] Conversation management in the store: list (order, summary, pagination), batched detail load,
rename, delete with cascade limited to one conversation, and a fixed number of SQL statements per action."""

from __future__ import annotations

import itertools
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from app import store


@pytest.fixture
def db(tmp_path, monkeypatch):
    """A fresh database and a strictly increasing clock (1 s per call), so ordering never depends on ties."""
    base = datetime(2026, 12, 2, tzinfo=UTC)
    ticks = itertools.count()
    monkeypatch.setattr(
        store,
        "now_iso",
        lambda: (base + timedelta(seconds=next(ticks))).isoformat(timespec="milliseconds"),
    )
    path = tmp_path / "app.db"
    store.init_db(path)
    return path


class _CountingConnection:
    """Records every statement the store sends (FK cascades run inside SQLite and are not statements)."""

    def __init__(self, conn: sqlite3.Connection, seen: list[str]) -> None:
        self._conn, self._seen = conn, seen

    def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
        self._seen.append(sql)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)


@pytest.fixture
def statements(monkeypatch) -> list[str]:
    """Every SQL statement the store executes after opening a connection (the connection PRAGMAs in
    `store.connect` are not counted)."""
    seen: list[str] = []
    real_connect = store.connect

    @contextmanager
    def counting(db_path) -> Iterator:
        with real_connect(db_path) as conn:
            yield _CountingConnection(conn, seen)

    monkeypatch.setattr(store, "connect", counting)
    return seen


def _populate(db, conversation_id: str, questions: list[str], *, with_events: bool = True) -> list[str]:
    run_ids = []
    for q in questions:
        run_id, _ = store.start_run(db, conversation_id, q)
        if with_events:
            store.add_event(
                db, run_id=run_id, conversation_id=conversation_id, kind="model_request", status="ok"
            )
            store.add_evidence(
                db,
                run_id=run_id,
                conversation_id=conversation_id,
                name="rank_hubs",
                started_at=store.now_iso(),
                duration_ms=1,
                payload_json="{}",
                request_key=f"{conversation_id}:{q}",
                summary="s",
                result_json_for=lambda eid: f'{{"evidence_id": "{eid}"}}',
            )
        store.finish_run(
            db,
            run_id,
            status="complete",
            answer_json=None,
            model_messages_json="[]",
            model_id="m",
            usage_json=None,
            error_json=None,
        )
        run_ids.append(run_id)
    return run_ids


def _count(db, sql: str, *args: object) -> int:
    with store.connect(db) as conn:
        return conn.execute(sql, args).fetchone()[0]


# --------------------------------------------------------------------------- list


def test_list_is_ordered_by_last_activity_with_summary(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    c = store.create_conversation(db, "c")
    *_, latest_run = _populate(db, a.id, ["first question", "latest question"])  # a: most recent activity

    items = store.list_conversations(db)

    assert [i.id for i in items] == [a.id, c.id, b.id]
    top = items[0]
    assert (top.title, top.run_count, top.last_question) == ("a", 2, "latest question")
    assert top.last_activity_at > top.created_at
    assert top.last_activity_at == store.get_run(db, latest_run)["started_at"]
    empty = items[1]
    assert (empty.run_count, empty.last_question, empty.last_activity_at) == (0, None, c.created_at)


def test_list_pagination(db):
    ids = [store.create_conversation(db, str(i)).id for i in range(5)]
    newest_first = list(reversed(ids))
    assert [i.id for i in store.list_conversations(db, limit=2)] == newest_first[:2]
    assert [i.id for i in store.list_conversations(db, limit=2, offset=2)] == newest_first[2:4]
    assert [i.id for i in store.list_conversations(db, limit=2, offset=4)] == newest_first[4:]
    assert store.list_conversations(db, limit=2, offset=5) == []


def test_list_preview_is_truncated(db):
    c = store.create_conversation(db, "c")
    _populate(db, c.id, ["x" * 500], with_events=False)
    preview = store.list_conversations(db)[0].last_question
    assert preview is not None
    assert len(preview) == store.QUESTION_PREVIEW_CHARS and preview.endswith("…")


# --------------------------------------------------------------------------- detail (batched)


def test_load_conversation_runs_batches_runs_events_and_evidence(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    runs_a = _populate(db, a.id, ["q1", "q2", "q3"])
    _populate(db, b.id, ["other"])

    loaded = store.load_conversation_runs(db, a.id)

    assert loaded is not None and loaded.conversation == store.get_conversation(db, a.id)
    assert [r["id"] for r in loaded.runs] == runs_a
    assert [r["seq"] for r in loaded.runs] == [1, 2, 3]
    # The loaded object answers the same reads presentation makes against the store, without SQL.
    for run_id in runs_a:
        expected = store.get_run(db, run_id)
        assert {k: loaded.get_run(db, run_id)[k] for k in expected.keys()} == dict(expected)
        assert loaded.run_evidence_ids(db, run_id) == store.run_evidence_ids(db, run_id)
        expected_events = store.list_events(db, run_id)
        columns = expected_events[0].keys()  # the loaded rows carry the same columns (and a few more)
        assert [{k: e[k] for k in columns} for e in loaded.list_events(db, run_id)] == [
            dict(e) for e in expected_events
        ]
    assert loaded.get_evidence(db, a.id, ["E1", "E3", "E9"]) == store.get_evidence(
        db, a.id, ["E1", "E3", "E9"]
    )
    # Isolation: nothing of conversation b is visible through a's detail.
    assert loaded.get_evidence(db, b.id, ["E1"]) == {}
    assert loaded.get_run(db, store.load_conversation_runs(db, b.id).runs[0]["id"]) is None


def test_load_conversation_runs_empty_and_unknown(db):
    c = store.create_conversation(db, "c")
    loaded = store.load_conversation_runs(db, c.id)
    assert loaded is not None and loaded.runs == [] and loaded.conversation.title == "c"
    assert store.load_conversation_runs(db, "missing") is None


# --------------------------------------------------------------------------- rename


def test_rename(db):
    a = store.create_conversation(db, "old")
    b = store.create_conversation(db, "b")
    renamed = store.rename_conversation(db, a.id, "New title")
    assert renamed is not None
    assert (renamed.id, renamed.title, renamed.created_at) == (a.id, "New title", a.created_at)
    assert renamed.updated_at > a.updated_at
    assert store.get_conversation(db, a.id) == renamed
    assert store.get_conversation(db, b.id).title == "b"
    # Renaming is not activity: the list order is unchanged (b was created later).
    assert [i.id for i in store.list_conversations(db)] == [b.id, a.id]
    assert store.rename_conversation(db, "missing", "x") is None


# --------------------------------------------------------------------------- delete


def test_delete_cascades_to_only_that_conversation(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    _populate(db, a.id, ["q1", "q2"])
    runs_b = _populate(db, b.id, ["q1"])
    store.cache_put(
        db,
        key="fema:1",
        source="fema",
        request_json="{}",
        payload_json="{}",
        dataset_version="v",
        fresh_until=None,
    )
    with store.connect(db) as conn:  # the cascade depends on this per-connection setting
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    events_b_before = _count(db, "SELECT COUNT(*) FROM run_events WHERE conversation_id = ?", b.id)

    assert store.delete_conversation(db, a.id) is True

    assert store.get_conversation(db, a.id) is None
    assert _count(db, "SELECT COUNT(*) FROM runs WHERE conversation_id = ?", a.id) == 0
    assert _count(db, "SELECT COUNT(*) FROM run_events WHERE conversation_id = ?", a.id) == 0
    # The other conversation, its runs, events and evidence, and the source cache are untouched.
    assert store.get_conversation(db, b.id) is not None
    assert [r["id"] for r in store.load_conversation_runs(db, b.id).runs] == runs_b
    assert _count(db, "SELECT COUNT(*) FROM run_events WHERE conversation_id = ?", b.id) == events_b_before
    assert store.get_evidence(db, b.id, ["E1"]) == {"E1": '{"evidence_id": "E1"}'}
    assert store.cache_get(db, "fema:1") is not None
    assert store.delete_conversation(db, a.id) is False


def test_new_conversation_after_delete_starts_fresh(db):
    a = store.create_conversation(db, "a")
    _populate(db, a.id, ["q"])
    store.delete_conversation(db, a.id)
    c = store.create_conversation(db, "c")
    run_id, seq = store.start_run(db, c.id, "q")
    assert seq == 1
    assert store.find_reusable(db, c.id, f"{a.id}:q") is None
    assert store.run_evidence_ids(db, run_id) == []


# --------------------------------------------------------------------------- query counts (no N+1)


@pytest.mark.parametrize("runs", [1, 6])
def test_statement_count_is_fixed_per_action(db, statements, runs):
    c = store.create_conversation(db, "c")
    for i in range(4):
        _populate(db, store.create_conversation(db, f"other {i}").id, ["q"] * runs)
    _populate(db, c.id, [f"q{i}" for i in range(runs)])

    def count(action) -> int:
        statements.clear()
        action()
        return len(statements)

    assert count(lambda: store.list_conversations(db)) == 1
    assert count(lambda: store.load_conversation_runs(db, c.id)) == 2  # runs (with conversation) + events
    assert count(lambda: store.load_conversation_runs(db, "missing")) == 1
    assert count(lambda: store.rename_conversation(db, c.id, "t")) == 1
    assert count(lambda: store.delete_conversation(db, c.id)) == 1
