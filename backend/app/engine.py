"""Deterministic analytical engine: builds typed `Matrix` results (A3, D24). Pure: no I/O, no clock calls.

Layout:
- shared: `SourceData` (inputs the tool wrapper already fetched: FEMA records, weather series and resolved
  periods), `column_for` / `cell_for` (the ONE metric dispatch, by the metric's registry source), numeric
  filters, competition ranking, ranking / comparison (FEMA, weather or mixed) / grouped history / hub list;
- FEMA section (M2): FEMA cell calculation and the per-hub hazard breakdown;
- weather section (M3): weather columns and cells, descriptive time series;
- source failures (M5b): `apply_source_failures` marks the cells of hubs whose source request failed.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app import metrics, periods
from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Column,
    ComparisonContext,
    DailyWeather,
    DominantHazard,
    Exclusion,
    FemaCountyRecord,
    GroupBy,
    HazardCode,
    HubBreakdownContext,
    HubListContext,
    HubSnapshot,
    LimitationCode,
    Matrix,
    MatrixKind,
    MetricFilter,
    MetricRequest,
    PeriodRange,
    PeriodSpec,
    RankAmongHubs,
    RankingContext,
    Region,
    Row,
    SeriesStats,
    SourceErrorCode,
    SourceRef,
    TimeSeriesContext,
)

Order = Literal["desc", "asc"]
WEATHER_DATASET = "ERA5"

# =========================================================================== shared


@dataclass(frozen=True)
class SourceData:
    """Source inputs for one engine call, fetched beforehand by the tool wrapper (keeps the engine pure)."""

    fema: Mapping[str, FemaCountyRecord] = field(default_factory=dict)  # county FIPS -> NRI record
    weather: Mapping[str, DailyWeather] = field(default_factory=dict)  # hub_id -> ERA5 daily series
    periods: Mapping[str, PeriodRange] = field(default_factory=dict)  # period_key(spec) -> resolved period
    requested: Mapping[str, PeriodRange] = field(default_factory=dict)  # period_key -> requested (if clipped)

    @property
    def fema_version(self) -> str | None:
        versions = sorted({r.nri_version for r in self.fema.values() if r.nri_version})
        return ", ".join(versions) or None

    def period_for(self, request: MetricRequest) -> PeriodRange:
        try:
            return self.periods[period_key(request)]
        except KeyError:
            raise metrics.MetricValidationError(
                f"The period of {request.metric_id} was not resolved"
            ) from None


def period_key(request: MetricRequest) -> str:
    """Stable key of a request's period spec (the tool wrapper resolves each distinct spec once)."""
    return request.period.model_dump_json() if request.period is not None else ""


@dataclass(frozen=True)
class CellResult:
    """One hub x one metric. Aggregates also carry their dominant hazard and Not-Applicable hazards."""

    cell: Cell
    dominant: DominantHazard | None = None
    not_applicable: tuple[HazardCode, ...] = ()
    aggregated: bool = False


def dataset_version(request: MetricRequest, data: SourceData) -> str | None:
    source = metrics.REGISTRY[request.metric_id].source
    if source == metrics.FEMA_SOURCE:
        return data.fema_version
    if source == metrics.WEATHER_SOURCE:
        return WEATHER_DATASET
    return None


def column_for(request: MetricRequest, data: SourceData) -> Column:
    """Column of one request: FEMA columns are keyed by metric/hazard/category, weather columns by metric and
    resolved period (`<metric_id>:<period label>`)."""
    if metrics.is_weather(request.metric_id):
        column = weather_column(request, data.period_for(request))
        requested = data.requested.get(period_key(request))
        return column.model_copy(update={"requested_period": requested}) if requested else column
    return make_column(request, dataset_version(request, data))


def make_column(request: MetricRequest, dataset_version: str | None) -> Column:
    definition = metrics.validate(request)
    return Column(
        key=metrics.column_key(request),
        metric_id=definition.metric_id,
        label=metrics.column_label(request),
        unit=metrics.unit_for(request),
        dimension=definition.dimension,
        hazard=request.hazard,
        category=request.category,
        source=definition.source,
        dataset_version=dataset_version,
        decimals=definition.decimals,
    )


def cell_for(request: MetricRequest, hub: HubSnapshot, data: SourceData) -> CellResult:
    """The single metric dispatch: every tool computes cells through here."""
    source = metrics.REGISTRY[request.metric_id].source
    if source == metrics.FEMA_SOURCE:
        return fema_cell(request, data.fema.get(hub.county_fips))
    if source == metrics.WEATHER_SOURCE:
        period = data.period_for(request)
        return CellResult(
            metrics.weather_cell(request.metric_id, data.weather.get(hub.hub_id), period.start, period.end)
        )
    raise metrics.MetricValidationError(f"No calculation for metric {request.metric_id!r} ({source})")


