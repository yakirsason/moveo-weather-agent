"""Deterministic scoring of one evaluation turn against its case's `expect` block (no LLM judge).

Evidence first: values, orders, exclusions and structure are checked against the stored evidence matrices
(full precision, compared numerically). Narrative checks (regexes, narrative numbers) only where the case
asks for them, using the exact number matching of `evals/goldens.py` (never substrings).

Rule results are `pass`, `fail`, `not_ready` (the feature the rule needs has not landed yet: a tool, metric,
component type, parameter or limitation code) or `skip` (an alternative that the run did not use).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app import metrics
from app.contracts import (
    AgentAnswer,
    Category,
    Cell,
    CellStatus,
    Column,
    ComparisonContext,
    GroupBy,
    HazardCode,
    HubBreakdownContext,
    Matrix,
    MatrixKind,
    RankingContext,
    RunStatus,
    RunView,
    TimeSeriesContext,
)
from evals.goldens import narrative_number_satisfied, parse_numbers, within_tolerance

PASS, FAIL, NOT_READY, SKIP = "pass", "fail", "not_ready", "skip"
Spec = Mapping[str, Any]  # one entry of product_cases.json (read-only JSON)


@dataclass(frozen=True)
class RuleResult:
    rule: str
    status: str
    detail: str = ""


@dataclass(frozen=True)
class Capabilities:
    """What the application under test supports right now (detected at run time, never hard-coded)."""

    tools: Mapping[str, frozenset[str]]  # tool name -> every parameter/property name in its schema
    metrics: frozenset[str]
    component_types: frozenset[str]
    limitation_codes: frozenset[str]

    def supports_param(self, name: str) -> bool:
        return any(name in params for params in self.tools.values())


@dataclass(frozen=True)
class ToolCall:
    kind: str  # tool_call | tool_validation
    name: str | None
    status: str  # ok | reused | rejected | error
    args_json: str | None
    evidence_id: str | None
    error: str | None
    duration_ms: int | None


@dataclass
class TurnObservation:
    """Everything the scorer needs about one turn, collected in-process from the API response and store."""

    case_id: str
    run_view: RunView | None
    answer: AgentAnswer | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    model_requests: int = 0
    model_ms: int = 0
    model_messages: int | None = None  # D68 (S2): messages the run added (None: not stored)
    tool_call_sequence: list[list[str] | None] = field(default_factory=list)  # D68: tools per model response
    output_repairs: list[dict[str, str | None]] = field(
        default_factory=list
    )  # D68: rejected outputs + reason
    evidence: dict[str, Matrix] = field(default_factory=dict)  # produced, reused or referenced in the run
    origins: dict[str, list[str]] = field(default_factory=dict)  # evidence id -> produced/reused/referenced
    produced_ids: list[str] = field(default_factory=list)
    source_requests: int = 0
    latency_ms: int = 0
    error: str | None = None

    @property
    def text(self) -> str:
        """The text scope of the case conventions: answer + premise_check + caveats."""
        if self.run_view is None:
            return ""
        parts = [self.run_view.answer_markdown or "", self.run_view.premise_check or ""]
        return "\n".join([*parts, *self.run_view.caveats])


@dataclass
class ScoreContext:
    caps: Capabilities
    hub_regions: Mapping[str, str]  # active hub id -> Census region
    hub_names: Mapping[str, str]  # active hub id -> display name ("St. Louis, MO")
    global_forbidden: Sequence[str] = ()
    prior: Mapping[str, TurnObservation] = field(default_factory=dict)  # earlier turns, same conversation


# =========================================================================== readiness


def _metric_gap(caps: Capabilities, metric_id: str) -> str | None:
    return None if metric_id in caps.metrics else f"metric '{metric_id}' is not in the registry yet"


def _tools_gap(expect: Spec, caps: Capabilities) -> str | None:
    listed = list(expect.get("tools_any_of") or [])
    if expect.get("min_tool_calls", 1) >= 1 and listed and not any(t in caps.tools for t in listed):
        return f"none of the tools {listed} is available yet"
    return None


def _filters_gap(by: Spec | None, caps: Capabilities) -> str | None:
    if not by or not by.get("filters"):
        return None
    if not caps.supports_param("filters"):
        return "no tool accepts numeric 'filters' yet"
    for flt in by["filters"]:
        if gap := _metric_gap(caps, flt["metric_id"]):
            return gap
    return None


def _evidence_gap(spec: Spec, caps: Capabilities) -> str | None:
    ids = spec.get("metric_id_any_of") or [spec["metric_id"]]
    if not any(m in caps.metrics for m in ids):
        return f"none of the metrics {ids} is in the registry yet"
    if (spec.get("group_by") or spec.get("kind") == MatrixKind.TIME_SERIES.value) and not caps.supports_param(
        "group_by"
    ):
        return "no tool accepts 'group_by' (time series) yet"
    return None


def _component_gap(kind: str, caps: Capabilities) -> str | None:
    return None if kind in caps.component_types else f"component type '{kind}' is not available yet"


def readiness_reasons(expect: Spec, caps: Capabilities) -> list[str]:
    """Why the case cannot be evaluated yet (empty list = ready); mirrors the rule-level `not_ready`."""
    gaps: list[str | None] = [_tools_gap(expect, caps)]
    gaps += [_metric_gap(caps, s["metric_id"]) for s in expect.get("values", [])]
    if expect.get("ordered_by"):
        gaps += [
            _metric_gap(caps, expect["ordered_by"]["metric_id"]),
            _filters_gap(expect["ordered_by"], caps),
        ]
    entries = expect.get("ordered_hubs_by_metric") or []
    if entries and all(_metric_gap(caps, e["by"]["metric_id"]) for e in entries):
        gaps.append(f"none of the metrics {[e['by']['metric_id'] for e in entries]} is in the registry yet")
    gaps += [_metric_gap(caps, s["metric_id"]) for s in expect.get("pairwise", [])]
    gaps += [_metric_gap(caps, s["metric_id"]) for s in expect.get("ranks", [])]
    gaps += [_metric_gap(caps, s["metric_id"]) for s in expect.get("coverage", [])]
    gaps += [_evidence_gap(s, caps) for s in expect.get("evidence", [])]
    gaps += [_component_gap(k, caps) for k in expect.get("components_required", [])]
    any_of = expect.get("components_any_of") or []
    if any_of and not any(k in caps.component_types for k in any_of):
        gaps.append(f"none of the component types {any_of} is available yet")
    gaps += [
        f"limitation code '{c}' does not exist yet"
        for c in expect.get("limitations_required", [])
        if c not in caps.limitation_codes
    ]
    return list(dict.fromkeys(g for g in gaps if g))


# =========================================================================== evidence lookup


@dataclass(frozen=True)
class Found:
    evidence_id: str
    unit: str
    cell: Cell


@dataclass(frozen=True)
class _Line:
    """A row of a matrix, or the values kept for an excluded hub (D34: `Exclusion.cells`)."""

    hub_id: str
    hazard: HazardCode | None
    period_label: str | None
    cells: Mapping[str, Cell]


def _lines(matrix: Matrix) -> list[_Line]:
    rows = [_Line(r.hub_id, r.hazard, r.period_label, r.cells) for r in matrix.rows]
    return rows + [_Line(e.hub_id, None, None, e.cells) for e in matrix.excluded if e.cells]


def parse_period(text: str | None) -> tuple[date, date] | None:
    if not text:
        return None
    start, _, end = text.partition("..")
    return date.fromisoformat(start), date.fromisoformat(end)


def _label(spec: Spec) -> str:
    parts = [spec.get("hub_id") or "", spec["metric_id"]]
    parts += [str(spec[k]) for k in ("hazard", "category") if spec.get(k)]
    text = "/".join(p for p in parts if p)
    return text + (f"@{spec['period']}" if spec.get("period") else "")


# D68 (S3): a category the registry defines as exactly one hazard (e.g. Hurricane = HRCN) states the same FEMA
# quantity as that hazard: the category's building-loss index equals the hazard's building loss rate, and a
# category's expected annual loss equals the hazard's. Multi-hazard categories (Flood = IFLD + CFLD) never do.
_CATEGORY_TO_HAZARD_METRIC = {
    "aggregate_building_loss_rate": "building_loss_rate",
    "building_expected_annual_loss": "building_expected_annual_loss",
}
EXACT, EQUIVALENT = "exact", "equivalent"


def _single_hazard(category: str | None) -> str | None:
    """The one hazard of a single-hazard category in the Metric Registry, else None."""
    if category is None:
        return None
    hazards = metrics.CATEGORY_HAZARDS.get(Category(category), ())
    return hazards[0].value if len(hazards) == 1 else None


def _canonical(
    metric_id: str, hazard: str | None, category: str | None
) -> tuple[str, str | None, str | None]:
    """(metric, hazard, category) with a single-hazard category rewritten as its hazard (D68, S3)."""
    single = _single_hazard(category)
    if single is not None and hazard is None and metric_id in _CATEGORY_TO_HAZARD_METRIC:
        return _CATEGORY_TO_HAZARD_METRIC[metric_id], single, None
    return metric_id, hazard, category


def _column_match(column: Column, spec: Spec, row_hazard: HazardCode | None = None) -> str | None:
    """EXACT when the column is spec's metric/hazard/category, EQUIVALENT when it differs only by a
    single-hazard category standing for its hazard (D68, S3), else None."""
    hazard = column.hazard or row_hazard  # hub_breakdown rows carry the hazard
    mine = (
        column.metric_id,
        hazard.value if hazard else None,
        column.category.value if column.category else None,
    )
    wanted = (spec["metric_id"], spec.get("hazard"), spec.get("category"))
    if mine == wanted:
        return EXACT
    if _canonical(*mine) == _canonical(*wanted):
        return EQUIVALENT
    return None


def _column_matches(column: Column, spec: Spec, row_hazard: HazardCode | None = None) -> bool:
    return _column_match(column, spec, row_hazard) is not None


def _equivalent_cell_ok(cell: Cell) -> bool:
    """An equivalent (single-hazard category) cell counts only as a real value: a category total of 0 can
    stand for a Not Applicable hazard (counted as 0 in aggregates, D10), which the hazard itself never is."""
    return cell.status == CellStatus.VALUE


def _equivalent_column_ok(matrix: Matrix, column: Column, spec: Spec) -> bool:
    """An exact column always qualifies; an equivalent one only when every cell in it is a real value."""
    if _column_match(column, spec) != EQUIVALENT:
        return True
    return all(_equivalent_cell_ok(r.cells[column.key]) for r in matrix.rows if column.key in r.cells)


def _period_matches(column: Column, period_label: str | None, period: tuple[date, date] | None) -> bool:
    if period_label is not None:  # a time-series bucket: one whole calendar year
        if period is None or column.group_by != GroupBy.YEAR:
            return False
        year = period[0].year
        return period == (date(year, 1, 1), date(year, 12, 31)) and period_label == str(year)
    if period is None:
        return column.period is None
    return column.period is not None and (column.period.start, column.period.end) == period


def _breakdown_cells(eid: str, matrix: Matrix, spec: Spec) -> list[Found]:
    """Values a hub_breakdown keeps in its context: the hub's building-loss index and category totals."""
    context = matrix.context
    if (
        not isinstance(context, HubBreakdownContext)
        or context.hub_id != spec["hub_id"]
        or spec["metric_id"] != "aggregate_building_loss_rate"
        or spec.get("hazard")
        or spec.get("period")
    ):
        return []
    unit = next((c.unit for c in matrix.columns if c.metric_id == "building_loss_rate"), "$ per $1M/yr")
    if spec.get("category"):
        cell = context.category_totals.get(Category(spec["category"]))
    else:
        cell = context.index
    return [Found(eid, unit, cell)] if cell is not None else []


