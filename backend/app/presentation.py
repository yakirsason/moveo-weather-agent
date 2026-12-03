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
import re
import sqlite3
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

from app import metrics, store
from app.contracts import (
    AgentAnswer,
    Cell,
    ChartPoint,
    ChartSeries,
    Column,
    ConversationDetail,
    EventKind,
    EventStatus,
    Exclusion,
    HazardStanding,
    HubBreakdownContext,
    LimitationCode,
    LimitationView,
    Matrix,
    MatrixKind,
    MetricCard,
    ProgressStep,
    ProgressView,
    RankAmongHubs,
    RankingContext,
    ResolvedBreakdown,
    ResolvedColumn,
    ResolvedRow,
    ResolvedTable,
    Row,
    RunError,
    RunStatus,
    RunView,
    SourceErrorCode,
    SourceIssue,
    SourceRef,
    SourceRequestTelemetry,
    TableComponent,
    TimeSeriesContext,
    TraceCache,
    TraceEvent,
    TraceView,
    UsageView,
)

MAX_METRIC_CARDS = 12  # beyond this a table or chart reads better than cards
# QA-07: metric-aware display precision, one rule per unit (`metrics.DISPLAY_RULES`). FEMA loss values span
# several orders of magnitude (index ~$1,900 per $1M, single winter hazards ~$3 per $1M), so a fixed number
# of decimals either hides small differences or pads large ones; significant digits keep both readable, and
# (D79) never fewer decimals than `min_decimals` (whole dollars, one decimal for FEMA frequencies). Other
# units use the registry's decimals. Stored evidence and CSV values keep full precision.
SIGNIFICANT_DIGITS_BY_UNIT: dict[str, int] = {
    unit: rule.significant_digits for unit, rule in metrics.DISPLAY_RULES.items()
}
CHART_TYPES = ("bar_chart", "line_chart", "breakdown")
STATUS_TEXT = {  # same words as the UI (frontend/src/format.ts STATUS_TEXT)
    "zero": "0",
    "not_applicable": "Not applicable",
    "insufficient_data": "Insufficient data",
    "unavailable": "Unavailable",
}


def display_text(value: float | None, status: str, unit: str, decimals: int) -> str:
    """The value as the UI shows it (en-US grouping; the unit's display rule, else the metric's decimals;
    D79: "<0.01" below a unit's floor), for the model's wording (QA-07). The UI's shared formatter stays the
    source of truth for what is rendered; this mirrors it so narrative and table agree."""
    if status != "value" or value is None:
        return STATUS_TEXT.get(status, status)
    return metrics.format_display(value, unit, decimals)


def resolved_column(column: Column, label: str | None = None) -> ResolvedColumn:
    """A column with its display rule for the shared UI formatter (QA-07, D79) and its plain-language help."""
    rule = metrics.DISPLAY_RULES.get(column.unit)
    definition = metrics.REGISTRY.get(column.metric_id)
    return ResolvedColumn(
        key=column.key,
        label=label or column.label,
        unit=column.unit,
        decimals=column.decimals,
        dimension=column.dimension,
        period=column.period,
        significant_digits=rule.significant_digits if rule else None,
        min_decimals=rule.min_decimals if rule else None,
        display_floor=rule.floor if rule else None,
        help=(definition.help or None) if definition else None,
    )


CSV_FIELDS = (  # QA-18 / D39: readable labels in data rows; machine keys only in the "#" header lines
    "rank",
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
    "share_of_index",  # D50: hub breakdown, loss-rate lines: the hazard's share of the hub's index (0..1)
    "rank_among_hubs",  # D50: hub breakdown, loss-rate lines: e.g. "1 of 8"
)
BREAKDOWN_RANKED_COLUMN = "building_loss_rate"  # hazard ranks and shares are about the loss rate
# [M12, P6] Row attributes every table, chart and card already shows (hub, rank, period, hazard). Models
# sometimes list them in a component's `columns` (or sort by them); they are not metric columns, so they are
# dropped instead of rejecting the whole answer. Unknown keys are still rejected by the output validator.
DISPLAY_KEYS = frozenset(
    {"hub_id", "hub_name", "rank", "tied_with", "dominant_hazard", "dominant_share", "hazard", "period_label"}
)
# [M12, D73] A chart has one value axis. A column whose largest value differs from the first column's by more
# than this factor would be flattened to nothing (or flatten everything else), so it is left out of the chart.
MAX_AXIS_SCALE_RATIO = 50.0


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


def without_display_keys(component: TableComponent) -> TableComponent:
    """[M12, P6] The component without display-only keys in `columns` and `sort` (see DISPLAY_KEYS). Columns
    that named only display keys mean "every metric column"; a sort on a display key keeps the evidence order
    (rank order for a ranking)."""
    columns = component.columns
    if columns is not None and any(c in DISPLAY_KEYS for c in columns):
        columns = [c for c in columns if c not in DISPLAY_KEYS] or None
    sort = component.sort if component.sort is None or component.sort.column not in DISPLAY_KEYS else None
    if columns == component.columns and sort is component.sort:
        return component
    return component.model_copy(update={"columns": columns, "sort": sort})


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


