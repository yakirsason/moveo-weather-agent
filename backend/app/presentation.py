"""Turn a stored run into a RunView: resolve components against immutable evidence (never model numbers),
collect sources and limitations, build the trace, and export the same views as CSV (§5.5, §5.7).
Pure over the store; no model or network access.

Every value shown in a table, chart, card or CSV is a `Cell` copied from the stored `Matrix`. Views only
select, order and cut rows and columns; nothing here computes a new number.
"""

from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from app import metrics, store
from app.contracts import (
    AgentAnswer,
    ChartPoint,
    ChartSeries,
    Column,
    ConversationDetail,
    Exclusion,
    LimitationCode,
    LimitationView,
    Matrix,
    MatrixKind,
    MetricCard,
    RankingContext,
    ResolvedColumn,
    ResolvedRow,
    ResolvedTable,
    Row,
    RunError,
    RunStatus,
    RunView,
    SourceRef,
    TableComponent,
    TimeSeriesContext,
    TraceEvent,
    TraceView,
    UsageView,
)

MAX_METRIC_CARDS = 12  # beyond this a table or chart reads better than cards
# QA-07: metric-aware display precision, one rule per unit. FEMA loss rates span several orders of magnitude
# (aggregate ~0.1 %/yr, single winter hazards ~0.0005 %/yr), so a fixed number of decimals either hides
# small-rate differences or pads large ones; significant digits keep both readable. Other units use the
# registry's decimals. Stored evidence and CSV values keep full precision.
SIGNIFICANT_DIGITS_BY_UNIT: dict[str, int] = {"%/yr": 3}
CHART_TYPES = ("bar_chart", "line_chart", "breakdown")
STATUS_TEXT = {  # same words as the UI (frontend/src/format.ts STATUS_TEXT)
    "zero": "0",
    "not_applicable": "Not applicable",
    "insufficient_data": "Insufficient data",
    "unavailable": "Unavailable",
}


def display_text(value: float | None, status: str, unit: str, decimals: int) -> str:
    """The value as the UI shows it (en-US grouping; significant digits per unit, else the metric's
    decimals), for the model's wording (QA-07). The UI's shared formatter stays the source of truth for what
    is rendered; this mirrors it so narrative and table agree."""
    if status != "value" or value is None:
        return STATUS_TEXT.get(status, status)
    digits = SIGNIFICANT_DIGITS_BY_UNIT.get(unit)
    if digits is not None:
        if value == 0:
            places = digits - 1
        else:
            magnitude = math.floor(math.log10(abs(value)))
            places = max(0, digits - 1 - magnitude)
            rounded = round(value, places)
            if rounded != 0 and math.floor(math.log10(abs(rounded))) > magnitude:  # 0.0999 -> 0.100
                places = max(0, places - 1)
        return f"{value:,.{places}f}"
    return f"{value:,.{decimals}f}"