def rank(rows: list[Row], column: str, order: Order = "desc") -> list[Row]:
    """Competition ranking (1, 2, 2, 4) at full float precision; equal values share a rank and list each
    other in `tied_with`. Stable display order: value, then hub_id. Rows without a value are unranked and
    placed last."""
    numeric = [r for r in rows if r.cells[column].value is not None]
    other = sorted((r for r in rows if r.cells[column].value is None), key=lambda r: r.hub_id)
    sign = -1 if order == "desc" else 1
    numeric.sort(key=lambda r: (sign * r.cells[column].value, r.hub_id))  # type: ignore[operator]
    ranked = []
    for r in numeric:
        v = r.cells[column].value
        better = sum(
            1
            for o in numeric
            if (o.cells[column].value > v if order == "desc" else o.cells[column].value < v)
        )  # type: ignore[operator]
        tied = [o.hub_id for o in numeric if o is not r and o.cells[column].value == v]
        ranked.append(r.model_copy(update={"rank": better + 1, "tied_with": tied}))
    return ranked + [r.model_copy(update={"rank": None, "tied_with": []}) for r in other]


def rank_among(hub_id: str, values: Mapping[str, float | None]) -> RankAmongHubs:
    """Competition rank (highest first) of one hub among the hubs that have a value."""
    comparable = {h: v for h, v in values.items() if v is not None}
    mine = comparable.get(hub_id)
    if mine is None:
        return RankAmongHubs(rank=None, of=len(comparable))
    return RankAmongHubs(
        rank=1 + sum(1 for v in comparable.values() if v > mine),
        of=len(comparable),
        tied_with=sorted(h for h, v in comparable.items() if v == mine and h != hub_id),
    )


# --------------------------------------------------------------------------- numeric filters (P4, M2)

_OPS: dict[str, Callable[[float, float], bool]] = {
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}
_OP_SYMBOLS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def format_number(value: float, decimals: int) -> str:
    """Compact display of a number in an exclusion reason: integers without decimals, others rounded to the
    metric's decimals (3 significant digits if that would show 0)."""
    if float(value).is_integer():
        return str(int(value))
    if decimals == 0:
        return str(round(value))
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return f"{value:.3g}" if float(text) == 0 else text


def _filter_label(request: MetricRequest) -> str:
    label = request.metric_id.replace("_", " ")
    if request.hazard:
        return f"{label} ({metrics.HAZARD_LABELS[request.hazard]})"  # D51/QA-10: hazard name, not code
    if request.category:
        return f"{label} ({request.category.value})"
    return label


def exclusion_reason(flt: MetricFilter, cell: Cell) -> str:
    """'<value> <metric>, not <op> <threshold>', e.g. '29 freezing days, not > 30'; a missing value names its
    status instead of a number (D10: never treated as 0)."""
    decimals = metrics.REGISTRY[flt.metric.metric_id].decimals
    unit = metrics.unit_for(flt.metric)
    if cell.value is None:
        shown = metrics.CELL_STATUS_TEXT[cell.status].lower()
    elif unit in metrics.DISPLAY_RULES:  # [D79] as the table shows it ("1,893", "14.6", "<0.01")
        shown = metrics.format_display(cell.value, unit, decimals)
    else:
        shown = format_number(cell.value, decimals)
    threshold = format_number(flt.value, 10)
    return f"{shown} {_filter_label(flt.metric)}, not {_OP_SYMBOLS[flt.op]} {threshold}"


def filter_text(flt: MetricFilter) -> str:
    """Filter description for the evidence index, e.g. 'freezing_days 2025-01-01..2025-12-31 gt 30'."""
    spec = flt.metric.period
    period = ""
    if spec is not None:
        period = f" {spec.start}..{spec.end}" if spec.start else f" {spec.relative.value}{spec.n or ''}"
    return f"{metrics.column_key(flt.metric)}{period} {flt.op} {format_number(flt.value, 10)}"


def comparability(request: MetricRequest, cells: Mapping[str, Cell]) -> dict[str, str]:
    """D34: which valued cells are NOT eligible for ranking, filtering or "highest", with the reason.

    The rule comes from the Metric Registry (`MetricDefinition.comparability`), never from the prompt:
    - "always": release-based values (FEMA) are always comparable;
    - "equal_coverage" (counts, totals, extremes): only hubs observed on as many days as the best-covered
      hub are comparable (equal partial coverage, e.g. year to date for every hub, is comparable);
    - "min_coverage" (normalised values, D43 revised by D61): a hub is eligible when it has at least
      `min_coverage` of the period's days, OR when every compared hub (every hub with a value) has identical
      observed days. "Identical" means the same (valid_days, expected_days) pair over the same column/period:
      the strongest equality the data model supports, since a Cell stores day counts, not which days were
      valid. The exception is all-or-nothing; if any compared hub differs, `min_coverage` applies per hub.
      Partial coverage stays shown and is disclosed (PARTIAL_COVERAGE).
    Missing days are never imputed. Returns hub_id -> reason for valued but non-comparable cells."""
    definition = metrics.REGISTRY[request.metric_id]
    valued = {h: c for h, c in cells.items() if c.value is not None and c.coverage is not None}
    if definition.comparability == "always" or not valued:
        return {}
    label = definition.label.lower()
    reasons: dict[str, str] = {}
    if definition.comparability == "equal_coverage":
        best = max(c.coverage.valid_days for c in valued.values())  # type: ignore[union-attr]
        for hub_id, c in valued.items():
            cov = c.coverage
            assert cov is not None
            if cov.valid_days < best:
                shown = format_number(c.value or 0.0, definition.decimals)
                reasons[hub_id] = (
                    f"not comparable: {shown} {label} from {cov.valid_days} of {cov.expected_days} days with "
                    f"data; comparable hubs have {best} of {cov.expected_days} days (a count or total needs "
                    "equal coverage; no extrapolation)"
                )
        return reasons
    minimum = definition.min_coverage or 1.0
    observed = {(c.coverage.valid_days, c.coverage.expected_days) for c in valued.values()}  # type: ignore[union-attr]
    if len(observed) == 1:  # D61: identical observed days for every compared hub
        return {}
    for hub_id, c in valued.items():
        cov = c.coverage
        assert cov is not None
        share = cov.valid_days / cov.expected_days if cov.expected_days else 0.0
        if share < minimum:
            shown = format_number(c.value or 0.0, definition.decimals)
            reasons[hub_id] = (
                f"not comparable: {shown} {definition.unit} {label} from {cov.valid_days} of "
                f"{cov.expected_days} days with data ({share * 100:.0f}% coverage; this metric needs at "
                f"least {minimum * 100:.0f}%, or the same observed days for every compared hub)"
            )
    return reasons


