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
    # ----- hubs (M7, D26): current hub records + append-only revision history. Independent of other
    # migrations (IF NOT EXISTS), so its position in this list can change when branches are merged.
    """
    CREATE TABLE IF NOT EXISTS hubs (
      id TEXT PRIMARY KEY, revision INTEGER NOT NULL, name TEXT NOT NULL,
      lat REAL NOT NULL, lon REAL NOT NULL, county_fips TEXT NOT NULL, county_name TEXT NOT NULL,
      state TEXT NOT NULL, census_region TEXT NOT NULL, census_division TEXT NOT NULL, timezone TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('active', 'archived')),
      resolution_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS hub_revisions (
      hub_id TEXT NOT NULL REFERENCES hubs(id), revision INTEGER NOT NULL, name TEXT NOT NULL,
      lat REAL NOT NULL, lon REAL NOT NULL, county_fips TEXT NOT NULL, county_name TEXT NOT NULL,
      state TEXT NOT NULL, census_region TEXT NOT NULL, census_division TEXT NOT NULL, timezone TEXT NOT NULL,
      resolution_json TEXT, created_at TEXT NOT NULL,
      PRIMARY KEY (hub_id, revision));
    """,
    # ----- alerts (D70, bonus A1): per-rule check state, the last good snapshot per (rule, hub) and the alert
    # events. Independent of the other tables and of conversations (IF NOT EXISTS, like the hubs migration).
    """
    CREATE TABLE IF NOT EXISTS alert_rule_state (
      rule_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
      last_checked_at TEXT, last_status TEXT, last_detail TEXT,
      last_good_at TEXT, metric_json TEXT);
    CREATE TABLE IF NOT EXISTS alert_snapshots (
      rule_id TEXT NOT NULL, hub_id TEXT NOT NULL, hub_name TEXT NOT NULL, revision INTEGER NOT NULL,
      status TEXT NOT NULL, value REAL, display TEXT NOT NULL, rank INTEGER, ranked_of INTEGER NOT NULL,
      comparable INTEGER NOT NULL, state_json TEXT NOT NULL, checked_at TEXT NOT NULL,
      PRIMARY KEY (rule_id, hub_id));
    CREATE TABLE IF NOT EXISTS alert_events (
      id TEXT PRIMARY KEY, rule_id TEXT NOT NULL, checked_at TEXT NOT NULL, hub_id TEXT NOT NULL,
      changes TEXT NOT NULL, event_json TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS alert_events_recent ON alert_events (checked_at, rule_id);
    """,
]


class RunMissingError(LookupError):
    """The run (or its conversation) no longer exists: the conversation was deleted while a question was
    running (D40, proposed option b). Raised instead of a foreign-key error so the agent can stop cleanly."""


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
        exists, seq = conn.execute(
            "SELECT (SELECT COUNT(*) FROM conversations WHERE id = ?), COALESCE(MAX(seq), 0) + 1 FROM runs"
            " WHERE conversation_id = ?",
            (conversation_id, conversation_id),
        ).fetchone()
        if not exists:
            conn.execute("ROLLBACK")
            raise RunMissingError(f"conversation {conversation_id} does not exist")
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
) -> bool:
    """False when the run no longer exists (its conversation was deleted while it ran, D40)."""
    with connect(db_path) as conn:
        return (
            conn.execute(
                "UPDATE runs SET status = ?, answer_json = ?, model_messages_json = ?, model_id = ?,"
                " usage_json = ?, error_json = ?, finished_at = ? WHERE id = ?",
                (
                    status,
                    answer_json,
                    model_messages_json,
                    model_id,
                    usage_json,
                    error_json,
                    now_iso(),
                    run_id,
                ),
            ).rowcount
            > 0
        )


def fail_interrupted_runs(db_path: Path, error_json: str) -> int:
    """[M9, D72] At startup: runs still `running` were cut off by a crash or restart (no other process
    shares the database, docs/deploy.md), so mark them `failed` with `error_json`. One statement; returns the
    number of runs marked."""
    with connect(db_path) as conn:
        return conn.execute(
            "UPDATE runs SET status = 'failed', error_json = ?, finished_at = ? WHERE status = 'running'",
            (error_json, now_iso()),
        ).rowcount


