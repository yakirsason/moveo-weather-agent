"""Deterministic analytical engine: builds typed `Matrix` results (A3, D24). Pure: no I/O, no clock calls.

One calculation path (`metric_cells`) feeds every tool; M2/M3 extend it (comparison, filters, grouping).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Literal

from app import metrics
from app.contracts import (
    Cell,
    CellStatus,
    Column,
    DominantHazard,
    Exclusion,
    FemaCountyRecord,
    HazardCode,
    HubListContext,
    HubSnapshot,
    LimitationCode,
    Matrix,
    MatrixKind,
    MetricRequest,
    RankingContext,
    Region,
    Row,
    SourceRef,
)

Order = Literal["desc", "asc"]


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
    versions = sorted({c.dataset_version for c in matrix.columns if c.dataset_version})
    parts = [matrix.kind.value, metric_part, f"{len(matrix.rows)} hubs"]
    if isinstance(matrix.context, RankingContext) and matrix.context.limit:
        parts.append(f"top {matrix.context.limit}")
    if isinstance(matrix.context, HubListContext) and matrix.context.region:
        parts.append(f"region {matrix.context.region}")
    if versions:
        parts.append("FEMA NRI " + "/".join(versions))
    return " | ".join(parts)