@dataclass(frozen=True)
class FilterOutcome:
    kept: list[HubSnapshot]
    columns: list[Column]  # one column per distinct filter metric (shown for the kept hubs)
    cells: dict[str, dict[str, Cell]]  # kept hub_id -> filter column key -> cell
    results: list[tuple[MetricRequest, list[CellResult]]]
    excluded: list[Exclusion]


def apply_filters(
    hubs: Sequence[HubSnapshot], filters: Sequence[MetricFilter], data: SourceData
) -> FilterOutcome:
    """Every filter must hold. A hub whose filter value is missing is excluded with its status as the reason;
    filtering never drops a hub silently."""
    columns: dict[str, Column] = {}
    for flt in filters:
        column = column_for(flt.metric, data)
        columns.setdefault(column.key, column)
    kept: list[HubSnapshot] = []
    cells: dict[str, dict[str, Cell]] = {}
    per_filter: dict[int, list[CellResult]] = {i: [] for i in range(len(filters))}
    excluded: list[Exclusion] = []
    # Every filter value of every candidate hub first: comparability (D34) is decided among all candidates.
    computed = {hub.hub_id: [cell_for(flt.metric, hub, data) for flt in filters] for hub in hubs}
    not_comparable = [
        comparability(flt.metric, {h: computed[h][i].cell for h in computed}) for i, flt in enumerate(filters)
    ]
    for hub in hubs:
        hub_cells: dict[str, Cell] = {}
        reason = None
        for i, flt in enumerate(filters):
            result = computed[hub.hub_id][i]
            per_filter[i].append(result)
            hub_cells[column_for(flt.metric, data).key] = result.cell
            value = result.cell.value
            if hub.hub_id in not_comparable[i]:
                reason = not_comparable[i][hub.hub_id]
                break
            if value is None or not _OPS[flt.op](value, flt.value):
                reason = exclusion_reason(flt, result.cell)
                break
        if reason is None:
            kept.append(hub)
            cells[hub.hub_id] = hub_cells
        else:
            excluded.append(Exclusion(hub_id=hub.hub_id, reason=reason, cells=hub_cells))
    return FilterOutcome(
        kept=kept,
        columns=list(columns.values()),
        cells=cells,
        results=[(flt.metric, per_filter[i]) for i, flt in enumerate(filters)],
        excluded=excluded,
    )


# --------------------------------------------------------------------------- limitations


def _limitations(
    entries: Iterable[tuple[MetricRequest, list[CellResult]]],
    *,
    incomplete: bool,
    columns: Iterable[Column] = (),
) -> list[LimitationCode]:
    codes: list[LimitationCode] = []

    def add(code: LimitationCode) -> None:
        if code not in codes:
            codes.append(code)

    for request, results in entries:
        for code in metrics.REGISTRY[request.metric_id].limitation_codes:
            if code != LimitationCode.POTENTIAL_HAZARD_OVERLAP:  # added below only for real aggregates
                add(code)
        if any(r.aggregated for r in results):
            add(LimitationCode.POTENTIAL_HAZARD_OVERLAP)
            if any(r.not_applicable for r in results):
                add(LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO)
        if any(not r.aggregated and r.cell.status == CellStatus.NOT_APPLICABLE for r in results):
            add(LimitationCode.NOT_APPLICABLE_HAZARD)
        if any(_partial(r.cell) for r in results):
            add(LimitationCode.PARTIAL_COVERAGE)
        if comparability(request, {str(i): r.cell for i, r in enumerate(results)}):
            add(LimitationCode.NOT_COMPARABLE_COVERAGE)
        dominant = [r.dominant for r in results if r.dominant is not None]
        if request.metric_id == "aggregate_building_loss_rate" and request.category is None and dominant:
            if sum(1 for d in dominant if d.hazard == HazardCode.IFLD) * 2 > len(dominant):
                add(LimitationCode.IFLD_DOMINANT)
    if incomplete:
        add(LimitationCode.INCOMPLETE_DATA)
    if any(c.requested_period is not None for c in columns):
        add(LimitationCode.PERIOD_CLIPPED)
    return codes


_MISSING = (CellStatus.INSUFFICIENT_DATA, CellStatus.UNAVAILABLE)


def _partial(cell: Cell) -> bool:
    return cell.coverage is not None and 0 < cell.coverage.valid_days < cell.coverage.expected_days


def _no_value_reason(cell: Cell) -> str:
    if cell.coverage is not None:  # weather: no valid day in the period
        return _unavailable_reason(cell)
    if cell.status == CellStatus.NOT_APPLICABLE:
        return "not applicable: FEMA does not model this hazard for the county (not 0, not missing data)"
    return f"no comparable value ({metrics.CELL_STATUS_TEXT[cell.status].lower()})"


