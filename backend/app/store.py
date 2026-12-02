"""SQLite persistence (stdlib sqlite3). All SQL lives here, in small named functions.

Schema: docs/architecture.md §6 (approved C2 + C10 + C11). Each function opens a short connection;
callers in async code run these through `anyio.to_thread.run_sync`.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS: list[str] = [
    # v1 - core schema (C2 + C10). Never edit an applied migration; append new ones.
    """
    CREATE TABLE conversations (
      id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE runs (
      id TEXT PRIMARY KEY,
      conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
      seq INTEGER NOT NULL, user_text TEXT NOT NULL, status TEXT NOT NULL,
      answer_json TEXT, model_messages_json TEXT, model_id TEXT, usage_json TEXT, error_json TEXT,
      started_at TEXT NOT NULL, finished_at TEXT,
      UNIQUE (conversation_id, seq));
    CREATE TABLE run_events (
      id TEXT PRIMARY KEY,
      run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
      conversation_id TEXT NOT NULL, seq INTEGER NOT NULL,
      kind TEXT NOT NULL, name TEXT, status TEXT NOT NULL,
      started_at TEXT, duration_ms INTEGER, payload_json TEXT, error TEXT,
      evidence_id TEXT, request_key TEXT, result_json TEXT, summary TEXT,
      UNIQUE (run_id, seq),
      UNIQUE (conversation_id, evidence_id));
    CREATE INDEX run_events_evidence ON run_events (conversation_id, evidence_id);
    CREATE INDEX run_events_reuse ON run_events (conversation_id, request_key);
    CREATE INDEX runs_by_conversation ON runs (conversation_id, seq);
    CREATE TABLE source_cache (
      key TEXT PRIMARY KEY, source TEXT NOT NULL, request_json TEXT NOT NULL, payload_json TEXT NOT NULL,
      dataset_version TEXT, fetched_at TEXT NOT NULL, fresh_until TEXT);
    """,
]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path, timeout=5, isolation_level=None)  # autocommit; explicit BEGIN when needed
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Path) -> int:
    """Create or migrate the database. Returns the schema version."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for index, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in (s.strip() for s in sql.split(";")):
                    if statement:
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {index}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return conn.execute("PRAGMA user_version").fetchone()[0]


# --------------------------------------------------------------------------- conversations and runs


@dataclass(frozen=True)
class ConversationRow:
    id: str
    title: str
    created_at: str
    updated_at: str


def create_conversation(db_path: Path, title: str) -> ConversationRow:
    ts = now_iso()
    row = ConversationRow(id=uuid.uuid4().hex, title=title, created_at=ts, updated_at=ts)
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (row.id, row.title, row.created_at, row.updated_at),
        )
    return row


def get_conversation(db_path: Path, conversation_id: str) -> ConversationRow | None:
    with connect(db_path) as conn:
        r = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return ConversationRow(**dict(r)) if r else None


def start_run(db_path: Path, conversation_id: str, user_text: str) -> tuple[str, int]:
    run_id = uuid.uuid4().hex
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM runs WHERE conversation_id = ?", (conversation_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO runs (id, conversation_id, seq, user_text, status, started_at) VALUES (?, ?, ?, ?,"
            " ?, ?)",
            (run_id, conversation_id, seq, user_text, "running", now_iso()),
        )
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conversation_id))
        conn.execute("COMMIT")
    return run_id, seq


def finish_run(
    db_path: Path,
    run_id: str,
    *,
    status: str,
    answer_json: str | None,
    model_messages_json: str | None,
    model_id: str | None,
    usage_json: str | None,
    error_json: str | None,
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE runs SET status = ?, answer_json = ?, model_messages_json = ?, model_id = ?, usage_json"
            " = ?,"
            " error_json = ?, finished_at = ? WHERE id = ?",
            (status, answer_json, model_messages_json, model_id, usage_json, error_json, now_iso(), run_id),
        )


