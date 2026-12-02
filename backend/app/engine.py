"""Deterministic analytical engine: builds typed `Matrix` results (A3, D24). Pure: no I/O, no clock calls.

One calculation path (`metric_cells`) feeds every tool; M2/M3 extend it (comparison, filters, grouping).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Literal

from app import metrics, periods
from app.contracts import (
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
    HubListContext,
    HubSnapshot,
    LimitationCode,
    Matrix,
    MatrixKind,
    MetricRequest,
    PeriodRange,
    RankingContext,
    Region,
    Row,
    SeriesStats,
    SourceRef,
    TimeSeriesContext,
)

Order = Literal["desc", "asc"]
WEATHER_DATASET = "ERA5"


def make_column(request: MetricRequest, dataset_version: str | None) -> Column:
    definition = metrics.validate(request)
    return Column(
        key=metrics.column_key(request),
        metric_id=definition.metric_id,
        label=metrics.column_label(request),
        unit=definition.unit,
        dimension=definition.dimension,
        hazard=request.hazard,
        category=request.category,
        source=definition.source,
        dataset_version=dataset_version,
        decimals=definition.decimals,
    )


def metric_cell(
    request: MetricRequest, record: FemaCountyRecord | None
) -> tuple[Cell, DominantHazard | None, tuple[HazardCode, ...]]:
    """Cell for one hub and one metric, plus the dominant hazard (aggregates) and Not-Applicable hazards."""
    if record is None:
        return Cell(status=CellStatus.UNAVAILABLE), None, ()
    if request.metric_id == "building_loss_rate":
        assert request.hazard is not None  # guaranteed by metrics.validate
        return metrics.building_loss_rate(record, request.hazard), None, ()
    if request.metric_id == "aggregate_building_loss_rate":
        result = metrics.aggregate_building_loss_rate(record, request.category)
        dominant = None
        total = result.cell.value or 0.0
        if result.cell.status == CellStatus.VALUE and total > 0:
            hazard, value = max(result.contributions.items(), key=lambda kv: (kv[1], kv[0].value))
            dominant = DominantHazard(hazard=hazard, share=value / total)
        return result.cell, dominant, result.not_applicable
    raise metrics.MetricValidationError(f"No calculation for metric {request.metric_id!r}")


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


def build_ranking(
    *,
    metric: MetricRequest,
    hubs: list[HubSnapshot],
    records: Mapping[str, FemaCountyRecord],
    order: Order,
    limit: int | None,
    generated_at: datetime,
    sources: list[SourceRef],
) -> Matrix:
    """Rank hubs by one metric. `records` is keyed by county FIPS."""
    dataset_version = next(iter(records.values())).nri_version if records else None
    column = make_column(metric, dataset_version)
    rows: list[Row] = []
    dominant: dict[str, DominantHazard] = {}
    any_na = False
    for hub in hubs:
        cell, dom, na = metric_cell(metric, records.get(hub.county_fips))
        any_na = any_na or bool(na)
        if dom is not None:
            dominant[hub.hub_id] = dom
        rows.append(Row(hub_id=hub.hub_id, hub_name=hub.name, cells={column.key: cell}))
    ranked = rank(rows, column.key, order)
    excluded = [
        Exclusion(hub_id=r.hub_id, reason=f"no comparable value ({r.cells[column.key].status.value})")
        for r in ranked
        if r.rank is None
    ]
    shown = [r for r in ranked if r.rank is not None]
    if limit is not None:
        shown = shown[:limit]
    shown_ids = {r.hub_id for r in shown}

    codes = list(metrics.REGISTRY[metric.metric_id].limitation_codes)
    if any_na and metric.metric_id == "aggregate_building_loss_rate":
        codes.append(LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO)
    if excluded:
        codes.append(LimitationCode.INCOMPLETE_DATA)
    if metric.metric_id == "aggregate_building_loss_rate" and metric.category is None and dominant:
        if sum(1 for d in dominant.values() if d.hazard == HazardCode.IFLD) * 2 > len(dominant):
            codes.append(LimitationCode.IFLD_DOMINANT)

    return Matrix(
        kind=MatrixKind.RANKING,
        columns=[column],
        rows=shown,
        context=RankingContext(
            sort_column=column.key,
            order=order,
            limit=limit,
            dominant={k: v for k, v in dominant.items() if k in shown_ids},
        ),
        excluded=excluded,
        limitation_codes=codes,
        hub_snapshots=[
            h for h in hubs if h.hub_id in shown_ids or any(e.hub_id == h.hub_id for e in excluded)
        ],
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
        {c.dataset_version for c in matrix.columns if c.dataset_version and c.source == "FEMA NRI"}
    )
    parts = [matrix.kind.value, metric_part, f"{len({r.hub_id for r in matrix.rows})} hubs"]
    if isinstance(matrix.context, TimeSeriesContext):
        parts.append(f"by {matrix.context.group_by.value}: {', '.join(matrix.context.period_labels)}")
    if any(c.source == metrics.WEATHER_SOURCE for c in matrix.columns):
        parts.append("Open-Meteo ERA5 (modelled)")
    if isinstance(matrix.context, RankingContext) and matrix.context.limit:
        parts.append(f"top {matrix.context.limit}")
    if isinstance(matrix.context, HubListContext) and matrix.context.region:
        parts.append(f"region {matrix.context.region}")
    if versions:
        parts.append("FEMA NRI " + "/".join(versions))
    return " | ".join(parts)


# =========================================================================== weather (M3)
# Weather matrices are built from Open-Meteo ERA5 daily series (one per hub) and resolved periods. Every
# weather cell carries its coverage; missing days are never zero (D10). Time series are descriptive only
# (DESCRIPTIVE_NOT_TREND).


def weather_column(request: MetricRequest, period: PeriodRange, group_by: GroupBy | None = None) -> Column:
    """Column for a weather metric over one resolved period. The key embeds the period label, so several
    periods of the same metric can sit side by side in one comparison."""
    definition = metrics.validate(request)
    label = periods.period_label(period.start, period.end)
    return Column(
        key=f"{definition.metric_id}:{label}",
        metric_id=definition.metric_id,
        label=f"{definition.label} ({label})",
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
        else (f"no comparable value ({cell.status.value})")
    )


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
    """Rank hubs by one weather metric over one period. `weather` is keyed by hub_id; a hub without data
    is excluded with its reason (never ranked as 0)."""
    column = weather_column(metric, period)
    rows = [
        Row(
            hub_id=h.hub_id,
            hub_name=h.name,
            cells={
                column.key: metrics.weather_cell(
                    metric.metric_id, weather.get(h.hub_id), period.start, period.end
                )
            },
        )
        for h in hubs
    ]
    ranked = rank(rows, column.key, order)
    excluded = [
        Exclusion(hub_id=r.hub_id, reason=_unavailable_reason(r.cells[column.key]))
        for r in ranked
        if r.rank is None
    ]
    shown = [r for r in ranked if r.rank is not None]
    if limit is not None:
        shown = shown[:limit]
    kept = {r.hub_id for r in shown} | {e.hub_id for e in excluded}
    return Matrix(
        kind=MatrixKind.RANKING,
        columns=[column],
        rows=shown,
        context=RankingContext(sort_column=column.key, order=order, limit=limit),
        excluded=excluded,
        limitation_codes=_weather_codes([r.cells[column.key] for r in ranked]),
        hub_snapshots=[h for h in hubs if h.hub_id in kept],
        sources=sources,
        generated_at=generated_at,
    )


def build_weather_comparison(
    *,
    requests: list[tuple[MetricRequest, PeriodRange]],
    hubs: list[HubSnapshot],
    weather: Mapping[str, DailyWeather],
    generated_at: datetime,
    sources: list[SourceRef],
) -> Matrix:
    """Hubs x (metric, period) columns: several metrics and several periods side by side (one row per
    hub). Identical (metric, period) pairs are merged."""
    columns: list[Column] = []
    pairs: list[tuple[MetricRequest, PeriodRange, Column]] = []
    for request, period in requests:
        column = weather_column(request, period)
        if column.key not in {c.key for c in columns}:
            columns.append(column)
            pairs.append((request, period, column))
    rows = [
        Row(
            hub_id=h.hub_id,
            hub_name=h.name,
            cells={
                col.key: metrics.weather_cell(req.metric_id, weather.get(h.hub_id), per.start, per.end)
                for req, per, col in pairs
            },
        )
        for h in hubs
    ]
    return Matrix(
        kind=MatrixKind.COMPARISON,
        columns=columns,
        rows=rows,
        context=ComparisonContext(),
        limitation_codes=_weather_codes([c for r in rows for c in r.cells.values()]),
        hub_snapshots=list(hubs),
        sources=sources,
        generated_at=generated_at,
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