# --------------------------------------------------------------------------- ranking and comparison


def build_ranking(
    *,
    metric: MetricRequest,
    hubs: list[HubSnapshot],
    data: SourceData,
    order: Order,
    limit: int | None,
    generated_at: datetime,
    sources: list[SourceRef],
    filters: Sequence[MetricFilter] = (),
) -> Matrix:
    """Rank hubs by one metric after the numeric filters. The matrix also shows the filter columns."""
    outcome = apply_filters(hubs, filters, data)
    column = column_for(metric, data)
    rows: list[Row] = []
    results: list[CellResult] = []
    dominant: dict[str, DominantHazard] = {}
    for hub in outcome.kept:
        result = cell_for(metric, hub, data)
        results.append(result)
        if result.dominant is not None:
            dominant[hub.hub_id] = result.dominant
        cells = {column.key: result.cell}
        cells.update({k: c for k, c in outcome.cells[hub.hub_id].items() if k != column.key})
        rows.append(Row(hub_id=hub.hub_id, hub_name=hub.name, cells=cells))
    not_comparable = comparability(metric, {r.hub_id: r.cells[column.key] for r in rows})
    set_aside = [r for r in rows if r.hub_id in not_comparable]
    ranked = rank([r for r in rows if r.hub_id not in not_comparable], column.key, order)
    no_value = [
        Exclusion(hub_id=r.hub_id, reason=_no_value_reason(r.cells[column.key]), cells=r.cells)
        for r in ranked
        if r.rank is None
    ]
    non_comparable = [
        Exclusion(hub_id=r.hub_id, reason=not_comparable[r.hub_id], cells=r.cells) for r in set_aside
    ]
    excluded = [*outcome.excluded, *non_comparable, *no_value]
    shown = [r for r in ranked if r.rank is not None]
    ranked_count = len(shown)
    if limit is not None:
        shown = shown[:limit]
    shown_ids = {r.hub_id for r in shown}
    excluded_ids = {e.hub_id for e in excluded}
    missing_values = any(r.cells[column.key].status in _MISSING for r in ranked if r.rank is None) or any(
        r.cell.status in _MISSING for _, rs in outcome.results for r in rs
    )
    return Matrix(
        kind=MatrixKind.RANKING,
        columns=[column, *(c for c in outcome.columns if c.key != column.key)],
        rows=shown,
        context=RankingContext(
            sort_column=column.key,
            order=order,
            limit=limit,
            dominant={k: v for k, v in dominant.items() if k in shown_ids},
            filters=list(filters),
            ranked_count=ranked_count,
        ),
        excluded=excluded,
        limitation_codes=_limitations(
            [(metric, results), *outcome.results],
            incomplete=missing_values,
            columns=[column, *outcome.columns],
        ),
        hub_snapshots=[h for h in hubs if h.hub_id in shown_ids or h.hub_id in excluded_ids],
        sources=sources,
        generated_at=generated_at,
    )


def build_comparison(
    *,
    metric_requests: list[MetricRequest],
    hubs: list[HubSnapshot],
    data: SourceData,
    generated_at: datetime,
    sources: list[SourceRef],
    filters: Sequence[MetricFilter] = (),
) -> Matrix:
    """Hubs x metrics side by side (no ranks). Rows keep the selection order; a hub without data keeps its
    row with `unavailable` cells. `highest` names the leader of each column (computed, never by the LLM)."""
    outcome = apply_filters(hubs, filters, data)
    requests = list({column_for(m, data).key: m for m in metric_requests}.values())
    columns = [column_for(m, data) for m in requests]
    keys = {c.key for c in columns}
    results: dict[str, list[CellResult]] = {c.key: [] for c in columns}
    dominant: dict[str, dict[str, DominantHazard]] = {}
    rows: list[Row] = []
    for hub in outcome.kept:
        cells: dict[str, Cell] = {}
        for request, column in zip(requests, columns, strict=True):
            result = cell_for(request, hub, data)
            results[column.key].append(result)
            cells[column.key] = result.cell
            if result.dominant is not None:
                dominant.setdefault(column.key, {})[hub.hub_id] = result.dominant
        cells.update({k: c for k, c in outcome.cells[hub.hub_id].items() if k not in keys})
        rows.append(Row(hub_id=hub.hub_id, hub_name=hub.name, cells=cells))
    all_columns = [*columns, *(c for c in outcome.columns if c.key not in keys)]
    by_key = {column_for(m, data).key: m for m in [*requests, *(f.metric for f in filters)]}
    highest: dict[str, list[str]] = {}
    not_comparable: dict[str, list[str]] = {}
    for column in all_columns:
        cells_by_hub = {r.hub_id: r.cells[column.key] for r in rows}
        excluded_here = comparability(by_key[column.key], cells_by_hub)
        if excluded_here:
            not_comparable[column.key] = sorted(excluded_here)
        values = {
            h: c.value for h, c in cells_by_hub.items() if c.value is not None and h not in excluded_here
        }
        if values:
            top = max(values.values())
            highest[column.key] = sorted(h for h, v in values.items() if v == top)
    incomplete = any(c.status in _MISSING for r in rows for c in r.cells.values()) or any(
        r.cell.status in _MISSING for _, rs in outcome.results for r in rs
    )
    return Matrix(
        kind=MatrixKind.COMPARISON,
        columns=all_columns,
        rows=rows,
        context=ComparisonContext(
            filters=list(filters), highest=highest, dominant=dominant, not_comparable=not_comparable
        ),
        excluded=outcome.excluded,
        limitation_codes=_limitations(
            [*((r, results[c.key]) for r, c in zip(requests, columns, strict=True)), *outcome.results],
            incomplete=incomplete,
            columns=all_columns,
        ),
        hub_snapshots=list(hubs),
        sources=sources,
        generated_at=generated_at,
    )