def get_run(db_path: Path, run_id: str) -> sqlite3.Row | None:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def running_run(db_path: Path, conversation_id: str) -> tuple[bool, tuple[str, str] | None]:
    """[M12, D74 U21] (conversation exists, its latest still-running run's id and started_at). One
    read-only statement, scoped to this conversation."""
    with connect(db_path) as conn:
        exists, run_id, started_at = conn.execute(
            "SELECT (SELECT COUNT(*) FROM conversations WHERE id = ?), r.id, r.started_at FROM (SELECT 1)"
            " LEFT JOIN (SELECT id, started_at FROM runs WHERE conversation_id = ? AND status = 'running'"
            " ORDER BY seq DESC LIMIT 1) AS r",
            (conversation_id, conversation_id),
        ).fetchone()
    return bool(exists), (run_id, started_at) if run_id else None


def load_history(db_path: Path, conversation_id: str, max_runs: int = 20) -> list[str]:
    """Model-message JSON of earlier runs (oldest first), one query."""
    return [h.messages_json for h in load_history_runs(db_path, conversation_id, max_runs)]


@dataclass(frozen=True)
class HistoryRun:
    status: str  # complete | partial | failed (running only for a run still in flight)
    messages_json: str


def load_history_runs(db_path: Path, conversation_id: str, max_runs: int = 20) -> list[HistoryRun]:
    """Model messages of the latest `max_runs` earlier runs with their status (oldest first), one query.
    Partial and failed runs keep the messages they produced (§5.6), so a follow-up can continue."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT status, model_messages_json FROM (SELECT seq, status, model_messages_json FROM runs"
            " WHERE conversation_id = ? AND model_messages_json IS NOT NULL ORDER BY seq DESC LIMIT ?)"
            " ORDER BY seq",
            (conversation_id, max_runs),
        ).fetchall()
    return [HistoryRun(status=r[0], messages_json=r[1]) for r in rows]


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


def _next_event_seq(conn: sqlite3.Connection, run_id: str) -> int:
    """Next event seq of a run, inside the caller's transaction. One statement that also checks the run still
    exists, so an event for a deleted run raises RunMissingError (D40) rather than a foreign-key error."""
    exists, seq = conn.execute(
        "SELECT (SELECT COUNT(*) FROM runs WHERE id = ?), COALESCE(MAX(seq), 0) + 1 FROM run_events"
        " WHERE run_id = ?",
        (run_id, run_id),
    ).fetchone()
    if not exists:
        conn.execute("ROLLBACK")
        raise RunMissingError(f"run {run_id} no longer exists")
    return seq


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
        seq = _next_event_seq(conn, run_id)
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
    status: str = "ok",
) -> str:
    """Store a tool result as immutable evidence; assigns the next conversation-scoped E#.

    `result_json_for(evidence_id)` renders the stored result so it embeds its own id. `status` is 'ok', or
    [M5b] 'partial' / 'failed' when a source failed for some or all hubs (such evidence is never reused).
    """
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        count = conn.execute(
            "SELECT COUNT(*) FROM run_events WHERE conversation_id = ? AND evidence_id IS NOT NULL",
            (conversation_id,),
        ).fetchone()[0]
        evidence_id = f"E{count + 1}"
        seq = _next_event_seq(conn, run_id)
        result_json = result_json_for(evidence_id)
        conn.execute(
            "INSERT INTO run_events (id, run_id, conversation_id, seq, kind, name, status, started_at,"
            " duration_ms,"
            " payload_json, evidence_id, request_key, result_json, summary)"
            " VALUES (?, ?, ?, ?, 'tool_call', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid.uuid4().hex,
                run_id,
                conversation_id,
                seq,
                name,
                status,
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
    """(evidence_id, result_json) of an identical earlier request in this conversation, if any. [M5b] Only
    complete results are reused: evidence whose source failed for some hubs ('partial' / 'failed') is fetched
    again, so "try again later" can succeed (D27: compatible results are reused)."""
    with connect(db_path) as conn:
        r = conn.execute(
            "SELECT evidence_id, result_json FROM run_events WHERE conversation_id = ? AND request_key = ?"
            " AND evidence_id IS NOT NULL AND status = 'ok' ORDER BY seq LIMIT 1",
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


# --------------------------------------------------------------------------- hubs (M7, D26)
# Owned by the hub-management track. Every action is a fixed number of statements: the registry is held
# in memory by `hubs.py` and reloaded with one `list_hubs` query after each change.

_HUB_FIELDS = (
    "id",
    "revision",
    "name",
    "lat",
    "lon",
    "county_fips",
    "county_name",
    "state",
    "census_region",
    "census_division",
    "timezone",
    "status",
    "resolution_json",
    "created_at",
    "updated_at",
)
_REVISION_FIELDS = (
    "hub_id",
    "revision",
    "name",
    "lat",
    "lon",
    "county_fips",
    "county_name",
    "state",
    "census_region",
    "census_division",
    "timezone",
    "resolution_json",
    "created_at",
)


@dataclass(frozen=True)
class HubRow:
    id: str
    revision: int
    name: str
    lat: float
    lon: float
    county_fips: str
    county_name: str
    state: str
    census_region: str
    census_division: str
    timezone: str
    status: str
    resolution_json: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class HubRevisionRow:
    hub_id: str
    revision: int
    name: str
    lat: float
    lon: float
    county_fips: str
    county_name: str
    state: str
    census_region: str
    census_division: str
    timezone: str
    resolution_json: str | None
    created_at: str


class HubConflictError(RuntimeError):
    """The hub changed (or does not exist) since the caller read it: optimistic revision check failed."""


def _hub_values(row: HubRow) -> tuple:
    return tuple(getattr(row, f) for f in _HUB_FIELDS)


def _revision_values(row: HubRow) -> tuple:
    return (
        row.id,
        row.revision,
        row.name,
        row.lat,
        row.lon,
        row.county_fips,
        row.county_name,
        row.state,
        row.census_region,
        row.census_division,
        row.timezone,
        row.resolution_json,
        row.updated_at,
    )


_INSERT_HUB = f"INSERT INTO hubs ({', '.join(_HUB_FIELDS)}) VALUES ({', '.join('?' for _ in _HUB_FIELDS)})"
_INSERT_REVISION = (
    f"INSERT INTO hub_revisions ({', '.join(_REVISION_FIELDS)})"
    f" VALUES ({', '.join('?' for _ in _REVISION_FIELDS)})"
)


def seed_hubs(db_path: Path, rows: list[HubRow]) -> int:
    """Insert the seed hubs only when the table is empty (first start). Returns the number inserted.
    Statements: 1 count + 2 batched inserts, in one transaction."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("SELECT COUNT(*) FROM hubs").fetchone()[0]:
                conn.execute("COMMIT")
                return 0
            conn.executemany(_INSERT_HUB, [_hub_values(r) for r in rows])
            conn.executemany(_INSERT_REVISION, [_revision_values(r) for r in rows])
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return len(rows)