def get_run(db_path: Path, run_id: str) -> sqlite3.Row | None:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def load_history(db_path: Path, conversation_id: str, max_runs: int = 20) -> list[str]:
    """Model-message JSON of earlier runs (oldest first), one query."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT model_messages_json FROM (SELECT seq, model_messages_json FROM runs WHERE"
            " conversation_id = ?"
            " AND model_messages_json IS NOT NULL ORDER BY seq DESC LIMIT ?) ORDER BY seq",
            (conversation_id, max_runs),
        ).fetchall()
    return [r[0] for r in rows]


# --------------------------------------------------------------------------- conversations (M4)
# Sidebar list, resume (batched detail), rename, delete. Fixed statement counts per action, no N+1:
#   list = 1 · detail = 2 (runs joined to the conversation; all of its events incl. evidence) · rename = 1 ·
#   delete = 1 (the FK cascade conversations -> runs -> run_events needs `PRAGMA foreign_keys = ON`, set in
#   `connect`; source_cache and other conversations are never touched).

QUESTION_PREVIEW_CHARS = 120


@dataclass(frozen=True)
class ConversationSummaryRow:
    id: str
    title: str
    created_at: str
    updated_at: str
    last_activity_at: str
    run_count: int
    last_question: str | None


def _preview(text: str | None) -> str | None:
    if text is None or len(text) <= QUESTION_PREVIEW_CHARS:
        return text
    return text[: QUESTION_PREVIEW_CHARS - 1].rstrip() + "…"


def list_conversations(db_path: Path, limit: int = 50, offset: int = 0) -> list[ConversationSummaryRow]:
    """Newest activity first (latest run start, else creation); ties broken by insertion order."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT c.id, c.title, c.created_at, c.updated_at, COUNT(r.id) AS run_count,"
            " COALESCE(MAX(r.started_at), c.created_at) AS last_activity_at,"
            " (SELECT l.user_text FROM runs l WHERE l.conversation_id = c.id ORDER BY l.seq DESC LIMIT 1)"
            " AS last_question"
            " FROM conversations c LEFT JOIN runs r ON r.conversation_id = c.id"
            " GROUP BY c.id ORDER BY last_activity_at DESC, c.rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [
        ConversationSummaryRow(
            id=r["id"],
            title=r["title"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            last_activity_at=r["last_activity_at"],
            run_count=r["run_count"],
            last_question=_preview(r["last_question"]),
        )
        for r in rows
    ]


@dataclass(frozen=True)
class ConversationRuns:
    """One conversation's runs (ordered by seq), trace events and evidence, loaded in two statements.

    Its read methods mirror the module functions `get_run`, `get_evidence`, `run_evidence_ids` and
    `list_events` (same signatures, `db_path` ignored), so `presentation.build_run_view` can build every
    RunView of the conversation from memory. Reads stay scoped to this conversation (isolation)."""

    conversation: ConversationRow
    runs: list[sqlite3.Row]
    events_by_run: dict[str, list[sqlite3.Row]]
    evidence: dict[str, str]  # evidence_id -> result_json

    def get_run(self, db_path: Path, run_id: str) -> sqlite3.Row | None:
        return next((r for r in self.runs if r["id"] == run_id), None)

    def get_evidence(self, db_path: Path, conversation_id: str, evidence_ids: list[str]) -> dict[str, str]:
        if conversation_id != self.conversation.id:
            return {}
        return {e: self.evidence[e] for e in evidence_ids if e in self.evidence}

    def run_evidence_ids(self, db_path: Path, run_id: str) -> list[str]:
        return [e["evidence_id"] for e in self.events_by_run.get(run_id, []) if e["evidence_id"] is not None]

    def list_events(self, db_path: Path, run_id: str) -> list[sqlite3.Row]:
        return self.events_by_run.get(run_id, [])