def build_hub_list(*, hubs: list[HubSnapshot], region: Region | None, generated_at: datetime) -> Matrix:
    return Matrix(
        kind=MatrixKind.HUB_LIST,
        columns=[],
        rows=[Row(hub_id=h.hub_id, hub_name=h.name, cells={}) for h in hubs],
        context=HubListContext(region=region),
        hub_snapshots=hubs,
        generated_at=generated_at,
    )


def summarize(matrix: Matrix) -> str:
    """One-line description used in the conversation's evidence index (run_events.summary)."""
    metric_part = ", ".join(c.key for c in matrix.columns) or "hubs"
    versions = sorted(
        {c.dataset_version for c in matrix.columns if c.dataset_version and c.source == metrics.FEMA_SOURCE}
    )
    ctx = matrix.context
    if isinstance(ctx, HubBreakdownContext):
        parts = [matrix.kind.value, metric_part, f"hub {ctx.hub_id}", f"{len(matrix.rows)} hazards"]
    else:
        parts = [matrix.kind.value, metric_part, f"{len({r.hub_id for r in matrix.rows})} hubs"]
    if isinstance(ctx, TimeSeriesContext):
        parts.append(f"by {ctx.group_by.value}: {', '.join(ctx.period_labels)}")
    if any(c.source == metrics.WEATHER_SOURCE for c in matrix.columns):
        parts.append("Open-Meteo ERA5 (modelled)")
    if isinstance(ctx, RankingContext) and ctx.limit:
        parts.append(f"top {ctx.limit}")
    if isinstance(ctx, HubListContext) and ctx.region:
        parts.append(f"region {ctx.region}")
    filters = ctx.filters if isinstance(ctx, RankingContext | ComparisonContext | TimeSeriesContext) else []
    if filters:
        parts.append("filters " + " and ".join(filter_text(f) for f in filters))
    if matrix.excluded:
        parts.append(f"{len(matrix.excluded)} excluded")
    if versions:
        parts.append("FEMA NRI " + "/".join(versions))
    parts.extend(_index_details(matrix))
    return " | ".join(parts)


INDEX_MAX_HUB_IDS = 10


def _index_details(matrix: Matrix) -> list[str]:
    """[M4b] What the agent needs to recognise and reuse evidence without calling a tool again (QA-08):
    hubs in row order (= rank order for rankings), readable column labels (to word answers without internal
    ids, QA-10), and the effective period with clipping and coverage as computed (D33, QA-12)."""
    details: list[str] = []
    hub_ids = list(dict.fromkeys(r.hub_id for r in matrix.rows))
    if hub_ids and not isinstance(matrix.context, HubBreakdownContext):
        shown = ", ".join(hub_ids[:INDEX_MAX_HUB_IDS])
        more = len(hub_ids) - INDEX_MAX_HUB_IDS
        details.append(f"hubs {shown}" + (f" +{more} more" if more > 0 else ""))
    if matrix.excluded:
        details.append("excluded " + ", ".join(dict.fromkeys(e.hub_id for e in matrix.excluded)))
    if matrix.columns:
        details.append("labels " + "; ".join(f'{c.key} = "{c.label}" ({c.unit})' for c in matrix.columns))
    periods: list[str] = []
    for c in matrix.columns:
        if c.period is None:
            continue
        text = f"{c.period.start.isoformat()}..{c.period.end.isoformat()}"
        if c.requested_period is not None:
            text += f" (clipped; requested to {c.requested_period.end.isoformat()})"
        if text not in periods:
            periods.append(text)
    if periods:
        details.append("effective period " + ", ".join(periods))
    cells = [cell for r in matrix.rows for cell in r.cells.values()]
    if any(c.coverage is not None and c.coverage.valid_days < c.coverage.expected_days for c in cells):
        details.append("partial coverage (see each cell's coverage)")
    return details


# =========================================================================== FEMA (M2)

_FEMA_PER_HAZARD: dict[str, Callable[[FemaCountyRecord, HazardCode], Cell]] = {
    "building_loss_rate": metrics.building_loss_rate,
    "building_expected_annual_loss": metrics.building_expected_annual_loss,
    "building_exposure": metrics.building_exposure,
    "hazard_frequency": metrics.hazard_frequency,
}
_FEMA_AGGREGATE: dict[str, Callable[[FemaCountyRecord, Category | None], metrics.AggregateResult]] = {
    "aggregate_building_loss_rate": metrics.aggregate_building_loss_rate,
    "building_expected_annual_loss": metrics.aggregate_building_expected_annual_loss,
}


def _dominant(result: metrics.AggregateResult) -> DominantHazard | None:
    total = result.cell.value or 0.0
    if result.cell.status != CellStatus.VALUE or total <= 0:
        return None
    hazard, value = max(result.contributions.items(), key=lambda kv: (kv[1], kv[0].value))
    return DominantHazard(hazard=hazard, share=value / total)