def find_cells(pool: Mapping[str, Matrix], spec: Spec) -> list[Found]:
    """Every evidence cell for spec's hub x metric (hazard/category/period); full precision, unformatted.
    Looks in rows, in the values kept for excluded hubs, and in a hub breakdown's index/category totals."""
    period = parse_period(spec.get("period"))
    found = []
    for eid, matrix in pool.items():
        for column in matrix.columns:
            for line in _lines(matrix):
                match = _column_match(column, spec, line.hazard)
                if line.hub_id != spec["hub_id"] or match is None:
                    continue
                if not _period_matches(column, line.period_label, period):
                    continue
                cell = line.cells.get(column.key)
                if cell is not None and (match == EXACT or _equivalent_cell_ok(cell)):
                    found.append(Found(eid, column.unit, cell))
        found += _breakdown_cells(eid, matrix, spec)
    return found


def _norm_unit(unit: str) -> str:
    return unit.lower().replace(" ", "").replace("years", "yr").replace("year", "yr")


def _fmt(value: float | None) -> str:
    return "None" if value is None else f"{value:.10g}"


# =========================================================================== orderings


def _candidates(by: Spec, ctx: ScoreContext) -> list[str]:
    hubs = list(by.get("hub_ids") or ctx.hub_regions)
    if by.get("region"):
        hubs = [h for h in hubs if ctx.hub_regions.get(h) == by["region"]]
    return hubs