def load_conversation_runs(db_path: Path, conversation_id: str) -> ConversationRuns | None:
    """Everything needed to rebuild a conversation's RunViews: 2 statements, 1 for an unknown id."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT c.id AS c_id, c.title AS c_title, c.created_at AS c_created_at,"
            " c.updated_at AS c_updated_at, r.*"
            " FROM conversations c LEFT JOIN runs r ON r.conversation_id = c.id"
            " WHERE c.id = ? ORDER BY r.seq",
            (conversation_id,),
        ).fetchall()
        if not rows:
            return None
        events = conn.execute(
            "SELECT run_id, seq, kind, name, status, started_at, duration_ms, payload_json, error,"
            " evidence_id, result_json FROM run_events WHERE conversation_id = ? ORDER BY run_id, seq",
            (conversation_id,),
        ).fetchall()
    first = rows[0]
    conversation = ConversationRow(
        id=first["c_id"],
        title=first["c_title"],
        created_at=first["c_created_at"],
        updated_at=first["c_updated_at"],
    )
    runs = [r for r in rows if r["id"] is not None]
    known = {r["id"] for r in runs}
    events_by_run: dict[str, list[sqlite3.Row]] = {}
    evidence: dict[str, str] = {}
    for e in events:
        if e["run_id"] not in known:  # a run that started after the first statement
            continue
        events_by_run.setdefault(e["run_id"], []).append(e)
        if e["evidence_id"] is not None:
            evidence[e["evidence_id"]] = e["result_json"]
    return ConversationRuns(
        conversation=conversation, runs=runs, events_by_run=events_by_run, evidence=evidence
    )


def rename_conversation(db_path: Path, conversation_id: str, title: str) -> ConversationRow | None:
    with connect(db_path) as conn:
        rows = conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?"
            " RETURNING id, title, created_at, updated_at",
            (title, now_iso(), conversation_id),
        ).fetchall()
    return ConversationRow(**dict(rows[0])) if rows else None


def delete_conversation(db_path: Path, conversation_id: str) -> bool:
    """Delete one conversation; its runs and run_events (trace + evidence) go by FK cascade."""
    with connect(db_path) as conn:
        deleted = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount
    return deleted > 0


# --------------------------------------------------------------------------- run events (trace + evidence)


def add_event(
    db_path: Path,
    *,
    run_id: str,
    conversation_id: str,
    kind: str,
    status: str,
    name: str | None = None,
    started_at: str | None = None,
    duration_ms: int | None = None,
    payload_json: str | None = None,
    error: str | None = None,
) -> str:
    """Append a trace event. Evidence-bearing events use `add_evidence`; a 'reused' tool event records the
    evidence id it points at inside `payload_json`, never in the evidence_id column."""
    event_id = uuid.uuid4().hex
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM run_events WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO run_events (id, run_id, conversation_id, seq, kind, name, status, started_at,"
            " duration_ms,"
            " payload_json, error, evidence_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                event_id,
                run_id,
                conversation_id,
                seq,
                kind,
                name,
                status,
                started_at,
                duration_ms,
                payload_json,
                error,
            ),
        )
        conn.execute("COMMIT")
    return event_id


def add_evidence(
    db_path: Path,
    *,
    run_id: str,
    conversation_id: str,
    name: str,
    started_at: str,
    duration_ms: int,
    payload_json: str,
    request_key: str,
    summary: str,
    result_json_for: Callable[[str], str],
) -> str:
    """Store a successful tool result as immutable evidence; assigns the next conversation-scoped E#.

    `result_json_for(evidence_id)` renders the stored result so it embeds its own id.
    """
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        count = conn.execute(
            "SELECT COUNT(*) FROM run_events WHERE conversation_id = ? AND evidence_id IS NOT NULL",
            (conversation_id,),
        ).fetchone()[0]
        evidence_id = f"E{count + 1}"
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM run_events WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        result_json = result_json_for(evidence_id)
        conn.execute(
            "INSERT INTO run_events (id, run_id, conversation_id, seq, kind, name, status, started_at,"
            " duration_ms,"
            " payload_json, evidence_id, request_key, result_json, summary)"
            " VALUES (?, ?, ?, ?, 'tool_call', ?, 'ok', ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid.uuid4().hex,
                run_id,
                conversation_id,
                seq,
                name,
                started_at,
                duration_ms,
                payload_json,
                evidence_id,
                request_key,
                result_json,
                summary,
            ),
        )
        conn.execute("COMMIT")
    return evidence_id


def find_reusable(db_path: Path, conversation_id: str, request_key: str) -> tuple[str, str] | None:
    """(evidence_id, result_json) of an identical earlier request in this conversation, if any."""
    with connect(db_path) as conn:
        r = conn.execute(
            "SELECT evidence_id, result_json FROM run_events WHERE conversation_id = ? AND request_key = ?"
            " AND evidence_id IS NOT NULL ORDER BY seq LIMIT 1",
            (conversation_id, request_key),
        ).fetchone()
    return (r[0], r[1]) if r else None


def get_evidence(db_path: Path, conversation_id: str, evidence_ids: list[str]) -> dict[str, str]:
    """evidence_id -> result_json, scoped to one conversation (isolation)."""
    if not evidence_ids:
        return {}
    placeholders = ",".join("?" for _ in evidence_ids)
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT evidence_id, result_json FROM run_events WHERE conversation_id = ? AND evidence_id IN"
            f" ({placeholders})",
            (conversation_id, *evidence_ids),
        ).fetchall()
    return {r[0]: r[1] for r in rows}


def run_evidence_ids(db_path: Path, run_id: str) -> list[str]:
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT evidence_id FROM run_events WHERE run_id = ? AND evidence_id IS NOT NULL ORDER BY seq",
            (run_id,),
        ).fetchall()
    return [r[0] for r in rows]


def evidence_index(db_path: Path, conversation_id: str, limit: int = 20) -> list[tuple[str, str]]:
    """Latest evidence of a conversation as (evidence_id, summary), newest last."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT evidence_id, summary FROM (SELECT evidence_id, summary, rowid AS r FROM run_events"
            " WHERE conversation_id = ? AND evidence_id IS NOT NULL ORDER BY r DESC LIMIT ?) ORDER BY r",
            (conversation_id, limit),
        ).fetchall()
    return [(r[0], r[1]) for r in rows]


def list_events(db_path: Path, run_id: str) -> list[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute(
            "SELECT seq, kind, name, status, started_at, duration_ms, payload_json, error, evidence_id"
            " FROM run_events WHERE run_id = ? ORDER BY seq",
            (run_id,),
        ).fetchall()


# --------------------------------------------------------------------------- source cache


def cache_get(db_path: Path, key: str) -> sqlite3.Row | None:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM source_cache WHERE key = ?", (key,)).fetchone()


def cache_put(
    db_path: Path,
    *,
    key: str,
    source: str,
    request_json: str,
    payload_json: str,
    dataset_version: str | None,
    fresh_until: str | None,
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO source_cache (key, source, request_json, payload_json, dataset_version,"
            " fetched_at, fresh_until)"
            " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET request_json ="
            " excluded.request_json,"
            " payload_json = excluded.payload_json, dataset_version = excluded.dataset_version,"
            " fetched_at = excluded.fetched_at, fresh_until = excluded.fresh_until",
            (key, source, request_json, payload_json, dataset_version, now_iso(), fresh_until),
        )