def fema_cell(request: MetricRequest, record: FemaCountyRecord | None) -> CellResult:
    """FEMA metric cell for one county record (None = the source returned no record: unavailable)."""
    if record is None:
        return CellResult(Cell(status=CellStatus.UNAVAILABLE))
    if request.hazard is not None and request.metric_id in _FEMA_PER_HAZARD:
        return CellResult(_FEMA_PER_HAZARD[request.metric_id](record, request.hazard))
    if request.hazard is None and request.metric_id in _FEMA_AGGREGATE:
        result = _FEMA_AGGREGATE[request.metric_id](record, request.category)
        return CellResult(result.cell, _dominant(result), result.not_applicable, aggregated=True)
    raise metrics.MetricValidationError(f"No calculation for metric {request.metric_id!r}")


_BREAKDOWN_METRICS = ("building_loss_rate", "building_expected_annual_loss")


def _breakdown_column(metric_id: str, version: str | None) -> Column:
    d = metrics.REGISTRY[metric_id]
    return Column(
        key=metric_id,
        metric_id=metric_id,
        label=d.label,
        unit=d.unit,
        dimension=d.dimension,
        source=d.source,
        dataset_version=version,
        decimals=d.decimals,
    )


def build_hub_breakdown(
    *,
    hub: HubSnapshot,
    peers: list[HubSnapshot],
    data: SourceData,
    generated_at: datetime,
    sources: list[SourceRef],
) -> Matrix:
    """One hub's FEMA profile: rows = the 10 hazards (largest loss rate first) with loss rate and expected
    annual loss; context = building-loss index, its rank among `peers`, dominant hazard and shares, category
    totals, and each hazard's loss-rate rank among `peers` (all active hubs, including `hub`)."""
    peers = peers if any(p.hub_id == hub.hub_id for p in peers) else [*peers, hub]
    version = data.fema_version
    columns = [_breakdown_column(m, version) for m in _BREAKDOWN_METRICS]
    record = data.fema.get(hub.county_fips)
    order = {h: i for i, h in enumerate(HazardCode)}
    rows = []
    for hazard in HazardCode:
        cells = {
            "building_loss_rate": metrics.building_loss_rate(record, hazard)
            if record
            else Cell(status=CellStatus.UNAVAILABLE),
            "building_expected_annual_loss": metrics.building_expected_annual_loss(record, hazard)
            if record
            else Cell(status=CellStatus.UNAVAILABLE),
        }
        rows.append(Row(hub_id=hub.hub_id, hub_name=hub.name, hazard=hazard, cells=cells))
    rows.sort(
        key=lambda r: (
            r.cells["building_loss_rate"].value is None,
            -(r.cells["building_loss_rate"].value or 0.0),
            order[r.hazard],  # type: ignore[index]
        )
    )

    index = CellResult(Cell(status=CellStatus.UNAVAILABLE))
    shares: dict[HazardCode, float] = {}
    category_totals: dict[Category, Cell] = {}
    if record is not None:
        aggregate = metrics.aggregate_building_loss_rate(record)
        index = CellResult(aggregate.cell, _dominant(aggregate), aggregate.not_applicable, aggregated=True)
        if aggregate.cell.status == CellStatus.VALUE and aggregate.cell.value:
            shares = {h: v / aggregate.cell.value for h, v in aggregate.contributions.items()}
        category_totals = {c: metrics.aggregate_building_loss_rate(record, c).cell for c in Category}

    def peer_values(compute: Callable[[FemaCountyRecord], Cell]) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for p in peers:
            rec = data.fema.get(p.county_fips)
            out[p.hub_id] = compute(rec).value if rec is not None else None
        return out

    index_rank = rank_among(hub.hub_id, peer_values(lambda r: metrics.aggregate_building_loss_rate(r).cell))
    hazard_ranks = {
        h: rank_among(hub.hub_id, peer_values(lambda r, h=h: metrics.building_loss_rate(r, h)))
        for h in HazardCode
    }
    incomplete = index.cell.status in _MISSING or any(p.county_fips not in data.fema for p in peers)
    codes = _limitations(
        [
            (MetricRequest(metric_id="aggregate_building_loss_rate"), [index]),
            (
                MetricRequest(metric_id="building_expected_annual_loss", hazard=HazardCode.IFLD),
                [CellResult(r.cells["building_loss_rate"]) for r in rows],  # per-hazard rows: N/A flagged
            ),
        ],
        incomplete=incomplete,
    )
    return Matrix(
        kind=MatrixKind.HUB_BREAKDOWN,
        columns=columns,
        rows=rows,
        context=HubBreakdownContext(
            hub_id=hub.hub_id,
            index=index.cell,
            index_rank=index_rank,
            dominant=index.dominant,
            shares=shares,
            category_totals=category_totals,
            hazard_ranks=hazard_ranks,
            peer_hub_ids=[p.hub_id for p in peers],
        ),
        limitation_codes=[c for c in codes if c != LimitationCode.IFLD_DOMINANT],
        hub_snapshots=[hub, *(p for p in peers if p.hub_id != hub.hub_id)],
        sources=sources,
        generated_at=generated_at,
    )