def list_hubs(db_path: Path) -> list[HubRow]:
    """Every hub (active and archived), one query."""
    with connect(db_path) as conn:
        rows = conn.execute(f"SELECT {', '.join(_HUB_FIELDS)} FROM hubs ORDER BY id").fetchall()
    return [HubRow(**dict(r)) for r in rows]


def insert_hub(db_path: Path, row: HubRow) -> None:
    """Create a hub at its first revision (hub + revision history, one transaction)."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(_INSERT_HUB, _hub_values(row))
            conn.execute(_INSERT_REVISION, _revision_values(row))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def update_hub(db_path: Path, row: HubRow, *, expected_revision: int) -> None:
    """Store `row` as the hub's new revision if it is still at `expected_revision` and active."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                "UPDATE hubs SET revision = ?, name = ?, lat = ?, lon = ?, county_fips = ?, county_name = ?,"
                " state = ?, census_region = ?, census_division = ?, timezone = ?, resolution_json = ?,"
                " updated_at = ? WHERE id = ? AND revision = ? AND status = 'active'",
                (
                    row.revision,
                    row.name,
                    row.lat,
                    row.lon,
                    row.county_fips,
                    row.county_name,
                    row.state,
                    row.census_region,
                    row.census_division,
                    row.timezone,
                    row.resolution_json,
                    row.updated_at,
                    row.id,
                    expected_revision,
                ),
            )
            if cursor.rowcount != 1:
                raise HubConflictError(f"hub {row.id!r} is not active at revision {expected_revision}")
            conn.execute(_INSERT_REVISION, _revision_values(row))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def archive_hub(db_path: Path, hub_id: str) -> bool:
    """Mark a hub archived (its revisions and all evidence are untouched). False if it is not active."""
    with connect(db_path) as conn:
        cursor = conn.execute(
            "UPDATE hubs SET status = 'archived', updated_at = ? WHERE id = ? AND status = 'active'",
            (now_iso(), hub_id),
        )
        return cursor.rowcount == 1


