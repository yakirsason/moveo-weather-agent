"""Deterministic analytical engine: builds typed `Matrix` results (A3, D24). Pure: no I/O, no clock calls.

Layout:
- shared: `SourceData` (inputs the tool wrapper already fetched), `cell_for` (the ONE metric dispatch, by the
  metric's registry source), columns, numeric filters, competition ranking, ranking / comparison / hub list;
- FEMA section (M2): FEMA cell calculation and the per-hub hazard breakdown.
Weather (M3) plugs in by adding its inputs to `SourceData`, a source branch in `cell_for` and a
`dataset_version` branch; ranking, comparison and filters then work for weather metrics unchanged.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app import metrics
from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Column,
    ComparisonContext,
    DominantHazard,
    Exclusion,
    FemaCountyRecord,
    HazardCode,
    HubBreakdownContext,
    HubListContext,
    HubSnapshot,
    LimitationCode,
    Matrix,
    MatrixKind,
    MetricFilter,
    MetricRequest,
    RankAmongHubs,
    RankingContext,
    Region,
    Row,
    SourceRef,
)

Order = Literal["desc", "asc"]

# =========================================================================== shared


@dataclass(frozen=True)
class SourceData:
    """Source inputs for one engine call, fetched beforehand by the tool wrapper (keeps the engine pure)."""

    fema: Mapping[str, FemaCountyRecord] = field(default_factory=dict)  # county FIPS -> NRI record
    # M3: weather inputs (e.g. daily series per hub and period) go here.

    @property
    def fema_version(self) -> str | None:
        versions = sorted({r.nri_version for r in self.fema.values() if r.nri_version})
        return ", ".join(versions) or None


@dataclass(frozen=True)
class CellResult:
    """One hub x one metric. Aggregates also carry their dominant hazard and Not-Applicable hazards."""

    cell: Cell
    dominant: DominantHazard | None = None
    not_applicable: tuple[HazardCode, ...] = ()
    aggregated: bool = False


def dataset_version(request: MetricRequest, data: SourceData) -> str | None:
    if metrics.REGISTRY[request.metric_id].source == metrics.FEMA_SOURCE:
        return data.fema_version
    return None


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
        return f"{label} ({request.hazard.value})"
    if request.category:
        return f"{label} ({request.category.value})"
    return label


def exclusion_reason(flt: MetricFilter, cell: Cell) -> str:
    """'<value> <metric>, not <op> <threshold>', e.g. '29 freezing days, not > 30'; a missing value names its
    status instead of a number (D10: never treated as 0)."""
    decimals = metrics.REGISTRY[flt.metric.metric_id].decimals
    shown = cell.status.value.replace("_", " ") if cell.value is None else format_number(cell.value, decimals)
    threshold = format_number(flt.value, 10)
    return f"{shown} {_filter_label(flt.metric)}, not {_OP_SYMBOLS[flt.op]} {threshold}"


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
        columns.setdefault(
            metrics.column_key(flt.metric), make_column(flt.metric, dataset_version(flt.metric, data))
        )
    kept: list[HubSnapshot] = []
    cells: dict[str, dict[str, Cell]] = {}
    per_filter: dict[int, list[CellResult]] = {i: [] for i in range(len(filters))}
    excluded: list[Exclusion] = []
    for hub in hubs:
        hub_cells: dict[str, Cell] = {}
        reason = None
        for i, flt in enumerate(filters):
            result = cell_for(flt.metric, hub, data)
            per_filter[i].append(result)
            hub_cells[metrics.column_key(flt.metric)] = result.cell
            value = result.cell.value
            if value is None or not _OPS[flt.op](value, flt.value):
                reason = exclusion_reason(flt, result.cell)
                break
        if reason is None:
            kept.append(hub)
            cells[hub.hub_id] = hub_cells
        else:
            excluded.append(Exclusion(hub_id=hub.hub_id, reason=reason))
    return FilterOutcome(
        kept=kept,
        columns=list(columns.values()),
        cells=cells,
        results=[(flt.metric, per_filter[i]) for i, flt in enumerate(filters)],
        excluded=excluded,
    )


# --------------------------------------------------------------------------- limitations


def _limitations(
    entries: Iterable[tuple[MetricRequest, list[CellResult]]], *, incomplete: bool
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
        dominant = [r.dominant for r in results if r.dominant is not None]
        if request.metric_id == "aggregate_building_loss_rate" and request.category is None and dominant:
            if sum(1 for d in dominant if d.hazard == HazardCode.IFLD) * 2 > len(dominant):
                add(LimitationCode.IFLD_DOMINANT)
    if incomplete:
        add(LimitationCode.INCOMPLETE_DATA)
    return codes


_MISSING = (CellStatus.INSUFFICIENT_DATA, CellStatus.UNAVAILABLE)


def _no_value_reason(cell: Cell) -> str:
    if cell.status == CellStatus.NOT_APPLICABLE:
        return "not applicable: FEMA does not model this hazard for the county (not 0, not missing data)"
    return f"no comparable value ({cell.status.value})"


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
    column = make_column(metric, dataset_version(metric, data))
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
    ranked = rank(rows, column.key, order)
    no_value = [
        Exclusion(hub_id=r.hub_id, reason=_no_value_reason(r.cells[column.key]))
        for r in ranked
        if r.rank is None
    ]
    excluded = [*outcome.excluded, *no_value]
    shown = [r for r in ranked if r.rank is not None]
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
        ),
        excluded=excluded,
        limitation_codes=_limitations([(metric, results), *outcome.results], incomplete=missing_values),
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
    requests = list({metrics.column_key(m): m for m in metric_requests}.values())
    columns = [make_column(m, dataset_version(m, data)) for m in requests]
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
    highest: dict[str, list[str]] = {}
    for column in all_columns:
        values = {r.hub_id: r.cells[column.key].value for r in rows if r.cells[column.key].value is not None}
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
        context=ComparisonContext(filters=list(filters), highest=highest, dominant=dominant),
        excluded=outcome.excluded,
        limitation_codes=_limitations(
            [*((r, results[c.key]) for r, c in zip(requests, columns, strict=True)), *outcome.results],
            incomplete=incomplete,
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
    versions = sorted({c.dataset_version for c in matrix.columns if c.dataset_version})
    ctx = matrix.context
    if isinstance(ctx, HubBreakdownContext):
        parts = [matrix.kind.value, metric_part, f"hub {ctx.hub_id}", f"{len(matrix.rows)} hazards"]
    else:
        parts = [matrix.kind.value, metric_part, f"{len(matrix.rows)} hubs"]
    if isinstance(ctx, RankingContext) and ctx.limit:
        parts.append(f"top {ctx.limit}")
    if isinstance(ctx, HubListContext) and ctx.region:
        parts.append(f"region {ctx.region}")
    if isinstance(ctx, RankingContext | ComparisonContext) and ctx.filters:
        parts.append(
            "filters "
            + " and ".join(
                f"{metrics.column_key(f.metric)} {f.op} {format_number(f.value, 10)}" for f in ctx.filters
            )
        )
    if matrix.excluded:
        parts.append(f"{len(matrix.excluded)} excluded")
    if versions:
        parts.append("FEMA NRI " + "/".join(versions))
    return " | ".join(parts)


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
