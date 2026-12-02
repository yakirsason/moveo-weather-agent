"""Turn a stored run into a RunView: resolve components against immutable evidence (never model numbers),
collect sources and limitations, build the trace. Pure over the store; no model or network access."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Protocol

from app import metrics, store
from app.contracts import (
    AgentAnswer,
    ConversationDetail,
    LimitationCode,
    LimitationView,
    Matrix,
    RankingContext,
    ResolvedColumn,
    ResolvedRow,
    ResolvedTable,
    RunError,
    RunStatus,
    RunView,
    SourceRef,
    TableComponent,
    TraceEvent,
    TraceView,
    UsageView,
)


class RunNotFoundError(LookupError):
    pass


class RunReader(Protocol):
    """The store reads a RunView needs: the `store` module itself, or a preloaded `store.ConversationRuns`."""

    def get_run(self, db_path: Path, run_id: str) -> sqlite3.Row | None: ...

    def get_evidence(
        self, db_path: Path, conversation_id: str, evidence_ids: list[str]
    ) -> dict[str, str]: ...

    def run_evidence_ids(self, db_path: Path, run_id: str) -> list[str]: ...

    def list_events(self, db_path: Path, run_id: str) -> list[sqlite3.Row]: ...


def resolve_table(matrix: Matrix, component: TableComponent) -> ResolvedTable:
    """Apply a view (column subset, hub filter, sort, top-N) to evidence.
    Values are copied, never recomputed."""
    columns = [c for c in matrix.columns if component.columns is None or c.key in component.columns]
    keys = [c.key for c in columns]
    rows = list(matrix.rows)
    excluded = list(matrix.excluded)
    if component.hub_ids:
        wanted = set(component.hub_ids)
        rows = [r for r in rows if r.hub_id in wanted]
        excluded = [e for e in excluded if e.hub_id in wanted]
    if component.sort:
        col, desc = component.sort.column, component.sort.order == "desc"
        with_value = [r for r in rows if r.cells.get(col) is not None and r.cells[col].value is not None]
        without = [r for r in rows if r not in with_value]
        with_value.sort(key=lambda r: r.cells[col].value or 0.0, reverse=desc)
        rows = with_value + without
    if component.top_n:
        rows = rows[: component.top_n]
    dominant = matrix.context.dominant if isinstance(matrix.context, RankingContext) else {}
    resolved_rows = [
        ResolvedRow(
            hub_id=r.hub_id,
            hub_name=r.hub_name,
            rank=r.rank,
            tied_with=r.tied_with,
            dominant_hazard=dominant[r.hub_id].hazard if r.hub_id in dominant else None,
            dominant_share=dominant[r.hub_id].share if r.hub_id in dominant else None,
            cells={k: r.cells[k] for k in keys if k in r.cells},
        )
        for r in rows
    ]
    title = component.title or (", ".join(c.label for c in columns) if columns else "Distribution hubs")
    return ResolvedTable(
        title=title,
        evidence_id=matrix.evidence_id or component.evidence_id,
        columns=[ResolvedColumn(key=c.key, label=c.label, unit=c.unit, decimals=c.decimals) for c in columns],
        rows=resolved_rows,
        excluded=excluded,
    )


def _sources(matrices: list[Matrix]) -> list[SourceRef]:
    seen: dict[tuple[str, str | None], SourceRef] = {}
    for m in matrices:
        for s in m.sources:
            key = (s.name, s.dataset_version)
            if key not in seen or (
                s.accessed_at and (seen[key].accessed_at or s.accessed_at) < s.accessed_at
            ):
                seen[key] = s
    return list(seen.values())


def _limitations(matrices: list[Matrix]) -> list[LimitationView]:
    codes: list[LimitationCode] = []
    for m in matrices:
        codes.extend(c for c in m.limitation_codes if c not in codes)
    return [LimitationView(code=c, text=metrics.LIMITATION_TEXT[c]) for c in codes]


def _trace(
    db_path: Path,
    run_id: str,
    usage_json: str | None,
    started: str,
    finished: str | None,
    reader: RunReader = store,
) -> TraceView:
    events = []
    for e in reader.list_events(db_path, run_id):
        detail = e["error"]
        if detail is None and e["payload_json"]:
            detail = e["payload_json"][:500]
        events.append(
            TraceEvent(
                seq=e["seq"],
                kind=e["kind"],
                name=e["name"],
                status=e["status"],
                started_at=e["started_at"],
                duration_ms=e["duration_ms"],
                detail=detail,
                evidence_id=e["evidence_id"],
            )
        )
    usage = UsageView(**json.loads(usage_json)) if usage_json else None
    duration = None
    if finished:
        duration = round(
            (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds() * 1000
        )
    return TraceView(events=events, usage=usage, duration_ms=duration)


def build_run_view(db_path: Path, run_id: str, reader: RunReader = store) -> RunView:
    """`reader` defaults to the store module; `build_conversation_detail` passes a preloaded
    `store.ConversationRuns` so a whole conversation is built without per-run queries (M4)."""
    run = reader.get_run(db_path, run_id)
    if run is None:
        raise RunNotFoundError(run_id)
    conversation_id = run["conversation_id"]
    answer = AgentAnswer.model_validate_json(run["answer_json"]) if run["answer_json"] else None
    components: list[ResolvedTable] = []
    matrices: list[Matrix] = []
    if answer is not None:
        ids = list(dict.fromkeys([*answer.evidence_ids, *(c.evidence_id for c in answer.components)]))
        evidence = {
            k: Matrix.model_validate_json(v)
            for k, v in reader.get_evidence(db_path, conversation_id, ids).items()
        }
        matrices = [evidence[i] for i in ids if i in evidence]
        components = [
            resolve_table(evidence[c.evidence_id], c) for c in answer.components if c.evidence_id in evidence
        ]
    else:  # partial or failed run: show whatever evidence this run produced, as plain tables
        own = reader.run_evidence_ids(db_path, run_id)
        evidence = {
            k: Matrix.model_validate_json(v)
            for k, v in reader.get_evidence(db_path, conversation_id, own).items()
        }
        matrices = [evidence[i] for i in own if i in evidence]
        components = [
            resolve_table(m, TableComponent(evidence_id=m.evidence_id or "", title="Partial result"))
            for m in matrices
            if m.columns
        ]
    return RunView(
        run_id=run["id"],
        conversation_id=conversation_id,
        seq=run["seq"],
        user_text=run["user_text"],
        status=RunStatus(run["status"]),
        answer_markdown=answer.answer if answer else None,
        premise_check=answer.premise_check if answer else None,
        caveats=answer.caveats if answer else [],
        components=components,
        sources=_sources(matrices),
        limitations=_limitations(matrices),
        trace=_trace(db_path, run_id, run["usage_json"], run["started_at"], run["finished_at"], reader),
        error=RunError.model_validate_json(run["error_json"]) if run["error_json"] else None,
    )


# --------------------------------------------------------------------------- conversation detail (M4)


def build_conversation_detail(db_path: Path, conversation_id: str) -> ConversationDetail | None:
    """A conversation with all of its RunViews (resume after reload), or None if it does not exist.
    Two SQL statements in total, whatever the number of runs (dev-workflow §6 "Open conversation")."""
    loaded = store.load_conversation_runs(db_path, conversation_id)
    if loaded is None:
        return None
    return ConversationDetail(
        **loaded.conversation.__dict__,
        runs=[build_run_view(db_path, r["id"], reader=loaded) for r in loaded.runs],
    )