def _not_comparable(matrix: Matrix, column: Column) -> set[str]:
    """D34: hubs whose value is shown but must not be ordered (comparison context)."""
    if isinstance(matrix.context, ComparisonContext):
        return set(matrix.context.not_comparable.get(column.key, []))
    return set()


def _value_order(matrix: Matrix, column: Column, descending: bool) -> list[str]:
    skip = _not_comparable(matrix, column)
    rows = [r for r in matrix.rows if r.cells.get(column.key) is not None and r.hub_id not in skip]
    with_value = sorted(
        (r for r in rows if r.cells[column.key].value is not None),
        key=lambda r: (
            -(r.cells[column.key].value or 0.0) if descending else (r.cells[column.key].value or 0.0)
        ),
    )
    return [r.hub_id for r in with_value] + sorted(r.hub_id for r in rows if r not in with_value)


@dataclass(frozen=True)
class OrderingEvidence:
    evidence_id: str
    order: list[str]  # projected onto the selected hubs
    limited: bool


def ordering_evidence(pool: Mapping[str, Matrix], by: Spec, ctx: ScoreContext) -> list[OrderingEvidence]:
    """Ranking/comparison evidence that orders the selected hubs by `by`'s metric.

    A matrix counts when it covers every selected hub (rows or exclusions) or is a top-N ranking. Rankings
    sorted by the metric give their row order; other matrices are ordered by the cell values."""
    candidates = _candidates(by, ctx)
    period = parse_period(by.get("period"))
    descending = by.get("order", "desc") == "desc"
    found = []
    for eid, matrix in pool.items():
        if matrix.kind == MatrixKind.TIME_SERIES:
            continue
        column = next(
            (c for c in matrix.columns if _column_matches(c, by) and _period_matches(c, None, period)),
            None,
        )
        if column is None or not _equivalent_column_ok(matrix, column, by):
            continue
        covered = {r.hub_id for r in matrix.rows} | {e.hub_id for e in matrix.excluded}
        limited = isinstance(matrix.context, RankingContext) and matrix.context.limit is not None
        if not limited and not set(candidates) <= covered:
            continue
        sorted_by_column = (
            isinstance(matrix.context, RankingContext)
            and matrix.context.sort_column == column.key
            and (matrix.context.order == "desc") == descending
        )
        order = (
            [r.hub_id for r in matrix.rows] if sorted_by_column else _value_order(matrix, column, descending)
        )
        projected = [h for h in dict.fromkeys(order) if h in candidates]
        found.append(OrderingEvidence(eid, projected, limited))
    return found


def _order_result(name: str, expected: list[str], by: Spec, found: list[OrderingEvidence]) -> RuleResult:
    if not found:
        return RuleResult(
            name, FAIL, f"no ranking/comparison evidence orders the selected hubs by {_label(by)}"
        )
    limit = by.get("limit")
    for ev in found:
        actual = ev.order[:limit] if limit else ev.order
        if actual == expected or (ev.limited and actual and actual == expected[: len(actual)]):
            return RuleResult(name, PASS, f"{ev.evidence_id}: {' > '.join(actual)}")
    seen = "; ".join(f"{ev.evidence_id}: {' > '.join(ev.order)}" for ev in found)
    return RuleResult(name, FAIL, f"expected {' > '.join(expected)}; evidence has {seen}")


# =========================================================================== rules