# =========================================================================== weather (M3)
# Weather matrices are built from Open-Meteo ERA5 daily series (one per hub) and resolved periods. Every
# weather cell carries its coverage; missing days are never zero (D10). Time series are descriptive only
# (DESCRIPTIVE_NOT_TREND).


def weather_column(request: MetricRequest, period: PeriodRange, group_by: GroupBy | None = None) -> Column:
    """Column for a weather metric over one resolved period. The key embeds the period label, so several
    periods of the same metric can sit side by side in one comparison."""
    definition = metrics.validate(request)
    token = periods.period_label(period.start, period.end)  # machine-stable key part (D35)
    readable = periods.readable_period(period.start, period.end)  # D51: what users read
    return Column(
        key=f"{definition.metric_id}:{token}",
        metric_id=definition.metric_id,
        label=f"{definition.label} — {readable}",  # D35/D51: readable label; the key stays machine-readable
        unit=definition.unit,
        dimension=definition.dimension,
        period=period,
        group_by=group_by,
        source=definition.source,
        dataset_version=WEATHER_DATASET,
        decimals=definition.decimals,
    )


def _weather_codes(cells: list[Cell], *, series: bool = False) -> list[LimitationCode]:
    codes = list(metrics.WEATHER_LIMITATIONS)
    if series:
        codes.append(LimitationCode.DESCRIPTIVE_NOT_TREND)
    if any(c.coverage and 0 < c.coverage.valid_days < c.coverage.expected_days for c in cells):
        codes.append(LimitationCode.PARTIAL_COVERAGE)
    if any(c.status == CellStatus.UNAVAILABLE for c in cells):
        codes.append(LimitationCode.INCOMPLETE_DATA)
    return codes


def _unavailable_reason(cell: Cell) -> str:
    return (
        "no weather data for the period (unavailable)"
        if cell.status == CellStatus.UNAVAILABLE
        else (f"no comparable value ({metrics.CELL_STATUS_TEXT[cell.status].lower()})")
    )


def _with_explicit_period(request: MetricRequest, period: PeriodRange) -> MetricRequest:
    """The request with its period pinned to the resolved dates (one key per distinct range)."""
    return request.model_copy(update={"period": PeriodSpec(start=period.start, end=period.end)})


def build_weather_ranking(
    *,
    metric: MetricRequest,
    period: PeriodRange,
    hubs: list[HubSnapshot],
    weather: Mapping[str, DailyWeather],
    order: Order,
    limit: int | None,
    generated_at: datetime,
    sources: list[SourceRef],
) -> Matrix:
    """Rank hubs by one weather metric over one resolved period (`weather` keyed by hub_id). Delegates to
    `build_ranking`: a hub without any valid day is excluded with its reason (never ranked as 0); partial
    coverage is ranked and flagged PARTIAL_COVERAGE."""
    metric = _with_explicit_period(metric, period)
    data = SourceData(weather=weather, periods={period_key(metric): period})
    return build_ranking(
        metric=metric,
        hubs=hubs,
        data=data,
        order=order,
        limit=limit,
        generated_at=generated_at,
        sources=sources,
    )


def build_weather_comparison(
    *,
    requests: list[tuple[MetricRequest, PeriodRange]],
    hubs: list[HubSnapshot],
    weather: Mapping[str, DailyWeather],
    generated_at: datetime,
    sources: list[SourceRef],
) -> Matrix:
    """Hubs x (metric, period) columns (one row per hub); identical pairs are merged. Delegates to
    `build_comparison`."""
    resolved = [_with_explicit_period(m, p) for m, p in requests]
    periods_by_key = {period_key(m): p for m, (_, p) in zip(resolved, requests, strict=True)}
    return build_comparison(
        metric_requests=resolved,
        hubs=hubs,
        data=SourceData(weather=weather, periods=periods_by_key),
        generated_at=generated_at,
        sources=sources,
    )


def series_stats(hub_id: str, column: str, points: list[tuple[str, Cell]]) -> SeriesStats:
    """Descriptive first/last/change/min/max over the buckets that have a value (no trend inference)."""
    valued = [(label, cell.value) for label, cell in points if cell.value is not None]
    if not valued:
        return SeriesStats(hub_id=hub_id, column=column, periods_with_value=0)
    (first_label, first), (last_label, last) = valued[0], valued[-1]
    min_label, min_value = min(valued, key=lambda lv: lv[1])
    max_label, max_value = max(valued, key=lambda lv: lv[1])
    return SeriesStats(
        hub_id=hub_id,
        column=column,
        periods_with_value=len(valued),
        first_label=first_label,
        first=first,
        last_label=last_label,
        last=last,
        change=last - first,
        min=min_value,
        min_label=min_label,
        max=max_value,
        max_label=max_label,
    )