def restore_hub(db_path: Path, row: HubRow, *, expected_revision: int) -> None:
    """[M7b, D44] Reactivate an archived hub as `row` (revision n+1, same id and location) if it is still
    archived at `expected_revision`. Statements: 1 update + 1 revision insert, in one transaction."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                "UPDATE hubs SET status = 'active', revision = ?, resolution_json = ?, updated_at = ?"
                " WHERE id = ? AND revision = ? AND status = 'archived'",
                (row.revision, row.resolution_json, row.updated_at, row.id, expected_revision),
            )
            if cursor.rowcount != 1:
                raise HubConflictError(f"hub {row.id!r} is not archived at revision {expected_revision}")
            conn.execute(_INSERT_REVISION, _revision_values(row))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def list_hub_revisions(db_path: Path, hub_id: str) -> list[HubRevisionRow]:
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {', '.join(_REVISION_FIELDS)} FROM hub_revisions WHERE hub_id = ? ORDER BY revision",
            (hub_id,),
        ).fetchall()
    return [HubRevisionRow(**dict(r)) for r in rows]


def copy_source_cache(src_db: Path, dst_db: Path) -> int:
    """[M8] Copy every source-cache row of `src_db` into `dst_db` (an initialised database); returns the
    number of rows copied. Lets the evaluation runner start from a fresh database with a warm cache."""
    with connect(dst_db) as conn:
        conn.execute("ATTACH DATABASE ? AS src", (str(src_db),))
        try:
            return conn.execute(
                "INSERT OR REPLACE INTO source_cache (key, source, request_json, payload_json,"
                " dataset_version, fetched_at, fresh_until) SELECT key, source, request_json, payload_json,"
                " dataset_version, fetched_at, fresh_until FROM src.source_cache"
            ).rowcount
        finally:
            conn.execute("DETACH DATABASE src")


# --------------------------------------------------------------------------- alerts (D70, bonus A1)
# Owned by the alerts track (`app/alerts.py` builds the rows; this module only stores them). Fixed statement
# counts per action:
#   check (good)   = 6 in one transaction: read state, read snapshots, upsert state, delete the rule's
#                    snapshots, insert snapshots (batched), insert events (batched). The comparison runs
#                    inside the transaction, so two processes checking at once never alert twice;
#   check (failed) = 1: the state's last-check fields are updated; snapshots and events are untouched;
#   load state     = 2 (states, snapshots) · recent events = 1.


@dataclass(frozen=True)
class AlertRuleStateRow:
    rule_id: str
    fingerprint: str
    last_checked_at: str | None
    last_status: str | None
    last_detail: str | None
    last_good_at: str | None
    metric_json: str | None


@dataclass(frozen=True)
class AlertSnapshotRow:
    rule_id: str
    hub_id: str
    hub_name: str
    revision: int
    status: str
    value: float | None
    display: str
    rank: int | None
    ranked_of: int
    comparable: bool
    state_json: str  # the full typed state (contracts.AlertHubState)
    checked_at: str


@dataclass(frozen=True)
class AlertEventRow:
    id: str
    rule_id: str
    checked_at: str
    hub_id: str
    changes: str  # comma-separated change kinds
    event_json: str  # contracts.AlertEvent


@dataclass(frozen=True)
class AlertCheckWrite:
    """What one good check stores: the rule's new snapshot (replaces the old one) and its alert events."""

    status: str
    detail: str | None
    metric_json: str
    snapshots: list[AlertSnapshotRow]
    events: list[AlertEventRow]


_SNAPSHOT_FIELDS = (
    "rule_id",
    "hub_id",
    "hub_name",
    "revision",
    "status",
    "value",
    "display",
    "rank",
    "ranked_of",
    "comparable",
    "state_json",
    "checked_at",
)
_EVENT_FIELDS = ("id", "rule_id", "checked_at", "hub_id", "changes", "event_json")
_STATE_FIELDS = (
    "rule_id",
    "fingerprint",
    "last_checked_at",
    "last_status",
    "last_detail",
    "last_good_at",
    "metric_json",
)


def _snapshot_row(r: sqlite3.Row) -> AlertSnapshotRow:
    return AlertSnapshotRow(**{**dict(r), "comparable": bool(r["comparable"])})