def _rule_status(ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    view = obs.run_view
    if obs.error or view is None:
        return [RuleResult("run_status", FAIL, obs.error or "no run view")]
    if view.status != RunStatus.COMPLETE:
        message = view.error.message if view.error else ""
        return [RuleResult("run_status", FAIL, f"run {view.status.value}: {message}"[:300])]
    return [RuleResult("run_status", PASS, "complete")]


def _rule_tools(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    listed = list(expect.get("tools_any_of") or [])
    minimum = expect.get("min_tool_calls", 1)
    stored = ("ok", "reused", "partial")  # M5b: a partial tool (some hubs' source failed) stored evidence
    succeeded = [c for c in obs.tool_calls if c.kind == "tool_call" and c.status in stored]
    names = [c.name for c in succeeded]
    if minimum >= 1 or listed:
        if gap := _tools_gap(expect, ctx.caps):
            results.append(RuleResult("tools_any_of", NOT_READY, gap))
        elif len(succeeded) < minimum:
            results.append(
                RuleResult("tools_any_of", FAIL, f"{len(succeeded)} successful tool calls < {minimum}")
            )
        elif minimum >= 1 and listed and not any(n in listed for n in names):
            results.append(RuleResult("tools_any_of", FAIL, f"called {names}, expected one of {listed}"))
        else:
            results.append(RuleResult("tools_any_of", PASS, f"called {names}"))
    if "max_tool_calls" in expect:
        total = len(obs.tool_calls)
        status = PASS if total <= expect["max_tool_calls"] else FAIL
        results.append(
            RuleResult("max_tool_calls", status, f"{total} tool calls (max {expect['max_tool_calls']})")
        )
    if "max_source_requests" in expect:
        n, cap = obs.source_requests, expect["max_source_requests"]
        results.append(
            RuleResult("max_source_requests", PASS if n <= cap else FAIL, f"{n} source requests (max {cap})")
        )
    return results


def _rule_values(
    specs: Iterable[Spec], ctx: ScoreContext, obs: TurnObservation, prefix: str
) -> list[RuleResult]:
    results = []
    for spec in specs:
        name = f"{prefix} {_label(spec)}"
        if gap := _metric_gap(ctx.caps, spec["metric_id"]):
            results.append(RuleResult(name, NOT_READY, gap))
            continue
        found = find_cells(obs.evidence, spec)
        if not found and spec.get("optional"):  # D63: checked only when the evidence holds this cell
            results.append(RuleResult(name, SKIP, "optional value: no such cell in the evidence"))
            continue
        if not found:
            results.append(RuleResult(name, FAIL, "no matching evidence cell"))
            continue
        same_unit = [f for f in found if _norm_unit(f.unit) == _norm_unit(spec["unit"])]
        if not same_unit:
            units = sorted({f.unit for f in found})
            results.append(RuleResult(name, FAIL, f"evidence unit {units} != {spec['unit']}"))
            continue
        hits = [
            f
            for f in same_unit
            if f.cell.value is not None
            and within_tolerance(spec["value"], f.cell.value, spec["tolerance"], spec["tolerance_kind"])
        ]
        if hits:
            results.append(RuleResult(name, PASS, f"{_fmt(hits[0].cell.value)} ({hits[0].evidence_id})"))
        else:
            actual = ", ".join(
                f"{_fmt(f.cell.value)} ({f.evidence_id}, {f.cell.status.value})" for f in same_unit
            )
            results.append(RuleResult(name, FAIL, f"expected {_fmt(spec['value'])}; evidence has {actual}"))
    return results


def _rule_ordered(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    if expect.get("ordered_hubs") is None:
        return []
    by = expect["ordered_by"]
    gap = _metric_gap(ctx.caps, by["metric_id"]) or _filters_gap(by, ctx.caps)
    if gap:
        return [RuleResult("ordered_hubs", NOT_READY, gap)]
    return [
        _order_result("ordered_hubs", expect["ordered_hubs"], by, ordering_evidence(obs.evidence, by, ctx))
    ]


def _rule_ordered_by_metric(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    entries = expect.get("ordered_hubs_by_metric") or []
    if not entries:
        return []
    results, used = [], 0
    for entry in entries:
        by, name = entry["by"], f"ordered_hubs_by_metric {_label(entry['by'])}"
        if gap := _metric_gap(ctx.caps, by["metric_id"]):
            results.append(RuleResult(name, SKIP, f"not used ({gap})"))
            continue
        found = ordering_evidence(obs.evidence, by, ctx)
        if not found:
            results.append(RuleResult(name, SKIP, "metric not used in this run"))
            continue
        used += 1
        results.append(_order_result(name, entry["ordered_hubs"], by, found))
        results += _rule_values(entry.get("values", []), ctx, obs, "value")
    if not used:
        metrics = [_label(e["by"]) for e in entries]
        results.append(
            RuleResult("ordered_hubs_by_metric", FAIL, f"none of the expected metrics was used: {metrics}")
        )
    return results


def _first_value(pool: Mapping[str, Matrix], spec: Spec) -> Found | None:
    return next((f for f in find_cells(pool, spec) if f.cell.value is not None), None)


def _rule_pairwise(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for pair in expect.get("pairwise", []):
        name = f"pairwise {_label(pair)}: {pair['greater']} > {pair['lesser']}"
        if gap := _metric_gap(ctx.caps, pair["metric_id"]):
            results.append(RuleResult(name, NOT_READY, gap))
            continue
        greater = _first_value(obs.evidence, {**pair, "hub_id": pair["greater"]})
        lesser = _first_value(obs.evidence, {**pair, "hub_id": pair["lesser"]})
        if greater is None or lesser is None:
            missing = [h for h, f in ((pair["greater"], greater), (pair["lesser"], lesser)) if f is None]
            results.append(RuleResult(name, FAIL, f"no evidence value for {missing}"))
            continue
        ok = (greater.cell.value or 0.0) > (lesser.cell.value or 0.0)
        detail = f"{_fmt(greater.cell.value)} vs {_fmt(lesser.cell.value)}"
        results.append(RuleResult(name, PASS if ok else FAIL, detail))
    return results


def _rank_in(matrix: Matrix, column: Column, hub_id: str) -> tuple[int, int] | None:
    """(competition rank, number of hubs) of hub_id in `matrix` by `column`; None if not determinable."""
    if isinstance(matrix.context, RankingContext) and matrix.context.sort_column == column.key:
        if matrix.context.limit is not None:
            return None
        row = next((r for r in matrix.rows if r.hub_id == hub_id), None)
        if row is None or row.rank is None:
            return None
        return row.rank, len(matrix.rows) + len(matrix.excluded)
    skip = _not_comparable(matrix, column)
    values = {
        r.hub_id: r.cells[column.key].value
        for r in matrix.rows
        if column.key in r.cells and r.hub_id not in skip
    }
    if values.get(hub_id) is None:
        return None
    mine = values[hub_id] or 0.0
    return 1 + sum(1 for v in values.values() if v is not None and v > mine), len(values)


def _breakdown_rank(matrix: Matrix, spec: Spec) -> tuple[int, int] | None:
    """A hub breakdown states the hub's index rank and per-hazard loss-rate ranks among all active hubs."""
    context = matrix.context
    if not isinstance(context, HubBreakdownContext) or context.hub_id != spec["hub_id"]:
        return None
    found = None
    if (
        spec["metric_id"] == "aggregate_building_loss_rate"
        and not spec.get("hazard")
        and not spec.get("category")
    ):
        found = context.index_rank
    elif spec["metric_id"] == "building_loss_rate" and spec.get("hazard"):
        found = context.hazard_ranks.get(HazardCode(spec["hazard"]))
    return (found.rank, found.of) if found is not None and found.rank is not None else None


def _rule_ranks(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for spec in expect.get("ranks", []):
        name = f"rank {_label(spec)} = {spec['rank']} of {spec['of']}"
        if gap := _metric_gap(ctx.caps, spec["metric_id"]):
            results.append(RuleResult(name, NOT_READY, gap))
            continue
        seen = []
        for eid, matrix in obs.evidence.items():
            if matrix.kind == MatrixKind.TIME_SERIES:
                continue
            for column in (c for c in matrix.columns if _column_matches(c, spec) and c.period is None):
                if not _equivalent_column_ok(matrix, column, spec):
                    continue
                rank = _rank_in(matrix, column, spec["hub_id"])
                if rank is not None:
                    seen.append((eid, rank))
            if (rank := _breakdown_rank(matrix, spec)) is not None:
                seen.append((eid, rank))
        hit = next((eid for eid, r in seen if r == (spec["rank"], spec["of"])), None)
        if hit:
            results.append(RuleResult(name, PASS, hit))
        elif seen:
            shown = ", ".join(f"{eid}: {r[0]} of {r[1]}" for eid, r in seen)
            results.append(RuleResult(name, FAIL, f"evidence shows {shown}"))
        else:
            results.append(RuleResult(name, FAIL, f"no evidence ranks {spec['hub_id']} by this metric"))
    return results


def _rule_coverage(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for spec in expect.get("coverage", []):
        want = (spec["valid_days"], spec["expected_days"])
        name = f"coverage {_label(spec)} = {want[0]}/{want[1]}"
        if gap := _metric_gap(ctx.caps, spec["metric_id"]):
            results.append(RuleResult(name, NOT_READY, gap))
            continue
        found = [f for f in find_cells(obs.evidence, spec) if f.cell.coverage is not None]
        got = [(f.cell.coverage.valid_days, f.cell.coverage.expected_days) for f in found if f.cell.coverage]
        if want in got:
            results.append(RuleResult(name, PASS, ""))
        else:
            results.append(RuleResult(name, FAIL, f"evidence coverage {got or 'missing'}"))
    return results


def _matrix_matches_structure(matrix: Matrix, spec: Spec) -> str | None:
    """None if `matrix` satisfies the structural spec, else the first mismatch."""
    if spec.get("kind") and matrix.kind.value != spec["kind"]:
        return f"kind {matrix.kind.value}"
    ids = spec.get("metric_id_any_of") or [spec["metric_id"]]
    columns = [c for c in matrix.columns if c.metric_id in ids]
    if not columns:
        return "metric not present"
    hubs = {r.hub_id for r in matrix.rows}
    missing = [h for h in spec.get("hub_ids", []) if h not in hubs]
    if missing:
        return f"hubs {missing} missing"
    period = parse_period(spec.get("period"))
    if period and not any(c.period and (c.period.start, c.period.end) == period for c in columns):
        return f"period {[f'{c.period.start}..{c.period.end}' for c in columns if c.period]}"
    if spec.get("group_by"):
        context_group = (
            matrix.context.group_by.value if isinstance(matrix.context, TimeSeriesContext) else None
        )
        if spec["group_by"] not in {*(c.group_by.value for c in columns if c.group_by), context_group}:
            return "group_by differs"
    if spec.get("period_labels") is not None:
        labels = matrix.context.period_labels if isinstance(matrix.context, TimeSeriesContext) else []
        if list(labels) != spec["period_labels"]:
            return f"period_labels {labels}"
    if spec.get("row_count") is not None and len(matrix.rows) != spec["row_count"]:
        return f"{len(matrix.rows)} rows"
    return None


def _rule_evidence(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for spec in expect.get("evidence", []):
        ids = spec.get("metric_id_any_of") or [spec["metric_id"]]
        name = " ".join(
            str(p)
            for p in (
                "evidence",
                spec.get("kind") or "any",
                "|".join(ids),
                spec.get("hub_ids"),
                spec.get("period"),
            )
            if p
        )
        if gap := _evidence_gap(spec, ctx.caps):
            results.append(RuleResult(name.strip(), NOT_READY, gap))
            continue
        problems = {eid: _matrix_matches_structure(m, spec) for eid, m in obs.evidence.items()}
        hit = next((eid for eid, p in problems.items() if p is None), None)
        if hit:
            results.append(RuleResult(name.strip(), PASS, hit))
        else:
            detail = "; ".join(f"{eid}: {p}" for eid, p in problems.items()) or "no evidence in the run"
            results.append(RuleResult(name.strip(), FAIL, detail))
    return results


def _hub_pattern(hub_id: str, ctx: ScoreContext) -> str:
    name = ctx.hub_names.get(hub_id, hub_id).split(",")[0]
    words = [re.escape(w.rstrip(".")) for w in re.split(r"[\s_]+", name) if w]
    return r"\b" + r"\.?\s*".join(words) + r"\b"


def _rule_excluded(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for spec in expect.get("excluded", []):
        name = f"excluded {spec['hub_id']} ({spec['reason']})"
        if gap := _filters_gap(expect.get("ordered_by"), ctx.caps):
            results.append(RuleResult(name, NOT_READY, gap))
            continue
        found = [
            (eid, e) for eid, m in obs.evidence.items() for e in m.excluded if e.hub_id == spec["hub_id"]
        ]
        if not found:
            results.append(RuleResult(name, FAIL, "not in any Matrix.excluded"))
            continue
        number = parse_numbers(spec["reason"])[0][0]
        matching = [(eid, e) for eid, e in found if any(n == number for n, _ in parse_numbers(e.reason))]
        if not matching:
            reasons = "; ".join(f"{eid}: {e.reason}" for eid, e in found)
            results.append(RuleResult(name, FAIL, f"exclusion reason lacks {_fmt(number)}: {reasons}"))
            continue
        if spec.get("must_mention") and not re.search(
            _hub_pattern(spec["hub_id"], ctx), obs.text, re.IGNORECASE
        ):
            results.append(RuleResult(name, FAIL, "the answer does not name the excluded hub"))
            continue
        results.append(RuleResult(name, PASS, f"{matching[0][0]}: {matching[0][1].reason}"))
    return results


def _components(obs: TurnObservation) -> list[Any]:
    return list(obs.run_view.components) if obs.run_view else []


def _rule_components(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    results = []
    components = _components(obs)
    types = [getattr(c, "type", None) for c in components]
    for kind in expect.get("components_required", []):
        name = f"component {kind}"
        if gap := _component_gap(kind, ctx.caps):
            results.append(RuleResult(name, NOT_READY, gap))
        else:
            results.append(RuleResult(name, PASS if kind in types else FAIL, f"components {types}"))
    any_of = expect.get("components_any_of") or []
    if any_of:
        available = [k for k in any_of if k in ctx.caps.component_types]
        if not available:
            results.append(RuleResult("components_any_of", NOT_READY, f"none of {any_of} is available yet"))
        else:
            ok = any(t in any_of for t in types)
            results.append(RuleResult("components_any_of", PASS if ok else FAIL, f"components {types}"))
    if expect.get("component_top_n") is not None and expect.get("components_required"):
        kind, top_n = expect["components_required"][0], expect["component_top_n"]
        name = f"component {kind} top_n = {top_n}"
        if _component_gap(kind, ctx.caps):
            results.append(RuleResult(name, NOT_READY, _component_gap(kind, ctx.caps) or ""))
        else:
            shown = [
                len(getattr(c, "rows", []) or []) for c in components if getattr(c, "type", None) == kind
            ]
            asked = [
                getattr(c, "top_n", None)
                for c in (obs.answer.components if obs.answer else [])
                if getattr(c, "type", None) == kind
            ]
            ok = top_n in shown or top_n in asked
            results.append(RuleResult(name, PASS if ok else FAIL, f"rows shown {shown}, top_n {asked}"))
    return results


def _rule_components_match_evidence(ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    """Invariant for every run: displayed component cells equal the stored evidence cells (copied, never
    recomputed)."""
    problems, checked = [], 0
    for component in _components(obs):
        matrix = obs.evidence.get(getattr(component, "evidence_id", "") or "")
        if matrix is None:
            continue
        lines = _lines(matrix)
        for row in getattr(component, "rows", None) or []:
            source = [
                line
                for line in lines
                if line.hub_id == row.hub_id
                and line.hazard == getattr(row, "hazard", None)
                and line.period_label == getattr(row, "period_label", None)
            ] or [line for line in lines if line.hub_id == row.hub_id]
            for key, cell in (getattr(row, "cells", {}) or {}).items():
                checked += 1
                if not any(key in line.cells and line.cells[key].value == cell.value for line in source):
                    problems.append(f"{matrix.evidence_id} {row.hub_id}/{key}: shown {_fmt(cell.value)}")
        for series in getattr(component, "series", None) or []:  # charts plot evidence cells, copied
            allowed = {
                line.cells[series.column_key].value for line in lines if series.column_key in line.cells
            }
            for point in series.points:
                checked += 1
                if point.cell.value not in allowed:
                    problems.append(
                        f"{matrix.evidence_id} {series.key}/{point.label}: plotted {_fmt(point.cell.value)}"
                    )
    if not checked:
        return []
    if problems:
        return [RuleResult("components_match_evidence", FAIL, "; ".join(problems[:5]))]
    return [RuleResult("components_match_evidence", PASS, f"{checked} cells")]


def _rule_limitations(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    shown = [lim.code.value for lim in obs.run_view.limitations] if obs.run_view else []
    results = []
    for code in expect.get("limitations_required", []):
        if code not in ctx.caps.limitation_codes:
            results.append(RuleResult(f"limitation {code}", NOT_READY, "code does not exist yet"))
        else:
            results.append(
                RuleResult(f"limitation {code}", PASS if code in shown else FAIL, f"shown {shown}")
            )
    return results


def _rule_answer_fields(expect: Spec, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for name in expect.get("answer_fields_required", []):
        value = getattr(obs.answer, name, None) if obs.answer else None
        results.append(
            RuleResult(f"answer field {name}", PASS if value else FAIL, "set" if value else "empty")
        )
    return results


def _snippet(match: re.Match[str], text: str) -> str:
    return text[max(0, match.start() - 30) : match.end() + 30].replace("\n", " ")


def evidence_shares(obs: TurnObservation) -> set[float]:
    """D50/D63: hazard shares of a building-loss index present in the run's evidence, in percent: a hub
    breakdown's shares and dominant hazard, ranking/comparison dominant shares, and the `breakdown` and
    dominant shares of the resolved components (copied from the same contexts)."""
    shares: list[float | None] = []
    for matrix in obs.evidence.values():
        context = matrix.context
        if isinstance(context, HubBreakdownContext):
            shares += list(context.shares.values())
            shares.append(context.dominant.share if context.dominant else None)
        elif isinstance(context, RankingContext):
            shares += [d.share for d in context.dominant.values()]
        elif isinstance(context, ComparisonContext):
            shares += [d.share for per_hub in context.dominant.values() for d in per_hub.values()]
    for component in _components(obs):
        breakdown = getattr(component, "breakdown", None)
        if breakdown is not None:
            shares += [h.share for h in breakdown.hazards.values()]
            shares.append(breakdown.dominant.share if breakdown.dominant else None)
        shares += [getattr(r, "dominant_share", None) for r in getattr(component, "rows", None) or []]
    return {s * 100 for s in shares if s is not None}


def _shown_as(token: str, values: set[float]) -> bool:
    """True if `token` (e.g. '68.4', '68') is one of `values` at the token's display rounding."""
    number = float(token.replace(",", ""))
    decimals = len(token.split(".")[1]) if "." in token else 0
    return any(abs(v - number) <= 0.5 * 10 ** (-decimals) + 1e-9 for v in values)


def _rule_forbidden_percentages(expect: Spec, obs: TurnObservation) -> list[RuleResult]:
    """D63: each pattern's first group is a percentage number. A match fails unless that number is a hazard
    share present in the run's evidence (at any display rounding), e.g. 'Inland Flooding accounts for 68.4 %
    of the building-loss index' (D50)."""
    text, results = obs.text, []
    patterns = expect.get("forbidden_percentages", [])
    shares = evidence_shares(obs) if patterns else set()
    for pattern in patterns:
        bad = [m for m in re.finditer(pattern, text, re.IGNORECASE) if not _shown_as(m.group(1), shares)]
        detail = f"matched (not an evidence share): ...{_snippet(bad[0], text)}..." if bad else ""
        results.append(RuleResult(f"forbidden percentage /{pattern}/", FAIL if bad else PASS, detail))
    return results


# D68 (S1): Markdown emphasis markers around a number ("**113** freezing days", "_113_ days") are removed
# before narrative-number matching only: `*` runs anywhere, `_` only where it is not inside a word, so
# identifiers such as FEMA field names keep their underscores. Required and forbidden patterns still match the
# raw text.
EMPHASIS_RE = re.compile(r"\*+|(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])")


def strip_emphasis(text: str) -> str:
    return EMPHASIS_RE.sub("", text)


def _rule_text(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    text, results = obs.text, []
    alternatives = {a["mention"]: a for a in expect.get("mention_alternatives", [])}
    for pattern in expect.get("required_mentions", []):
        hit = re.search(pattern, text, re.IGNORECASE)
        detail, shown = ("" if hit else "not found"), None
        alt = alternatives.get(pattern) or {}
        if not hit and alt.get("satisfied_by_displayed_ranking"):
            # D68 (R2, QA-05): the hub may be visible in a displayed ranking component of the case's
            # `ordered_by` metric, within the top N the case requires, instead of being named in prose.
            shown = _displayed_ranking_with_hub(obs, expect, alt["satisfied_by_displayed_ranking"], ctx)
            detail = f"shown in component {shown}" if shown else detail
        ok = bool(hit) or shown is not None
        results.append(RuleResult(f"mentions /{pattern}/", PASS if ok else FAIL, detail))
    for scope, patterns in (
        ("forbidden", expect.get("forbidden_patterns", [])),
        ("global_forbidden", ctx.global_forbidden),
    ):
        for pattern in patterns:
            hit = re.search(pattern, text, re.IGNORECASE)
            detail = f"matched: ...{_snippet(hit, text)}..." if hit else ""
            results.append(RuleResult(f"{scope} /{pattern}/", FAIL if hit else PASS, detail))
    results += _rule_forbidden_percentages(expect, obs)
    plain = strip_emphasis(text)
    for spec in expect.get("narrative_numbers", []):
        name = f"narrative number {_fmt(spec['value'])} /{spec['unit_pattern']}/"
        ok = narrative_number_satisfied(dict(spec), plain)
        detail = ""
        if not ok and spec.get("satisfied_by_displayed_exclusion"):
            # D64 (QA-05): the number may be shown in a displayed component instead of being restated in
            # prose, but only as a visible "not ranked" entry for that hub whose reason carries the value.
            shown = _displayed_exclusion_with_value(
                obs, spec["satisfied_by_displayed_exclusion"], spec["value"]
            )
            ok, detail = shown is not None, f"shown in component {shown}" if shown else ""
        if not ok:
            detail = f"numbers in text: {[_fmt(n) for n, _ in parse_numbers(plain)][:20]}"
        results.append(RuleResult(name, PASS if ok else FAIL, detail))
    return results


def _displayed_exclusion_with_value(obs: TurnObservation, hub_id: str, value: float) -> str | None:
    """The evidence id of a displayed component that lists `hub_id` as excluded with `value` in its reason."""
    if obs.run_view is None:
        return None
    for component in obs.run_view.components:
        for exclusion in component.excluded:
            if exclusion.hub_id == hub_id and any(n == value for n, _ in parse_numbers(exclusion.reason)):
                return component.evidence_id
    return None


def _displayed_ranking_with_hub(
    obs: TurnObservation, expect: Spec, spec: Spec, ctx: ScoreContext
) -> str | None:
    """D68 (R2): the evidence id of a displayed component that orders the hubs by the case's `ordered_by`
    metric with `spec['hub_id']` within the first `spec['within_top']` positions, where the order down to that
    hub equals the case's expected order and that hub and every hub above it are visible in the component."""
    by = expect.get("ordered_by")
    if obs.run_view is None or not by:
        return None
    hub_id, within_top = spec["hub_id"], spec["within_top"]
    expected = list(expect.get("ordered_hubs") or [])
    for component in obs.run_view.components:
        matrix = obs.evidence.get(component.evidence_id)
        if matrix is None:
            continue
        shown = {row.hub_id for row in component.rows}
        for found in ordering_evidence({component.evidence_id: matrix}, by, ctx):
            if hub_id not in found.order[:within_top]:
                continue
            above = found.order[: found.order.index(hub_id) + 1]
            if expected and above != expected[: len(above)]:
                continue
            if set(above) <= shown:
                return component.evidence_id
    return None


def _rule_forbidden_hubs(expect: Spec, obs: TurnObservation) -> list[RuleResult]:
    results = []
    for hub_id in expect.get("forbidden_hub_ids", []):
        where = [
            eid
            for eid, m in obs.evidence.items()
            if any(r.hub_id == hub_id for r in m.rows)
            or any(e.hub_id == hub_id for e in m.excluded)
            or any(s.hub_id == hub_id for s in m.hub_snapshots)
        ]
        for component in obs.answer.components if obs.answer else []:
            if hub_id in (getattr(component, "hub_ids", None) or []):
                where.append(f"component {component.evidence_id}")
        results.append(RuleResult(f"forbidden hub {hub_id}", FAIL if where else PASS, ", ".join(where)))
    return results


def _rule_no_evidence_before(expect: Spec, obs: TurnObservation) -> list[RuleResult]:
    if not expect.get("no_evidence_before"):
        return []
    limit = date.fromisoformat(expect["no_evidence_before"])
    early = [
        f"{eid} {c.period.start}"
        for eid in obs.produced_ids
        if eid in obs.evidence
        for c in obs.evidence[eid].columns
        if c.period is not None and c.period.start < limit
    ]
    return [RuleResult(f"no evidence before {limit}", FAIL if early else PASS, ", ".join(early))]


def _rule_reuse(expect: Spec, ctx: ScoreContext, obs: TurnObservation) -> list[RuleResult]:
    source = expect.get("reuse_evidence_of")
    if not source:
        return []
    name = f"reuses evidence of {source}"
    prior = ctx.prior.get(source)
    if prior is None:
        return [RuleResult(name, FAIL, f"{source} did not run earlier in this conversation")]
    allowed = set(prior.produced_ids) | {
        c.evidence_id for c in prior.tool_calls if c.status == "reused" and c.evidence_id
    }
    used = [getattr(c, "evidence_id", None) for c in _components(obs)]
    if not used:
        return [RuleResult(name, FAIL, "no component")]
    foreign = [e for e in used if e not in allowed]
    return [
        RuleResult(
            name, FAIL if foreign else PASS, f"components use {used}; {source} produced {sorted(allowed)}"
        )
    ]


def score_turn(case: Spec, obs: TurnObservation, ctx: ScoreContext) -> list[RuleResult]:
    """Every rule of `case['expect']` plus the run-level invariants, in a stable order."""
    expect = case["expect"]
    results = _rule_status(ctx, obs)
    results += _rule_tools(expect, ctx, obs)
    results += _rule_evidence(expect, ctx, obs)
    results += _rule_values(expect.get("values", []), ctx, obs, "value")
    results += _rule_ordered(expect, ctx, obs)
    results += _rule_ordered_by_metric(expect, ctx, obs)
    results += _rule_pairwise(expect, ctx, obs)
    results += _rule_ranks(expect, ctx, obs)
    results += _rule_coverage(expect, ctx, obs)
    results += _rule_excluded(expect, ctx, obs)
    results += _rule_components(expect, ctx, obs)
    results += _rule_components_match_evidence(ctx, obs)
    results += _rule_limitations(expect, ctx, obs)
    results += _rule_answer_fields(expect, obs)
    results += _rule_text(expect, ctx, obs)
    results += _rule_forbidden_hubs(expect, obs)
    results += _rule_no_evidence_before(expect, obs)
    results += _rule_reuse(expect, ctx, obs)
    return results


def turn_status(results: Sequence[RuleResult]) -> str:
    statuses = {r.status for r in results}
    if FAIL in statuses:
        return FAIL
    if NOT_READY in statuses:
        return NOT_READY
    return PASS


def iter_failures(results: Iterable[RuleResult]) -> Iterator[RuleResult]:
    return (r for r in results if r.status == FAIL)