# --------------------------------------------------------------------------- plain labels (D79)
# The table header says WHAT a column is in a word or two ("Cold Wave", "Winter", "All hazards"); the metric,
# its record period and the source are said once in the subtitle. When one view mixes measures (e.g. loss per
# $1M and frequency for the same hazard), each header gets a short prefix ("Frequency · Cold Wave"). The
# stored `Column.label` stays self-contained (model, evidence index, CSV); only the resolved view uses these
# labels.

_LOSS_METRICS = ("building_loss_rate", "aggregate_building_loss_rate")
_ALL_HAZARD_TOTALS = ("aggregate_building_loss_rate", "building_expected_annual_loss")
HEADER_SEPARATOR = " · "


def _current_unit(column: Column) -> bool:
    """False for a loss column stored before D79 (%/yr): its old label is kept, never the $ per $1M words."""
    return column.metric_id not in _LOSS_METRICS or column.unit == metrics.LOSS_PER_MILLION_UNIT


def _measure(column: Column) -> str:
    """The measure a column shows, in a word or two ("Loss per $1M", "Frequency", "Snow days")."""
    definition = metrics.REGISTRY.get(column.metric_id)
    if definition is None or not _current_unit(column) or metrics.is_weather(column.metric_id):
        return column.label.split(" \N{EM DASH} ")[0].split(" - ")[0]
    return definition.short_label or definition.label


def _base_label(column: Column, by_hazard: bool = False) -> str | None:
    """What a FEMA column is about: its hazard, its category, or all hazards (None: the measure says it).
    `by_hazard`: the rows are the hazards (a hub breakdown), so a column without hazard is per row, never an
    all-hazards total."""
    if column.hazard is not None:
        return metrics.HAZARD_LABELS[column.hazard]
    if column.category is not None:
        return column.category.value
    if column.metric_id in _ALL_HAZARD_TOTALS and not by_hazard:
        return "All hazards"
    return None


def header_labels(columns: Sequence[Column], by_hazard: bool = False) -> dict[str, str]:
    """[D79] Short header label per column key (see above). Weather columns keep their label (metric and,
    D35, period); a FEMA column without hazard or category (a hub breakdown's rows are the hazards) shows its
    measure."""
    mixed = len({_measure(c) for c in columns}) > 1
    labels: dict[str, str] = {}
    for c in columns:
        base = _base_label(c, by_hazard) if not metrics.is_weather(c.metric_id) else None
        if metrics.is_weather(c.metric_id) or not _current_unit(c):
            labels[c.key] = c.label
        elif base is None:
            labels[c.key] = _measure(c)
        else:
            labels[c.key] = f"{_measure(c)}{HEADER_SEPARATOR}{base}" if mixed else base
    return labels


def title_text(columns: Sequence[Column], by_hazard: bool = False) -> str:
    """[D79] Default component title: the hazard or category names without the header's measure prefix
    ("Winter building-loss index" for a category's index); a FEMA column without either (an all-hazards
    total, a hub breakdown's hazard rows) is named by its registry label ("Building-loss index", "Building
    loss per $1M"); weather columns and old evidence by their header."""
    headers = header_labels(columns, by_hazard)
    parts = []
    for c in columns:
        definition = metrics.REGISTRY.get(c.metric_id)
        base = _base_label(c, by_hazard)
        if metrics.is_weather(c.metric_id) or not _current_unit(c) or definition is None:
            parts.append(headers[c.key])
        elif c.metric_id == "aggregate_building_loss_rate" and c.category is not None:
            parts.append(f"{c.category.value} building-loss index")
        elif base is None or base == "All hazards":
            parts.append(definition.label)
        else:
            parts.append(base)
    return ", ".join(dict.fromkeys(parts))


def _record_text(record: str) -> str:
    """'2005-2024' -> '2005\u20132024 record'; a modelled basis is said as it is."""
    if re.search(r"\d{4}-\d{4}", record):
        return re.sub(r"(\d{4})-(\d{4})", "\\1\u2013\\2", record) + " record"
    return record


def _frequency_phrase(columns: list[Column]) -> str:
    """'FEMA annualized frequency (long-run average), 2005-2024 record' or, for several record periods, which
    hazards use which."""
    head = "FEMA annualized frequency (long-run average)"
    basis = metrics.HAZARD_FREQUENCY_BASIS
    hazards = [c.hazard for c in columns if c.hazard is not None]
    if not hazards:
        return f"{head}, over each hazard's own record period"
    by_record: dict[str, list[str]] = {}
    for h in dict.fromkeys(hazards):
        by_record.setdefault(basis[h][1], []).append(metrics.HAZARD_LABELS[h])
    if len(by_record) == 1:
        return f"{head}, {_record_text(next(iter(by_record)))}"
    return f"{head}; " + ", ".join(f"{_and(names)} {_record_text(r)}" for r, names in by_record.items())