def record_alert_check(
    db_path: Path,
    *,
    rule_id: str,
    fingerprint: str,
    checked_at: str,
    compare: Callable[[AlertRuleStateRow | None, list[AlertSnapshotRow]], AlertCheckWrite],
) -> AlertCheckWrite:
    """Store a good check of one rule. `compare(state, snapshots)` receives the rule's stored state and last
    good snapshot (None and [] when the rule's definition changed: a new fingerprint means a new baseline)
    and returns what to write. It runs inside the write transaction (6 statements)."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            r = conn.execute(
                f"SELECT {', '.join(_STATE_FIELDS)} FROM alert_rule_state WHERE rule_id = ?", (rule_id,)
            ).fetchone()
            state = AlertRuleStateRow(**dict(r)) if r else None
            rows = conn.execute(
                f"SELECT {', '.join(_SNAPSHOT_FIELDS)} FROM alert_snapshots WHERE rule_id = ?"
                " ORDER BY hub_id",
                (rule_id,),
            ).fetchall()
            same_rule = state is not None and state.fingerprint == fingerprint
            write = compare(
                state if same_rule else None, [_snapshot_row(x) for x in rows] if same_rule else []
            )
            conn.execute(
                "INSERT INTO alert_rule_state (rule_id, fingerprint, last_checked_at, last_status,"
                " last_detail, last_good_at, metric_json) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(rule_id) DO UPDATE SET"
                " fingerprint = excluded.fingerprint, last_checked_at = excluded.last_checked_at,"
                " last_status = excluded.last_status, last_detail = excluded.last_detail,"
                " last_good_at = excluded.last_good_at, metric_json = excluded.metric_json",
                (rule_id, fingerprint, checked_at, write.status, write.detail, checked_at, write.metric_json),
            )
            conn.execute("DELETE FROM alert_snapshots WHERE rule_id = ?", (rule_id,))
            conn.executemany(
                f"INSERT INTO alert_snapshots ({', '.join(_SNAPSHOT_FIELDS)})"
                f" VALUES ({', '.join('?' for _ in _SNAPSHOT_FIELDS)})",
                [tuple(getattr(s, f) for f in _SNAPSHOT_FIELDS) for s in write.snapshots],
            )
            conn.executemany(
                f"INSERT INTO alert_events ({', '.join(_EVENT_FIELDS)})"
                f" VALUES ({', '.join('?' for _ in _EVENT_FIELDS)})",
                [tuple(getattr(e, f) for f in _EVENT_FIELDS) for e in write.events],
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return write


def record_alert_failure(
    db_path: Path, *, rule_id: str, fingerprint: str, checked_at: str, status: str, detail: str
) -> None:
    """A check that could not be compared (a source failed, or an error): only the rule's last-check fields
    change. The last good snapshot, its fingerprint and the events are kept (1 statement)."""
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO alert_rule_state (rule_id, fingerprint, last_checked_at, last_status, last_detail)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(rule_id) DO UPDATE SET"
            " last_checked_at = excluded.last_checked_at, last_status = excluded.last_status,"
            " last_detail = excluded.last_detail",
            (rule_id, fingerprint, checked_at, status, detail),
        )


def load_alert_state(db_path: Path) -> tuple[list[AlertRuleStateRow], list[AlertSnapshotRow]]:
    """Every rule's state and snapshot rows (2 statements)."""
    with connect(db_path) as conn:
        states = conn.execute(f"SELECT {', '.join(_STATE_FIELDS)} FROM alert_rule_state").fetchall()
        snapshots = conn.execute(
            f"SELECT {', '.join(_SNAPSHOT_FIELDS)} FROM alert_snapshots ORDER BY rule_id, hub_id"
        ).fetchall()
    return [AlertRuleStateRow(**dict(r)) for r in states], [_snapshot_row(r) for r in snapshots]


def list_alert_events(db_path: Path, limit: int = 50) -> list[AlertEventRow]:
    """Recent alert events: checks newest first, and within one check the order the checker produced them
    (rule order, then new rank, then hubs that left; insertion order = rowid). Every event of the latest
    check is always included, even beyond `limit`; older checks fill up to `limit` (1 statement)."""
    order = "ORDER BY checked_at DESC, rowid ASC"
    with connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT {', '.join(_EVENT_FIELDS)} FROM alert_events"
            " WHERE checked_at = (SELECT MAX(checked_at) FROM alert_events)"
            f" OR rowid IN (SELECT rowid FROM alert_events {order} LIMIT ?) {order}",
            (limit,),
        ).fetchall()
    return [AlertEventRow(**dict(r)) for r in rows]