def build_time_series(
    *,
    requests: list[MetricRequest],
    period: PeriodRange,
    group_by: GroupBy,
    hubs: list[HubSnapshot],
    weather: Mapping[str, DailyWeather],
    generated_at: datetime,
    sources: list[SourceRef],
    max_months: int = 60,
) -> Matrix:
    """One row per hub x bucket (year or month, clipped to the period), one column per weather metric,
    plus descriptive `period_stats` per hub x column. Carries DESCRIPTIVE_NOT_TREND."""
    buckets = periods.group_buckets(period.start, period.end, group_by, max_months=max_months)
    columns: list[Column] = []
    for request in requests:
        column = weather_column(request, period, group_by)
        if column.key not in {c.key for c in columns}:
            columns.append(column)
    rows: list[Row] = []
    stats: list[SeriesStats] = []
    for h in hubs:
        hub_rows = [
            Row(
                hub_id=h.hub_id,
                hub_name=h.name,
                period_label=b.label,
                cells={
                    c.key: metrics.weather_cell(c.metric_id, weather.get(h.hub_id), b.start, b.end)
                    for c in columns
                },
            )
            for b in buckets
        ]
        rows.extend(hub_rows)
        stats.extend(
            series_stats(h.hub_id, c.key, [(r.period_label or "", r.cells[c.key]) for r in hub_rows])
            for c in columns
        )
    return Matrix(
        kind=MatrixKind.TIME_SERIES,
        columns=columns,
        rows=rows,
        context=TimeSeriesContext(
            group_by=group_by, period_labels=[b.label for b in buckets], period_stats=stats
        ),
        limitation_codes=_weather_codes([c for r in rows for c in r.cells.values()], series=True),
        hub_snapshots=list(hubs),
        sources=sources,
        generated_at=generated_at,
    )


def build_grouped_comparison(
    *,
    requests: list[MetricRequest],
    period: PeriodRange,
    group_by: GroupBy,
    hubs: list[HubSnapshot],
    data: SourceData,
    generated_at: datetime,
    sources: list[SourceRef],
    filters: Sequence[MetricFilter] = (),
    max_months: int = 60,
) -> Matrix:
    """compare_hubs with group_by: numeric filters first (excluded hubs keep their reasons), then the yearly
    or monthly time series of the kept hubs (`build_time_series`)."""
    outcome = apply_filters(hubs, filters, data)
    matrix = build_time_series(
        requests=requests,
        period=period,
        group_by=group_by,
        hubs=outcome.kept,
        weather=data.weather,
        generated_at=generated_at,
        sources=sources,
        max_months=max_months,
    )
    requested = data.requested.get(period_key(requests[0])) if requests else None
    columns = [c.model_copy(update={"requested_period": requested}) for c in matrix.columns]
    codes = list(matrix.limitation_codes)
    missing = any(r.cell.status in _MISSING for _, rs in outcome.results for r in rs)
    codes += [c for c in _limitations(outcome.results, incomplete=missing, columns=columns) if c not in codes]
    context = matrix.context.model_copy(update={"filters": list(filters)})
    return Matrix.model_validate(
        {
            **matrix.model_dump(),
            "context": context.model_dump(),
            "columns": [c.model_dump() for c in columns],
            "excluded": [e.model_dump() for e in outcome.excluded],
            "limitation_codes": codes,
            "hub_snapshots": [h.model_dump() for h in hubs],
        }
    )


# =========================================================================== source failures (M5b, QA-17)

SourceFailures = Mapping[str, Mapping[str, SourceErrorCode]]  # column source -> hub_id -> why it failed


def apply_source_failures(matrix: Matrix, failed: SourceFailures) -> Matrix:
    """Mark every `unavailable` cell of a hub whose source request failed with `Cell.source_error`, and give
    an exclusion caused by it a "source failed (retry later)" reason, so it never reads like a source that
    answered without data for the period. Only cells of columns from the failed source are marked; values
    are never touched. `failed` maps a column source (`metrics.FEMA_SOURCE`, `metrics.WEATHER_SOURCE`) to
    hub_id -> error code."""
    if not any(failed.values()):
        return matrix
    sources = {c.key: c.source for c in matrix.columns}

    def mark(
        hub_id: str, cells: dict[str, Cell]
    ) -> tuple[dict[str, Cell], list[tuple[str, SourceErrorCode]]]:
        out: dict[str, Cell] = {}
        marked: list[tuple[str, SourceErrorCode]] = []
        for key, cell in cells.items():
            source = sources.get(key) or metrics.source_of_key(key)
            code = failed.get(source, {}).get(hub_id) if source else None
            if code is not None and cell.status == CellStatus.UNAVAILABLE:
                out[key] = cell.model_copy(update={"source_error": code})
                if (source, code) not in marked:
                    marked.append((source, code))  # type: ignore[arg-type]
            else:
                out[key] = cell
        return out, marked

    rows = [r.model_copy(update={"cells": mark(r.hub_id, r.cells)[0]}) for r in matrix.rows]
    excluded: list[Exclusion] = []
    for e in matrix.excluded:
        cells, marked = mark(e.hub_id, e.cells)
        reason = e.reason
        if marked:
            failure = "; ".join(metrics.source_failure_reason(src, code) for src, code in marked)
            reason = failure if "unavailable" in reason else f"{reason}; {failure}"
        excluded.append(e.model_copy(update={"cells": cells, "reason": reason}))
    context = matrix.context
    if isinstance(context, HubBreakdownContext):
        code = failed.get(metrics.FEMA_SOURCE, {}).get(context.hub_id)
        if code is not None:

            def fema_mark(cell: Cell) -> Cell:
                return (
                    cell.model_copy(update={"source_error": code})
                    if cell.status == CellStatus.UNAVAILABLE
                    else cell
                )

            context = context.model_copy(
                update={
                    "index": fema_mark(context.index) if context.index else None,
                    "category_totals": {k: fema_mark(c) for k, c in context.category_totals.items()},
                }
            )
    return matrix.model_copy(update={"rows": rows, "excluded": excluded, "context": context})
