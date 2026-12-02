"""SQLite store: schema/migrations, run sequencing, conversation-scoped evidence ids, reuse, isolation."""

import sqlite3

import pytest

from app import store


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app.db"
    assert store.init_db(path) == len(store.MIGRATIONS)
    return path


def _evidence(db, run_id, conv_id, key="k1", summary="s"):
    return store.add_evidence(
        db,
        run_id=run_id,
        conversation_id=conv_id,
        name="rank_hubs",
        started_at=store.now_iso(),
        duration_ms=1,
        payload_json="{}",
        request_key=key,
        summary=summary,
        result_json_for=lambda eid: f'{{"evidence_id": "{eid}"}}',
    )


def test_init_is_idempotent_and_uses_wal(db):
    assert store.init_db(db) == len(store.MIGRATIONS)
    with store.connect(db) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"conversations", "runs", "run_events", "source_cache"} <= tables


def test_runs_are_sequenced_per_conversation(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    assert store.start_run(db, a.id, "q1")[1] == 1
    assert store.start_run(db, a.id, "q2")[1] == 2
    assert store.start_run(db, b.id, "q1")[1] == 1


def test_evidence_ids_are_conversation_scoped_and_isolated(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    ra, _ = store.start_run(db, a.id, "q")
    rb, _ = store.start_run(db, b.id, "q")
    assert _evidence(db, ra, a.id, "k1") == "E1"
    store.add_event(db, run_id=ra, conversation_id=a.id, kind="model_request", status="ok")
    assert _evidence(db, ra, a.id, "k2") == "E2"
    assert _evidence(db, rb, b.id, "k1") == "E1"
    assert store.get_evidence(db, a.id, ["E1", "E2"])["E2"] == '{"evidence_id": "E2"}'
    assert store.get_evidence(db, b.id, ["E2"]) == {}  # other conversation's E2 is invisible
    assert store.run_evidence_ids(db, ra) == ["E1", "E2"]
    assert [e for e, _ in store.evidence_index(db, a.id)] == ["E1", "E2"]
    assert [e["seq"] for e in store.list_events(db, ra)] == [1, 2, 3]


def test_reuse_lookup_is_conversation_scoped(db):
    a = store.create_conversation(db, "a")
    b = store.create_conversation(db, "b")
    ra, _ = store.start_run(db, a.id, "q")
    _evidence(db, ra, a.id, "same-key")
    assert store.find_reusable(db, a.id, "same-key")[0] == "E1"
    assert store.find_reusable(db, b.id, "same-key") is None


def test_history_and_finish_run(db):
    c = store.create_conversation(db, "c")
    r1, _ = store.start_run(db, c.id, "q1")
    store.finish_run(
        db,
        r1,
        status="complete",
        answer_json="{}",
        model_messages_json="[1]",
        model_id="m",
        usage_json=None,
        error_json=None,
    )
    r2, _ = store.start_run(db, c.id, "q2")
    store.finish_run(
        db,
        r2,
        status="failed",
        answer_json=None,
        model_messages_json=None,
        model_id="m",
        usage_json=None,
        error_json='{"code": "PROVIDER"}',
    )
    r3, _ = store.start_run(db, c.id, "q3")
    store.finish_run(
        db,
        r3,
        status="complete",
        answer_json="{}",
        model_messages_json="[3]",
        model_id="m",
        usage_json=None,
        error_json=None,
    )
    assert store.load_history(db, c.id) == ["[1]", "[3]"]
    assert store.load_history(db, c.id, max_runs=1) == ["[3]"]
    assert store.get_run(db, r2)["status"] == "failed"


def test_evidence_id_unique_constraint(db):
    c = store.create_conversation(db, "c")
    r, _ = store.start_run(db, c.id, "q")
    _evidence(db, r, c.id)
    with store.connect(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO run_events (id, run_id, conversation_id, seq, kind, status, evidence_id)"
            " VALUES ('x', ?, ?, 99, 'tool_call', 'ok', 'E1')",
            (r, c.id),
        )


def test_cascade_delete(db):
    c = store.create_conversation(db, "c")
    r, _ = store.start_run(db, c.id, "q")
    _evidence(db, r, c.id)
    with store.connect(db) as conn:
        conn.execute("DELETE FROM conversations WHERE id = ?", (c.id,))
        assert conn.execute("SELECT COUNT(*) FROM run_events").fetchone()[0] == 0


def test_cache_upsert(db):
    store.cache_put(
        db, key="k", source="s", request_json="{}", payload_json="1", dataset_version="v", fresh_until=None
    )
    store.cache_put(
        db, key="k", source="s", request_json="{}", payload_json="2", dataset_version="v", fresh_until=None
    )
    assert store.cache_get(db, "k")["payload_json"] == "2"
    assert store.cache_get(db, "missing") is None