def _and(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _metric_phrases(columns: list[Column]) -> list[str]:
    """[D79] The FEMA measures of the view in plain words, once each (weather headers already name theirs)."""
    phrases: list[str] = []
    by_metric: dict[str, list[Column]] = {}
    for c in columns:
        if not metrics.is_weather(c.metric_id):
            by_metric.setdefault(c.metric_id, []).append(c)
    for metric_id, cols in by_metric.items():
        definition = metrics.REGISTRY.get(metric_id)
        if metric_id == "hazard_frequency":
            phrase = _frequency_phrase(cols)
        elif definition is not None and all(_current_unit(c) for c in cols):
            phrase = definition.title or definition.label
        else:
            phrase = cols[0].label.split(" - ")[0]
        if phrase not in phrases:
            phrases.append(phrase)
    return phrases


def _subtitle(matrix: Matrix, columns: list[Column]) -> str | None:
    """[D79] What the numbers are, once: the FEMA measure(s) in plain words (with FEMA frequency record
    periods), weather periods, grouping, and each source with the kind of number it gives (D73). Units are
    in the column headers, chart axis and cards, not repeated here."""
    parts: list[str] = []
    phrases = _metric_phrases(columns)
    if phrases:
        parts.append("; ".join(phrases))
    periods = list(dict.fromkeys((c.period.start, c.period.end) for c in columns if c.period))
    if periods:
        parts.append("; ".join(f"{s.isoformat()} to {e.isoformat()}" for s, e in periods))
    if isinstance(matrix.context, TimeSeriesContext):
        parts.append(f"by {matrix.context.group_by.value}")
    bases: dict[str, list[str]] = {}
    for c in columns:
        kinds = bases.setdefault(_source_text(c), [])
        if _basis(c) not in kinds:
            kinds.append(_basis(c))
    if bases:
        parts.append(", ".join(f"{source} ({'; '.join(kinds)})" for source, kinds in bases.items()))
    return " | ".join(parts) or None


def _basis(column: Column) -> str:
    """[M12, D73] The kind of number a column gives, said next to its source, so FEMA long-run estimates and
    frequencies are never read as the weather history of the period shown, nor ERA5 history as a long-run
    rate."""
    if metrics.is_weather(column.metric_id):
        return "modelled reanalysis history for this period"
    return "long-term estimate, not a specific year"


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


def _column_peak(column: Column, rows: list[Row]) -> float | None:
    values = [abs(c.value) for r in rows if (c := r.cells.get(column.key)) is not None and c.value]
    return max(values) if values else None


def _plotted(columns: list[Column], rows: list[Row]) -> tuple[list[Column], list[tuple[str, list[Column]]]]:
    """[M12, D73] The columns that share the first column's value axis, and the rest grouped by why they are
    left out (never merged onto one axis): a different unit or dimension; another hazard's FEMA frequency
    (frequencies are compared only within one hazard); or values on a very different scale, which one axis
    would flatten."""
    first = columns[0]
    peak = _column_peak(first, rows)
    plotted: list[Column] = []
    reasons: dict[str, list[Column]] = {}
    for c in columns:
        other = _column_peak(c, rows)
        if c.unit != first.unit or c.dimension != first.dimension:
            reasons.setdefault(NOTE_REASONS["measure"], []).append(c)
        elif c.metric_id == "hazard_frequency" and c.hazard != first.hazard:
            reasons.setdefault(NOTE_REASONS["hazard"], []).append(c)
        elif other and peak and max(other / peak, peak / other) > MAX_AXIS_SCALE_RATIO:
            reasons.setdefault(NOTE_REASONS["scale"], []).append(c)
        else:
            plotted.append(c)
    return plotted, list(reasons.items())


# [D79] Chart notes in plain words: why columns are left out of the chart, and where their values are.
NOTE_REASONS = {
    "measure": "different measure",
    "hazard": "frequencies compare within one hazard only",
    "scale": "very different scale",
}
_NOTE_NOUNS: dict[str, tuple[str, str]] = {  # metric -> (singular, plural) after hazard names
    "hazard_frequency": ("frequency", "frequencies"),
    "building_loss_rate": ("loss per $1M", "loss per $1M"),
    "aggregate_building_loss_rate": ("loss per $1M", "loss per $1M"),
    "building_expected_annual_loss": ("expected annual loss", "expected annual losses"),
    "building_exposure": ("exposure", "exposures"),
}


def _note_names(columns: list[Column], by_hazard: bool = False) -> str:
    """'Winter Weather and Cold Wave frequencies', 'Snow days, 2025' style names of left-out columns."""
    groups: dict[str, list[Column]] = {}
    for c in columns:
        groups.setdefault(c.metric_id, []).append(c)
    parts: list[str] = []
    for metric_id, cols in groups.items():
        bases = [_base_label(c, by_hazard) for c in cols]
        noun = _NOTE_NOUNS.get(metric_id)
        if noun and all(bases) and all(_current_unit(c) for c in cols):
            parts.append(f"{_and([b for b in bases if b])} {noun[1] if len(cols) > 1 else noun[0]}")
        else:
            parts.extend(c.label for c in cols)
    return _and(parts)


def chart_note(reason: str, columns: list[Column], in_table: bool, by_hazard: bool = False) -> str:
    """[D73 P1, D79] e.g. "Winter Weather and Cold Wave frequencies aren't on this chart (different measure);
    see the table." (the CSV export when no table of the answer shows them)."""
    verb = "aren't" if len(columns) > 1 else "isn't"
    where = "the table" if in_table else "the CSV export"
    return f"{_note_names(columns, by_hazard)} {verb} on this chart ({reason}); see {where}."


def _label_terms(column: Column) -> list[str]:
    """Words a title uses to name a column: its metric label (without the period), its measure, and its
    hazard or category."""
    terms = [column.label.split(" \u2014 ")[0].split(" - ")[0].split(",")[0], _measure(column)]
    if column.hazard is not None:
        terms.append(metrics.HAZARD_LABELS[column.hazard])
    if column.category is not None:
        terms.append(column.category.value)
    return [t.strip().lower() for t in terms if t.strip()]


def _chart_title(
    title: str | None, plotted: list[Column], left_out: list[Column], by_hazard: bool = False
) -> str:
    """[M12, UI review M3] A chart's title names only what it plots: the model's title is kept unless it names
    a column that is not plotted (and no plotted column has the same name); otherwise the plotted columns'
    short labels (D79: "Hurricane, Inland Flooding"; the subtitle names the measure)."""
    default = title_text(plotted, by_hazard)
    if not title or not left_out:
        return title or default
    shared = {t for c in plotted for t in _label_terms(c)}
    named = [t for c in left_out for t in _label_terms(c) if t not in shared and t in title.lower()]
    return default if named else title


def _series(
    matrix: Matrix, columns: list[Column], rows: list[Row], in_table: frozenset[str] = frozenset()
) -> tuple[list[ChartSeries], list[str], list[Column]]:
    """Chart series from the resolved view. One axis only: columns that cannot share the first column's axis
    are left out of the chart (never merged) and listed in the notes, which point at the table when the answer
    shows one with those columns (`in_table`), otherwise at the CSV export."""
    notes: list[str] = []
    if not columns:
        return [], notes, []
    plotted, left_out = _plotted(columns, rows)
    by_hazard = matrix.kind == MatrixKind.HUB_BREAKDOWN
    for reason, cols in left_out:
        notes.append(chart_note(reason, cols, all(c.key in in_table for c in cols), by_hazard))
    labels = header_labels(plotted, by_hazard)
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
                        label=name if len(plotted) == 1 else f"{name} - {labels[col.key]}",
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
    return series, notes, plotted


def _cards(columns: list[Column], rows: list[Row], headers: dict[str, str]) -> list[MetricCard]:
    return [
        MetricCard(
            hub_id=r.hub_id,
            hub_name=r.hub_name,
            column_key=c.key,
            label=headers.get(c.key, c.label),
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


def resolved_breakdown(matrix: Matrix) -> ResolvedBreakdown | None:
    """D50: the hub breakdown's index, ranks and shares, copied from the stored context (never computed)."""
    ctx = matrix.context
    if not isinstance(ctx, HubBreakdownContext):
        return None
    hazards = list(
        dict.fromkeys([*(r.hazard for r in matrix.rows if r.hazard), *ctx.shares, *ctx.hazard_ranks])
    )
    return ResolvedBreakdown(
        hub_id=ctx.hub_id,
        index=ctx.index,
        index_rank=ctx.index_rank,
        dominant=ctx.dominant,
        hazards={h: HazardStanding(share=ctx.shares.get(h), rank=ctx.hazard_ranks.get(h)) for h in hazards},
        category_totals=dict(ctx.category_totals),
    )


def csv_url(conversation_id: str, component: TableComponent) -> str:
    view = component.model_dump_json(exclude_none=True)
    return (
        f"/api/conversations/{quote(conversation_id, safe='')}/evidence/"
        f"{quote(component.evidence_id, safe='')}.csv?view={quote(view, safe='')}"
    )


def resolve_component(
    matrix: Matrix,
    component: TableComponent,
    conversation_id: str | None = None,
    in_table: frozenset[str] = frozenset(),
) -> ResolvedTable:
    """Resolve one component of any type against its evidence. `in_table`: the column keys of this evidence
    that a table of the same answer shows (a chart's notes then point there instead of the CSV)."""
    columns, rows, excluded = _apply_view(matrix, component)
    keys = [c.key for c in columns]
    series: list[ChartSeries] = []
    notes: list[str] = []
    by_hazard = matrix.kind == MatrixKind.HUB_BREAKDOWN  # rows are the hazards: no "All hazards" header
    headers = header_labels(columns, by_hazard)  # [D79] short header labels; the subtitle names the measure
    title = component.title or (title_text(columns, by_hazard) if columns else "Distribution hubs")
    if component.type in CHART_TYPES:
        series, notes, plotted = _series(matrix, columns, rows, in_table)
        left_out = [c for c in columns if c not in plotted]
        title = _chart_title(component.title, plotted, left_out, by_hazard)
    cards = _cards(columns, rows, headers) if component.type == "metric_cards" else []
    return ResolvedTable(
        type=component.type,
        title=title,
        evidence_id=matrix.evidence_id or component.evidence_id,
        columns=[resolved_column(c, headers[c.key]) for c in columns],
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
        breakdown=resolved_breakdown(matrix),
    )


# --------------------------------------------------------------------------- CSV (§5.7)


def _csv_value(value: float | None) -> str:
    """Full precision as a plain decimal (QA-18: never scientific notation). The digits are those of repr(),
    the shortest text that parses back to the identical float (JS Number() included), so formatting the
    exported value with the shared UI formatter gives exactly the displayed value."""
    if value is None:
        return ""
    text = format(Decimal(repr(float(value))), "f")
    return text


def csv_status(status: str, source_error: SourceErrorCode | None = None) -> str:
    """Readable status of a CSV line (QA-18): 'Value', 'Zero', 'Not applicable', 'Insufficient data',
    'Unavailable', or 'Unavailable: source failed (...); try again later' after a failed source request."""
    text = metrics.CELL_STATUS_TEXT[status]
    if source_error is not None:
        return f"{text}: {metrics.source_failure_text(source_error)}"
    return text


def _source_text(column: Column) -> str:
    """'FEMA NRI December 2025', 'Open-Meteo ERA5' (the version is not repeated when the name has it)."""
    version = column.dataset_version
    if not version:
        return column.source
    return column.source if version in column.source else f"{column.source} {version}"


# --------------------------------------------------------------------------- untrusted text (M9, D72)
# Hub names are user-entered. Wherever they leave the app as text (model instructions, CSV), they are made
# single-line and, in CSV data cells, neutralised against spreadsheet formula execution (OWASP CSV injection).


def single_line(text: str, max_len: int | None = None) -> str:
    """`text` as one printable line: control and format characters and line/paragraph separators become
    spaces, runs of whitespace collapse to one space, and the result is cut to `max_len` characters (an
    ellipsis marks the cut)."""
    cleaned = "".join(" " if _unsafe_char(ch) else ch for ch in text)
    cleaned = " ".join(cleaned.split())
    if max_len is not None and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _unsafe_char(ch: str) -> bool:
    category = unicodedata.category(ch)
    return category[0] == "C" or category in ("Zl", "Zp")


FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def csv_text(text: str) -> str:
    """A CSV text cell that a spreadsheet never executes: a leading `= + - @`, tab or CR gets a `'` prefix,
    and line breaks become spaces (a quoted multi-line cell would otherwise start a line that simple readers
    take for a `#` comment or a new row). Only for text fields; numeric cells are written unchanged (a
    negative number stays a number)."""
    prefix = "'" if text.startswith(FORMULA_TRIGGERS) else ""
    return prefix + _LINE_BREAKS.sub(" ", text)


_LINE_BREAKS = re.compile(r"\r\n|[\r\n\v\f\x1c-\x1e\x85  ]")


_COMMA_FORMULA = re.compile(r',(\s*"?\s*)([=+\-@])')  # also `,"=..."`: the reader unquotes the cell


def csv_comment_text(text: str) -> str:
    """Untrusted text inside a `#` comment line: one line, and no comma-separated part that a spreadsheet
    would read as a formula cell (comment lines are written raw, so a comma starts a new cell)."""
    return _COMMA_FORMULA.sub(r",\1'\2", single_line(text))


def matrix_csv(matrix: Matrix, component: TableComponent) -> str:
    """The same resolved rows and columns the component shows, one line per (row, column), at full
    precision with unit and status columns. Data rows carry readable labels only (hub names, hazard names,
    readable statuses); comment lines carry the machine keys, evidence id, versions, periods and attribution
    (D39, QA-18)."""
    columns, rows, excluded = _apply_view(matrix, component)
    eid = matrix.evidence_id or component.evidence_id
    names = {h.hub_id: h.name for h in matrix.hub_snapshots} | {r.hub_id: r.hub_name for r in matrix.rows}
    out = io.StringIO()
    out.write(f"# Evidence {eid} ({matrix.kind.value}) generated {matrix.generated_at.isoformat()}\n")
    for c in columns:
        period = f"{c.period.start.isoformat()} to {c.period.end.isoformat()}" if c.period else "n/a"
        display = metrics.display_rule_text(c.unit, c.decimals)
        out.write(
            f"# Column {c.key}: {c.label} [{c.unit}] | source {_source_text(c)} | period {period}"
            f" | displayed with {display}\n"
        )
    for hub_id in dict.fromkeys([*(r.hub_id for r in rows), *(e.hub_id for e in excluded)]):
        out.write(f"# Hub {hub_id}: {csv_comment_text(names.get(hub_id, hub_id))}\n")
    for s in matrix.sources:
        accessed = s.accessed_at.isoformat() if s.accessed_at else "n/a"
        out.write(
            f"# Source {s.name} | version {s.dataset_version or 'n/a'} | accessed {accessed} | {s.url}\n"
        )
        out.write(f"# Attribution: {s.attribution_text}\n")
    for e in excluded:
        name = csv_comment_text(names.get(e.hub_id, e.hub_id))
        out.write(f"# Excluded {name}: {csv_comment_text(e.reason)}\n")
    breakdown = resolved_breakdown(matrix)
    if breakdown is not None:
        name = csv_comment_text(names.get(breakdown.hub_id, breakdown.hub_id))
        loss_unit = next(
            (c.unit for c in matrix.columns if c.metric_id == BREAKDOWN_RANKED_COLUMN),
            metrics.LOSS_PER_MILLION_UNIT,
        )
        out.write(_breakdown_header(breakdown, name, loss_unit))
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_FIELDS)
    for r in rows:
        standing = None
        if breakdown is not None and r.hazard is not None:
            standing = breakdown.hazards.get(r.hazard)
        for c in columns:
            cell = r.cells.get(c.key)
            if cell is None:
                continue
            ranked = standing if c.key == BREAKDOWN_RANKED_COLUMN else None
            writer.writerow(
                (
                    "" if r.rank is None else r.rank,
                    csv_text(r.hub_name),  # text cells: formula-safe (D72); numbers unchanged
                    csv_text(metrics.HAZARD_LABELS[r.hazard]) if r.hazard else "",
                    csv_text(r.period_label or ""),
                    csv_text(c.label),  # D35: readable label; the machine key is in the "# Column" line
                    csv_text(c.unit),
                    _csv_value(cell.value),
                    csv_text(csv_status(cell.status.value, cell.source_error)),
                    "" if cell.coverage is None else cell.coverage.valid_days,
                    "" if cell.coverage is None else cell.coverage.expected_days,
                    "" if cell.value_date is None else cell.value_date.isoformat(),
                    _csv_value(ranked.share) if ranked else "",
                    _rank_text(ranked.rank) if ranked else "",
                )
            )
    return out.getvalue()


def _rank_text(rank: RankAmongHubs | None) -> str:
    return "" if rank is None or rank.rank is None else f"{rank.rank} of {rank.of}"


def _breakdown_header(breakdown: ResolvedBreakdown, hub_name: str, unit: str) -> str:
    """D50: the hub's building-loss index and its rank among the active hubs, as a header line. [M12, D73]
    Then one line per category total (the category's hazards named), as the breakdown component shows them."""
    rank = _rank_text(breakdown.index_rank)
    suffix = f" | rank {rank} among active hubs" if rank else ""
    lines = [f"# Building-loss index of {hub_name}: {_header_value(breakdown.index, unit)}{suffix}\n"]
    for category, cell in breakdown.category_totals.items():
        hazards = " + ".join(metrics.HAZARD_LABELS[h] for h in metrics.CATEGORY_HAZARDS[category])
        lines.append(f"# {category.value} building-loss index ({hazards}): {_header_value(cell, unit)}\n")
    return "".join(lines)


def _header_value(cell: Cell | None, unit: str) -> str:
    """Full precision with the breakdown's loss unit ($ per $1M/yr; %/yr in evidence stored before D79)."""
    if cell is not None and cell.value is not None:
        return f"{_csv_value(cell.value)} {unit}"
    if cell is not None:
        return csv_status(cell.status.value, cell.source_error)
    return "Unavailable"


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
    # M5b (QA-05): codes added after M6
    LimitationCode.NOT_APPLICABLE_HAZARD: ("not applicable",),
    LimitationCode.NOT_COMPARABLE_COVERAGE: ("not comparable", "fewer days", "not ranked"),
    LimitationCode.PERIOD_CLIPPED: ("clipped", "effective period", "beyond the latest available"),
    LimitationCode.COUNTY_DOLLAR_SCALE: ("scale with", "county size", "large counties"),
    LimitationCode.FREQUENCY_BASIS_DIFFERS: ("hazard-specific unit", "across hazards", "record period"),
}
_WORD = re.compile(r"[a-z0-9%]+(?:[-'][a-z0-9]+)*")
_STOP = frozenset(
    "the a an and or of to in on for is are be it its this that these those with as by not no from at than "
    "only may can was were has have values value data".split()
)


def _norm(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 2}


def _restates(caveat: str, limitation: str) -> bool:
    """QA-05: the caveat repeats the limitation: one contains the other, the texts are near-identical, or
    nearly every content word of the caveat appears in the limitation."""
    c, lim = _norm(caveat), _norm(limitation)
    if not c:
        return True
    if c in lim or lim in c or SequenceMatcher(None, c, lim).ratio() > 0.75:
        return True
    words = _content_words(caveat)
    return len(words) >= 4 and len(words & _content_words(limitation)) >= 0.8 * len(words)


def dedupe_caveats(caveats: list[str], limitations: list[LimitationView]) -> list[str]:
    """Drop caveats that repeat a shown limitation (by its code's key phrases, containment, near-identical
    text or near-complete word overlap) or another caveat. Caveats about anything else are kept as written."""
    shown = {lim.code for lim in limitations}
    kept: list[str] = []
    for caveat in caveats:
        low = caveat.lower()
        repeats_limitation = any(
            phrase in low for code in shown for phrase in _LIMITATION_PHRASES.get(code, ())
        ) or any(_restates(caveat, lim.text) for lim in limitations)
        if not repeats_limitation and not any(_restates(caveat, k) and _restates(k, caveat) for k in kept):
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


def run_result_ids(events: Sequence[sqlite3.Row]) -> list[str]:
    """Evidence ids a run produced or reused, in event order (no duplicates). A `reused` tool event points at
    earlier evidence through its payload (traceable reuse, M4b)."""
    ids: list[str] = []
    for e in events:
        eid = e["evidence_id"]
        if eid is None and e["status"] == EventStatus.REUSED.value and e["payload_json"]:
            eid = json.loads(e["payload_json"]).get("evidence_id")
        if eid and eid not in ids:
            ids.append(eid)
    return ids


def _compact(value: Any) -> Any:
    """Arguments without null fields (what the model actually set), for a readable trace."""
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


def _model_detail(payload: dict[str, Any]) -> str | None:
    calls = [c for c in payload.get("tool_calls") or [] if isinstance(c, str)]
    tools = [c for c in calls if not c.startswith("final_result")]
    if tools:
        return f"called {', '.join(tools)}"
    return "wrote the answer" if calls else None


def _trace_event(e: sqlite3.Row) -> TraceEvent:
    """One run_events row as a typed trace event (QA-09). Tool payloads written before M5b were the bare
    arguments, or {"args", "warnings"}; both still read."""
    raw = json.loads(e["payload_json"]) if e["payload_json"] else None
    payload = raw if isinstance(raw, dict) else {}
    kind, status = e["kind"], e["status"]
    fields: dict[str, Any] = {}
    detail = e["error"]
    evidence_id = e["evidence_id"]
    if kind in (EventKind.TOOL_CALL.value, EventKind.TOOL_VALIDATION.value) and raw is not None:
        tagged = "args" in payload and isinstance(payload.get("args"), dict | type(None))
        args = payload.get("args") if tagged else raw
        if args is not None:
            fields["arguments"] = json.dumps(_compact(args), separators=(", ", ": "), default=str)[:2000]
        if tagged:
            warnings = [w for w in payload.get("warnings") or [] if isinstance(w, str)]
            fields["warnings"] = warnings
            fields["source_requests"] = [
                SourceRequestTelemetry.model_validate(r) for r in payload.get("source_requests") or []
            ]
            if payload.get("cache") is not None:
                fields["cache"] = TraceCache.model_validate(payload["cache"])
            if detail is None and warnings:
                detail = " ".join(warnings)
            if evidence_id is None and status == EventStatus.REUSED.value:
                evidence_id = payload.get("evidence_id")
    elif kind == EventKind.MODEL_REQUEST.value and payload:
        fields["input_tokens"] = payload.get("input_tokens")
        fields["output_tokens"] = payload.get("output_tokens")
        if detail is None:
            detail = _model_detail(payload)
    elif detail is None and e["payload_json"]:
        detail = e["payload_json"][:500]
    return TraceEvent(
        seq=e["seq"],
        kind=kind,
        name=e["name"],
        status=status,
        started_at=e["started_at"],
        duration_ms=e["duration_ms"],
        detail=detail,
        evidence_id=evidence_id,
        **fields,
    )


def _trace(
    db_path: Path,
    run_id: str,
    usage_json: str | None,
    started: str,
    finished: str | None,
    reader: RunReader = store,
) -> TraceView:
    events = [_trace_event(e) for e in reader.list_events(db_path, run_id)]
    usage = UsageView(**json.loads(usage_json)) if usage_json else None
    duration = None
    if finished:
        duration = round(
            (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds() * 1000
        )
    return TraceView(events=events, usage=usage, duration_ms=duration)


def source_issues(matrices: list[Matrix]) -> list[SourceIssue]:
    """QA-17: the sources that failed for some hubs of the evidence shown (from `Cell.source_error`), one
    readable issue per source and error code."""
    grouped: dict[tuple[str, SourceErrorCode], tuple[list[str], list[str]]] = {}
    for m in matrices:
        sources = {c.key: c.source for c in m.columns}
        names = {h.hub_id: h.name for h in m.hub_snapshots}
        holders = [(r.hub_id, r.hub_name, r.cells) for r in m.rows] + [
            (e.hub_id, names.get(e.hub_id, e.hub_id), e.cells) for e in m.excluded
        ]
        for _, hub_name, cells in holders:
            for key, cell in cells.items():
                if cell.source_error is None:
                    continue
                source = sources.get(key) or metrics.source_of_key(key) or ""
                hubs, evidence = grouped.setdefault((source, cell.source_error), ([], []))
                if hub_name not in hubs:
                    hubs.append(hub_name)
                if m.evidence_id and m.evidence_id not in evidence:
                    evidence.append(m.evidence_id)
    return [
        SourceIssue(
            source=metrics.SOURCE_NAMES.get(source, source),
            code=code,
            hubs=hubs,
            evidence_ids=evidence,
            retryable=code in metrics.RETRYABLE_SOURCE_ERRORS,
            message=metrics.source_failure_message(source, code, hubs),
        )
        for (source, code), (hubs, evidence) in grouped.items()
    ]


def build_degraded(matrices: list[Matrix], conversation_id: str) -> list[ResolvedTable]:
    """§5.6: the components of a partial run, built from the evidence it stored or reused, with fixed titles
    and no LLM text (the status banner explains what failed)."""
    return [
        resolve_component(
            m,
            TableComponent(
                evidence_id=m.evidence_id or "",
                title=f"Partial result: {', '.join(dict.fromkeys(c.label for c in m.columns))}",
            ),
            conversation_id,
        )
        for m in matrices
        if m.columns
    ]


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
        in_table: dict[str, set[str]] = {}
        for c in answer.components:
            if c.type == "table" and c.evidence_id in evidence:
                shown = _apply_view(evidence[c.evidence_id], c)[0]
                in_table.setdefault(c.evidence_id, set()).update(col.key for col in shown)
        components = [
            resolve_component(
                evidence[c.evidence_id], c, conversation_id, frozenset(in_table.get(c.evidence_id, ()))
            )
            for c in answer.components
            if c.evidence_id in evidence
        ]
    else:  # partial or failed run: the evidence it produced or reused, as plain tables, no LLM text
        own = run_result_ids(reader.list_events(db_path, run_id))
        evidence = {
            k: Matrix.model_validate_json(v)
            for k, v in reader.get_evidence(db_path, conversation_id, own).items()
        }
        matrices = [evidence[i] for i in own if i in evidence]
        components = build_degraded(matrices, conversation_id)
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
        source_issues=source_issues(matrices),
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


# --------------------------------------------------------------------------- live progress (M12, D74 U21)


def _named_ids(value: Any, hubs: set[str], metric_ids: set[str]) -> None:
    """Hub and metric ids named anywhere in a tool's arguments (hub_id / hub_ids, metric_id / metric_ids)."""
    if isinstance(value, list):
        for v in value:
            _named_ids(v, hubs, metric_ids)
        return
    if not isinstance(value, dict):
        return
    for key, v in value.items():
        if key in ("hub_id", "metric_id") and isinstance(v, str):
            (hubs if key == "hub_id" else metric_ids).add(v)
        elif key in ("hub_ids", "metric_ids") and isinstance(v, list):
            (hubs if key == "hub_ids" else metric_ids).update(x for x in v if isinstance(x, str))
        else:
            _named_ids(v, hubs, metric_ids)


def _progress_step(e: sqlite3.Row, hubs: set[str], metric_ids: set[str]) -> ProgressStep:
    """A run_events row as a progress step: kind, status, tool name, arguments and the sources they ask for.
    The error / repair text, results and model text are never read."""
    kind, status = e["kind"], e["status"]
    raw = json.loads(e["payload_json"]) if e["payload_json"] else None
    payload = raw if isinstance(raw, dict) else {}
    fields: dict[str, Any] = {}
    if kind == EventKind.TOOL_CALL.value and raw is not None:
        args = payload.get("args") if "args" in payload else raw
        if isinstance(args, dict):
            fields["arguments"] = json.dumps(_compact(args), separators=(", ", ": "), default=str)[:2000]
            own: set[str] = set()
            _named_ids(args, hubs, own)
            metric_ids.update(own)
            fields["sources"] = sorted({metrics.REGISTRY[m].source for m in own if m in metrics.REGISTRY})
    elif kind == EventKind.MODEL_REQUEST.value:
        calls = [c for c in payload.get("tool_calls") or [] if isinstance(c, str)]
        fields["tool_calls"] = [c for c in calls if not c.startswith("final_result")]
        fields["wrote_answer"] = any(c.startswith("final_result") for c in calls)
    return ProgressStep(
        seq=e["seq"],
        kind=kind,
        status=status,
        name=e["name"] if kind != EventKind.MODEL_REQUEST.value else None,
        duration_ms=e["duration_ms"],
        **fields,
    )


def build_progress(
    db_path: Path, conversation_id: str, hub_names: dict[str, str], now: datetime | None = None
) -> ProgressView | None:
    """The conversation's running run so far (None: no such conversation). Read-only: two statements, no
    effect on the run. `hub_names` maps hub ids to display names (the registry, archived hubs included)."""
    exists, running = store.running_run(db_path, conversation_id)
    if not exists:
        return None
    if running is None:
        return ProgressView(running=False)
    run_id, started_at = running
    hubs: set[str] = set()
    metric_ids: set[str] = set()
    steps = [_progress_step(e, hubs, metric_ids) for e in store.list_events(db_path, run_id)]
    elapsed = (now or datetime.now(UTC)) - datetime.fromisoformat(started_at)
    return ProgressView(
        running=True,
        run_id=run_id,
        elapsed_ms=max(0, round(elapsed.total_seconds() * 1000)),
        steps=steps,
        hub_names={h: hub_names[h] for h in sorted(hubs) if h in hub_names},
        metric_labels={m: metrics.REGISTRY[m].label for m in sorted(metric_ids) if m in metrics.REGISTRY},
    )