CSV_FIELDS = (
    "rank",
    "hub_id",
    "hub_name",
    "hazard",
    "period",
    "metric",
    "unit",
    "value",
    "status",
    "valid_days",
    "expected_days",
    "value_date",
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


# --------------------------------------------------------------------------- views


def _apply_view(matrix: Matrix, component: TableComponent) -> tuple[list[Column], list[Row], list[Exclusion]]:
    """Column subset, hub filter, sort and top-N. Values are copied, never recomputed."""
    columns = [c for c in matrix.columns if component.columns is None or c.key in component.columns]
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
    return columns, rows, excluded


def component_problem(matrix: Matrix, component: TableComponent) -> str | None:
    """Compatibility of a component type with its evidence (used by the agent's output validator).
    Returns a corrective message for the model, or None when the component can be rendered."""
    eid = component.evidence_id
    kind = matrix.kind.value
    if component.type == "line_chart" and matrix.kind != MatrixKind.TIME_SERIES:
        return (
            f"line_chart needs a time_series result (grouped by period); {eid} is a {kind} result. "
            "Use bar_chart or table, or request grouped data first."
        )
    if component.type == "breakdown" and matrix.kind != MatrixKind.HUB_BREAKDOWN:
        return f"breakdown needs a hub_breakdown result; {eid} is a {kind} result. Use bar_chart or table."
    if component.type != "table" and not matrix.columns:
        return f"{component.type} needs metric values; {eid} has none. Use a table."
    if component.type == "metric_cards":
        columns, rows, _ = _apply_view(matrix, component)
        count = len(columns) * len(rows)
        if count > MAX_METRIC_CARDS:
            return (
                f"metric_cards would show {count} values (max {MAX_METRIC_CARDS}); "
                "use a table or bar_chart, or narrow it with columns, hub_ids or top_n."
            )
    return None


def _resolved_rows(matrix: Matrix, rows: list[Row], keys: list[str]) -> list[ResolvedRow]:
    dominant = matrix.context.dominant if isinstance(matrix.context, RankingContext) else {}
    return [
        ResolvedRow(
            hub_id=r.hub_id,
            hub_name=r.hub_name,
            rank=r.rank,
            tied_with=r.tied_with,
            dominant_hazard=dominant[r.hub_id].hazard if r.hub_id in dominant else None,
            dominant_share=dominant[r.hub_id].share if r.hub_id in dominant else None,
            hazard=r.hazard,
            period_label=r.period_label,
            cells={k: r.cells[k] for k in keys if k in r.cells},
        )
        for r in rows
    ]


def _subtitle(matrix: Matrix, columns: list[Column]) -> str | None:
    parts: list[str] = []
    units = list(dict.fromkeys(c.unit for c in columns))
    if units:
        parts.append(", ".join(units))
    periods = list(dict.fromkeys((c.period.start, c.period.end) for c in columns if c.period))
    if periods:
        parts.append("; ".join(f"{s.isoformat()} to {e.isoformat()}" for s, e in periods))
    if isinstance(matrix.context, TimeSeriesContext):
        parts.append(f"by {matrix.context.group_by.value}")
    sources = list(
        dict.fromkeys(
            f"{c.source} {c.dataset_version}"
            if c.dataset_version and c.dataset_version not in c.source
            else c.source
            for c in columns
        )
    )
    if sources:
        parts.append(", ".join(sources))
    return " | ".join(parts) or None


def _axis_label(matrix: Matrix) -> str:
    if matrix.kind == MatrixKind.TIME_SERIES:
        return "Period"
    if matrix.kind == MatrixKind.HUB_BREAKDOWN:
        return "Hazard"
    return "Hub"


def _point_label(matrix: Matrix, row: Row) -> str:
    if matrix.kind == MatrixKind.TIME_SERIES and row.period_label:
        return row.period_label
    if row.hazard is not None:
        return metrics.HAZARD_LABELS[row.hazard]
    return row.hub_name


def _series(matrix: Matrix, columns: list[Column], rows: list[Row]) -> tuple[list[ChartSeries], list[str]]:
    """Chart series from the resolved view. One axis only: columns whose unit or dimension differs from the
    first column are left out of the chart (never merged) and listed in the notes."""
    notes: list[str] = []
    if not columns:
        return [], notes
    first = columns[0]
    plotted = [c for c in columns if c.unit == first.unit and c.dimension == first.dimension]
    left_out = [c.label for c in columns if c not in plotted]
    if left_out:
        notes.append(f"Not plotted (different unit or dimension; see the CSV): {', '.join(left_out)}")
    series: list[ChartSeries] = []
    if matrix.kind == MatrixKind.TIME_SERIES:
        by_hub: dict[str, list[Row]] = {}
        for r in rows:
            by_hub.setdefault(r.hub_id, []).append(r)
        for col in plotted:
            for hub_id, hub_rows in by_hub.items():
                name = hub_rows[0].hub_name
                series.append(
                    ChartSeries(
                        key=f"{hub_id}|{col.key}",
                        label=name if len(plotted) == 1 else f"{name} - {col.label}",
                        column_key=col.key,
                        hub_id=hub_id,
                        points=[
                            ChartPoint(label=_point_label(matrix, r), cell=r.cells[col.key])
                            for r in hub_rows
                            if col.key in r.cells
                        ],
                    )
                )
    else:
        for col in plotted:
            series.append(
                ChartSeries(
                    key=col.key,
                    label=col.label,
                    column_key=col.key,
                    points=[
                        ChartPoint(label=_point_label(matrix, r), cell=r.cells[col.key])
                        for r in rows
                        if col.key in r.cells
                    ],
                )
            )
    missing = [
        f"{p.label} ({p.cell.status.value.replace('_', ' ')})"
        for s in series
        for p in s.points
        if p.cell.value is None
    ]
    if missing:
        notes.append(f"No value to plot: {'; '.join(dict.fromkeys(missing))}")
    return series, notes


def _cards(columns: list[Column], rows: list[Row]) -> list[MetricCard]:
    return [
        MetricCard(
            hub_id=r.hub_id,
            hub_name=r.hub_name,
            column_key=c.key,
            label=c.label,
            unit=c.unit,
            decimals=c.decimals,
            hazard=r.hazard,
            period_label=r.period_label,
            cell=r.cells[c.key],
        )
        for r in rows
        for c in columns
        if c.key in r.cells
    ]


def csv_url(conversation_id: str, component: TableComponent) -> str:
    view = component.model_dump_json(exclude_none=True)
    return (
        f"/api/conversations/{quote(conversation_id, safe='')}/evidence/"
        f"{quote(component.evidence_id, safe='')}.csv?view={quote(view, safe='')}"
    )


def resolve_component(
    matrix: Matrix, component: TableComponent, conversation_id: str | None = None
) -> ResolvedTable:
    """Resolve one component of any type against its evidence."""
    columns, rows, excluded = _apply_view(matrix, component)
    keys = [c.key for c in columns]
    series: list[ChartSeries] = []
    notes: list[str] = []
    if component.type in CHART_TYPES:
        series, notes = _series(matrix, columns, rows)
    cards = _cards(columns, rows) if component.type == "metric_cards" else []
    title = component.title or (", ".join(c.label for c in columns) if columns else "Distribution hubs")
    return ResolvedTable(
        type=component.type,
        title=title,
        evidence_id=matrix.evidence_id or component.evidence_id,
        columns=[
            ResolvedColumn(
                key=c.key,
                label=c.label,
                unit=c.unit,
                decimals=c.decimals,
                dimension=c.dimension,
                period=c.period,
                significant_digits=SIGNIFICANT_DIGITS_BY_UNIT.get(c.unit),
            )
            for c in columns
        ],
        rows=_resolved_rows(matrix, rows, keys),
        excluded=excluded,
        hub_names={
            **{h.hub_id: h.name for h in matrix.hub_snapshots},
            **{r.hub_id: r.hub_name for r in matrix.rows},
        },
        matrix_kind=matrix.kind,
        subtitle=_subtitle(matrix, columns),
        axis_label=_axis_label(matrix),
        series=series,
        cards=cards,
        notes=notes,
        csv_url=csv_url(conversation_id, component) if conversation_id else None,
    )


# --------------------------------------------------------------------------- CSV (§5.7)


def _csv_value(value: float | None) -> str:
    # repr() is the shortest text that parses back to the identical float (JS Number() included), so
    # formatting the exported value with the shared UI formatter gives exactly the displayed value.
    return "" if value is None else repr(float(value))


def matrix_csv(matrix: Matrix, component: TableComponent) -> str:
    """The same resolved rows and columns the component shows, one line per (row, column), at full
    precision with unit and status columns. Comment lines carry the evidence id, versions, periods and
    attribution."""
    columns, rows, excluded = _apply_view(matrix, component)
    eid = matrix.evidence_id or component.evidence_id
    out = io.StringIO()
    out.write(f"# Evidence {eid} ({matrix.kind.value}) generated {matrix.generated_at.isoformat()}\n")
    for c in columns:
        period = f"{c.period.start.isoformat()} to {c.period.end.isoformat()}" if c.period else "n/a"
        version = c.dataset_version or "n/a"
        digits = SIGNIFICANT_DIGITS_BY_UNIT.get(c.unit)
        display = f"{digits} significant digits" if digits else f"{c.decimals} decimals"
        out.write(
            f"# Column {c.key}: {c.label} [{c.unit}] | source {c.source} {version} | period {period}"
            f" | displayed with {display}\n"
        )
    for s in matrix.sources:
        accessed = s.accessed_at.isoformat() if s.accessed_at else "n/a"
        out.write(
            f"# Source {s.name} | version {s.dataset_version or 'n/a'} | accessed {accessed} | {s.url}\n"
        )
        out.write(f"# Attribution: {s.attribution_text}\n")
    for e in excluded:
        out.write(f"# Excluded {e.hub_id}: {e.reason}\n")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_FIELDS)
    for r in rows:
        for c in columns:
            cell = r.cells.get(c.key)
            if cell is None:
                continue
            writer.writerow(
                (
                    "" if r.rank is None else r.rank,
                    r.hub_id,
                    r.hub_name,
                    r.hazard.value if r.hazard else "",
                    r.period_label or "",
                    c.label,  # D35: readable label; the machine key is in the "# Column" header line
                    c.unit,
                    _csv_value(cell.value),
                    cell.status.value,
                    "" if cell.coverage is None else cell.coverage.valid_days,
                    "" if cell.coverage is None else cell.coverage.expected_days,
                    "" if cell.value_date is None else cell.value_date.isoformat(),
                )
            )
    return out.getvalue()


def evidence_csv(db_path: Path, conversation_id: str, component: TableComponent) -> str | None:
    """CSV of one evidence item of this conversation, or None if it does not exist here."""
    raw = store.get_evidence(db_path, conversation_id, [component.evidence_id]).get(component.evidence_id)
    if raw is None:
        return None
    return matrix_csv(Matrix.model_validate_json(raw), component)


# --------------------------------------------------------------------------- run view


# QA-05: the expandable Limitations section is the canonical place for methodological limitations. A model
# caveat that restates one of this run's limitations is dropped so the same disclosure is not repeated.
_LIMITATION_PHRASES: dict[LimitationCode, tuple[str, ...]] = {
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION: (
        "not a probability",
        "not a disruption",
        "disruption probability",
        "shutdown probability",
        "probability of disruption",
        "probability of logistics disruption",
        "not a forecast",
    ),
    LimitationCode.RELEASE_BASED_ESTIMATE: ("release-based", "release based", "particular year", "long-term"),
    LimitationCode.COUNTY_LEVEL_PROXY: ("county level", "county-level", "whole county", "specific facility"),
    LimitationCode.POTENTIAL_HAZARD_OVERLAP: ("overlap", "more than one hazard", "double count"),
    LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO: ("not applicable",),
    LimitationCode.IFLD_DOMINANT: ("inland flood", "inland-flood"),
    LimitationCode.INCOMPLETE_DATA: ("insufficient data", "unavailable"),
    LimitationCode.DESCRIPTIVE_NOT_TREND: ("descriptive", "not a trend", "established trend"),
    LimitationCode.MODELLED_WEATHER: ("era5", "reanalysis", "station"),
    LimitationCode.PARTIAL_COVERAGE: ("coverage", "missing days", "not yet available"),
}


def dedupe_caveats(caveats: list[str], limitations: list[LimitationView]) -> list[str]:
    """Drop caveats that repeat a shown limitation (by its code's key phrases or near-identical text) or
    another caveat. Caveats about anything else are kept as written."""
    shown = {lim.code for lim in limitations}
    texts = [lim.text.lower() for lim in limitations]
    kept: list[str] = []
    for caveat in caveats:
        low = caveat.lower()
        repeats_limitation = any(
            phrase in low for code in shown for phrase in _LIMITATION_PHRASES.get(code, ())
        ) or any(SequenceMatcher(None, low, t).ratio() > 0.75 for t in texts)
        if not repeats_limitation and low not in (k.lower() for k in kept):
            kept.append(caveat)
    return kept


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
        evidence_id = e["evidence_id"]
        if evidence_id is None and e["status"] == "reused" and e["payload_json"]:
            # M4b: a reused tool call points at the earlier evidence it returned (traceable reuse, D27)
            evidence_id = json.loads(e["payload_json"]).get("evidence_id")
        events.append(
            TraceEvent(
                seq=e["seq"],
                kind=e["kind"],
                name=e["name"],
                status=e["status"],
                started_at=e["started_at"],
                duration_ms=e["duration_ms"],
                detail=detail,
                evidence_id=evidence_id,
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
            resolve_component(evidence[c.evidence_id], c, conversation_id)
            for c in answer.components
            if c.evidence_id in evidence
        ]
    else:  # partial or failed run: show whatever evidence this run produced, as plain tables, no LLM text
        own = reader.run_evidence_ids(db_path, run_id)
        evidence = {
            k: Matrix.model_validate_json(v)
            for k, v in reader.get_evidence(db_path, conversation_id, own).items()
        }
        matrices = [evidence[i] for i in own if i in evidence]
        components = [
            resolve_component(
                m, TableComponent(evidence_id=m.evidence_id or "", title="Partial result"), conversation_id
            )
            for m in matrices
            if m.columns
        ]
    limitations = _limitations(matrices)
    return RunView(
        run_id=run["id"],
        conversation_id=conversation_id,
        seq=run["seq"],
        user_text=run["user_text"],
        status=RunStatus(run["status"]),
        answer_markdown=answer.answer if answer else None,
        premise_check=answer.premise_check if answer else None,
        caveats=dedupe_caveats(answer.caveats, limitations) if answer else [],
        suggestions=answer.suggestions if answer else [],
        components=components,
        sources=_sources(matrices),
        limitations=limitations,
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
