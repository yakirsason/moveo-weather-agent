"""M8 evaluation runner, offline: the deterministic scorer per rule type (pass and fail), readiness and
conversation planning, the runner end to end with a FunctionModel and recorded FEMA/Open-Meteo fixtures,
`--dry-run`, the `--max-cost` stop, report writing, and `warm-cache` with a mocked transport."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo

from app import metrics
from app.cli import _parse_years, main
from app.config import Settings
from app.contracts import (
    AgentAnswer,
    Category,
    Cell,
    CellStatus,
    Column,
    ComparisonContext,
    Coverage,
    Dimension,
    DominantHazard,
    Exclusion,
    GroupBy,
    HazardCode,
    HubBreakdownContext,
    LimitationCode,
    LimitationView,
    Matrix,
    MatrixKind,
    PeriodRange,
    RankAmongHubs,
    RankingContext,
    Row,
    RunError,
    RunStatus,
    RunView,
    TableComponent,
    TimeSeriesContext,
)
from app.hubs import load_registry
from app.presentation import resolve_component
from app.warm_cache import eval_years, format_report, warm_cache
from evals import runner
from evals.goldens import load_cases
from evals.scoring import (
    FAIL,
    NOT_READY,
    PASS,
    SKIP,
    Capabilities,
    RuleResult,
    ScoreContext,
    ToolCall,
    TurnObservation,
    evidence_shares,
    ordering_evidence,
    readiness_reasons,
    score_turn,
    turn_status,
)
from tests import test_api
from tests.fema_fixture import fema_handler
from tests.openmeteo_fixture import is_openmeteo, openmeteo_handler
from tests.test_api import call, final, model_from

DOC = load_cases()
CASES = {c["id"]: c for c in DOC["cases"]}
HUBS = load_registry().list_active()
REGIONS = {h.hub_id: h.census_region for h in HUBS}
NAMES = {h.hub_id: h.name for h in HUBS}
NOW = datetime(2026, 12, 2, tzinfo=UTC)
Y2025 = PeriodRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
ALL_TOOLS = ("get_hubs", "get_metrics", "rank_hubs", "compare_hubs", "analyze_hub")
EVERYTHING = Capabilities(
    tools={t: frozenset({"metric", "hubs", "filters", "group_by"}) for t in ALL_TOOLS},
    metrics=frozenset({*metrics.REGISTRY, "hazard_frequency", "building_expected_annual_loss"}),
    component_types=frozenset({"table", "bar_chart", "line_chart"}),
    limitation_codes=frozenset(c.value for c in LimitationCode),
)
# The application as merged before M2/M6: two tools, no filters/group_by, tables only.
M1_CAPS = Capabilities(
    tools={"get_hubs": frozenset({"region"}), "rank_hubs": frozenset({"metric", "hubs", "order", "limit"})},
    metrics=frozenset(metrics.REGISTRY),
    component_types=frozenset({"table"}),
    limitation_codes=frozenset(c.value for c in LimitationCode),
)

# Aggregate index of the hubs below the top three (E15 goldens), to complete an 8-hub E07 ranking.
REST_OF_E07 = {
    "denver": 0.1355,
    "dallas": 0.1226,
    "chicago": 0.1219,
    "minneapolis": 0.0894,
    "detroit": 0.0749,
}

# ------------------------------------------------------------------------------------------ builders


def column(
    metric_id: str = "aggregate_building_loss_rate",
    *,
    unit: str = "$ per $1M/yr",
    hazard: str | None = None,
    category: str | None = None,
    period: PeriodRange | None = None,
    group_by: GroupBy | None = None,
) -> Column:
    key = ":".join(p for p in (metric_id, hazard, category) if p)
    return Column(
        key=key,
        metric_id=metric_id,
        label=key,
        unit=unit,
        dimension=Dimension.PHYSICAL_ASSET_RISK if period is None else Dimension.DISRUPTION_EXPOSURE,
        hazard=HazardCode(hazard) if hazard else None,
        category=Category(category) if category else None,
        period=period,
        group_by=group_by,
        source="test",
    )


def cell(value: float | None, coverage: tuple[int, int] | None = None) -> Cell:
    cov = Coverage(valid_days=coverage[0], expected_days=coverage[1]) if coverage else None
    if value is None:
        return Cell(status=CellStatus.UNAVAILABLE, coverage=cov)
    return Cell(value=value, status=CellStatus.ZERO if value == 0 else CellStatus.VALUE, coverage=cov)


def ranking(
    values: Mapping[str, float],
    col: Column | None = None,
    *,
    limit: int | None = None,
    excluded: Mapping[str, str] | None = None,
    coverage: tuple[int, int] | None = None,
) -> Matrix:
    col = col or column()
    ordered = sorted(values.items(), key=lambda kv: -kv[1])
    shown = ordered[:limit] if limit else ordered
    rows = [
        Row(hub_id=h, hub_name=NAMES.get(h, h), rank=i + 1, cells={col.key: cell(v, coverage)})
        for i, (h, v) in enumerate(shown)
    ]
    return Matrix(
        kind=MatrixKind.RANKING,
        columns=[col],
        rows=rows,
        context=RankingContext(sort_column=col.key, limit=limit),
        excluded=[Exclusion(hub_id=h, reason=r) for h, r in (excluded or {}).items()],
        generated_at=NOW,
    )


def comparison(values: Mapping[str, float], col: Column) -> Matrix:
    rows = [Row(hub_id=h, hub_name=NAMES.get(h, h), cells={col.key: cell(v)}) for h, v in values.items()]
    return Matrix(
        kind=MatrixKind.COMPARISON, columns=[col], rows=rows, context={"kind": "comparison"}, generated_at=NOW
    )


def time_series(hubs: list[str], years: list[int], metric_id: str = "total_snowfall") -> Matrix:
    span = PeriodRange(start=date(years[0], 1, 1), end=date(years[-1], 12, 31))
    col = column(metric_id, unit="cm", period=span, group_by=GroupBy.YEAR)
    rows = [
        Row(hub_id=h, hub_name=NAMES[h], period_label=str(y), cells={col.key: cell(float(y - 2000))})
        for h in hubs
        for y in years
    ]
    context = TimeSeriesContext(group_by=GroupBy.YEAR, period_labels=[str(y) for y in years])
    return Matrix(kind=MatrixKind.TIME_SERIES, columns=[col], rows=rows, context=context, generated_at=NOW)


def golden_values(
    case_id: str, entry: int | None = None, metric_id: str = "aggregate_building_loss_rate"
) -> dict[str, float]:
    expect = CASES[case_id]["expect"]
    specs = expect["ordered_hubs_by_metric"][entry]["values"] if entry is not None else expect["values"]
    return {s["hub_id"]: s["value"] for s in specs if entry is not None or s["metric_id"] == metric_id}


def observe(
    evidence: Mapping[str, Matrix],
    *,
    text: str = "",
    components: list[TableComponent] | None = None,
    tool_calls: list[ToolCall] | None = None,
    produced: list[str] | None = None,
    status: RunStatus = RunStatus.COMPLETE,
    premise_check: str | None = None,
    limitations: list[LimitationCode] | None = None,
    source_requests: int = 0,
    case_id: str = "X",
) -> TurnObservation:
    stored = {eid: m.model_copy(update={"evidence_id": eid}) for eid, m in evidence.items()}
    components = components or []
    view = RunView(
        run_id="r1",
        conversation_id="c1",
        seq=1,
        user_text="q",
        status=status,
        answer_markdown=text,
        premise_check=premise_check,
        components=[resolve_component(stored[c.evidence_id], c) for c in components],
        limitations=[LimitationView(code=c, text=c.value) for c in limitations or []],
        error=None
        if status == RunStatus.COMPLETE
        else RunError(code="LIMIT", message="limit", retryable=False),
    )
    answer = AgentAnswer(
        answer=text or "-", evidence_ids=list(stored), components=components, premise_check=premise_check
    )
    calls = (
        tool_calls
        if tool_calls is not None
        else [ToolCall("tool_call", "rank_hubs", "ok", "{}", "E1", None, 5)]
    )
    return TurnObservation(
        case_id=case_id,
        run_view=view,
        answer=answer,
        tool_calls=calls,
        evidence=stored,
        origins={eid: ["produced"] for eid in stored},
        produced_ids=produced if produced is not None else list(stored),
        source_requests=source_requests,
    )


def ctx(caps: Capabilities = EVERYTHING, prior: Mapping[str, TurnObservation] | None = None) -> ScoreContext:
    return ScoreContext(caps, REGIONS, NAMES, DOC["global_forbidden_patterns"], prior or {})


def by_rule(results: list[RuleResult], prefix: str) -> list[RuleResult]:
    found = [r for r in results if r.rule.startswith(prefix)]
    assert found, f"no rule {prefix!r} in {[r.rule for r in results]}"
    return found


def statuses(results: list[RuleResult], prefix: str) -> set[str]:
    return {r.status for r in by_rule(results, prefix)}


def case(**expect: Any) -> dict:
    return {"id": "X", "prompt": "q", "expect": {"tools_any_of": ["rank_hubs"], **expect}}


# ------------------------------------------------------------------------------------------ scorer: evidence


def test_values_match_evidence_cells_numerically() -> None:
    e07 = CASES["E07"]
    good = ranking({**golden_values("E07"), "denver": 1355.0})
    assert statuses(score_turn(e07, observe({"E1": good}), ctx()), "value ") == {PASS}

    off = ranking({**golden_values("E07"), "houston": 1894.0})  # display rounding is not the golden
    failed = [r for r in by_rule(score_turn(e07, observe({"E1": off}), ctx()), "value ") if r.status == FAIL]
    assert [r.rule for r in failed] == ["value houston/aggregate_building_loss_rate"]
    assert "expected 1894.784116" in failed[0].detail

    wrong_unit = ranking(golden_values("E07"), column(unit="USD/yr"))
    assert statuses(score_turn(e07, observe({"E1": wrong_unit}), ctx()), "value ") == {FAIL}
    assert statuses(score_turn(e07, observe({}), ctx()), "value ") == {FAIL}  # no evidence at all


def test_values_need_the_same_period_and_category() -> None:
    spec = CASES["E09"]["expect"]["values"]
    winter = ranking({"detroit": spec[0]["value"]}, column(category="Winter"))
    overall = ranking({"detroit": spec[0]["value"]})  # no category: a different metric
    freezing = ranking({"detroit": 113.0}, column("freezing_days", unit="days", period=Y2025))
    freezing_2024 = ranking(
        {"detroit": 113.0},
        column(
            "freezing_days", unit="days", period=PeriodRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
        ),
    )
    e09 = CASES["E09"]
    assert statuses(score_turn(e09, observe({"E1": winter, "E2": freezing}), ctx()), "value ") == {PASS}
    results = score_turn(e09, observe({"E1": overall, "E2": freezing_2024}), ctx())
    assert statuses(results, "value ") == {FAIL}


def test_ordered_hubs_full_prefix_and_mismatch() -> None:
    e07 = CASES["E07"]
    expected = e07["expect"]["ordered_hubs"]
    values = {h: 1.0 - i / 10 for i, h in enumerate(expected)}
    assert statuses(score_turn(e07, observe({"E1": ranking(values)}), ctx()), "ordered_hubs") == {PASS}
    top3 = ranking(values, limit=3)  # a top-N ranking must equal the prefix
    assert statuses(score_turn(e07, observe({"E1": top3}), ctx()), "ordered_hubs") == {PASS}
    swapped = {**values, "houston": values["miami"], "miami": values["houston"]}
    result = by_rule(score_turn(e07, observe({"E1": ranking(swapped)}), ctx()), "ordered_hubs")[0]
    assert result.status == FAIL and "miami > houston" in result.detail
    partial = ranking(
        {"houston": 0.2, "miami": 0.1}
    )  # covers 2 of 8 hubs without a limit: not a ranking of all
    assert statuses(score_turn(e07, observe({"E1": partial}), ctx()), "ordered_hubs") == {FAIL}


def test_ordered_hubs_by_metric_checks_only_the_metrics_used() -> None:
    e01 = CASES["E01"]
    snow = ranking(golden_values("E01", 3), column("snowfall_days", unit="days", period=Y2025))
    results = score_turn(e01, observe({"E1": snow}), ctx())
    assert statuses(results, "ordered_hubs_by_metric snowfall_days") == {PASS}
    assert statuses(results, "ordered_hubs_by_metric aggregate_building_loss_rate") == {SKIP}
    assert turn_status([r for r in results if "ordered" in r.rule or r.rule.startswith("value")]) == PASS

    # An all-hub Winter ranking is projected onto the Midwest selection.
    winter_all = ranking(
        {**golden_values("E01", 0), "houston": 0.01, "miami": 0.0}, column(category="Winter")
    )
    results = score_turn(e01, observe({"E1": winter_all}), ctx())
    assert statuses(results, "ordered_hubs_by_metric aggregate_building_loss_rate") == {PASS}

    wrong = ranking(
        {**golden_values("E01", 3), "st_louis": 99.0}, column("snowfall_days", unit="days", period=Y2025)
    )
    results = score_turn(e01, observe({"E1": wrong}), ctx())
    assert FAIL in statuses(results, "ordered_hubs_by_metric snowfall_days")

    unrelated = ranking(golden_values("E07"))  # overall index: none of the E01 metrics
    results = score_turn(e01, observe({"E1": unrelated}), ctx())
    assert by_rule(results, "ordered_hubs_by_metric")[-1].status == FAIL


def test_pairwise_and_ranks() -> None:
    e05, e04 = CASES["E05"], CASES["E04"]
    agg = ranking(
        golden_values("E07")
        | {"denver": 0.1355, "dallas": 0.1226, "chicago": 0.1219, "minneapolis": 0.09, "detroit": 0.07}
    )
    hail = comparison({"denver": 0.0518, "dallas": 0.0292}, column("building_loss_rate", hazard="HAIL"))
    results = score_turn(e05, observe({"E1": agg, "E2": hail}), ctx())
    assert statuses(results, "pairwise") == {PASS}
    flipped = comparison({"denver": 0.01, "dallas": 0.0292}, column("building_loss_rate", hazard="HAIL"))
    results = score_turn(e05, observe({"E1": agg, "E2": flipped}), ctx())
    assert FAIL in statuses(results, "pairwise building_loss_rate/HAIL")

    results = score_turn(e04, observe({"E1": agg}), ctx())
    assert statuses(results, "rank dallas/aggregate_building_loss_rate") == {PASS}
    assert statuses(results, "rank dallas/building_loss_rate/TRND") == {FAIL}  # no tornado evidence
    trnd = comparison(
        {h: (0.5 if h == "dallas" else 0.1 + i / 100) for i, h in enumerate(REGIONS)},
        column("building_loss_rate", hazard="TRND"),
    )
    results = score_turn(e04, observe({"E1": agg, "E2": trnd}), ctx())
    assert statuses(results, "rank dallas/building_loss_rate/TRND") == {PASS}  # competition rank from values


def test_coverage_and_structural_evidence() -> None:
    e03, e16 = CASES["E03"], CASES["E16"]
    pct = ranking(
        {"denver": 34 / 365 * 100}, column("snowfall_percentage", unit="%", period=Y2025), coverage=(365, 365)
    )
    days = ranking({"denver": 34.0}, column("snowfall_days", unit="days", period=Y2025), coverage=(365, 365))
    results = score_turn(e03, observe({"E1": pct, "E2": days}), ctx())
    assert statuses(results, "coverage") == {PASS} and statuses(results, "evidence") == {PASS}
    short = ranking(
        {"denver": 34 / 360 * 100}, column("snowfall_percentage", unit="%", period=Y2025), coverage=(360, 365)
    )
    results = score_turn(e03, observe({"E1": short, "E2": days}), ctx())
    assert statuses(results, "coverage") == {FAIL}

    series = time_series(["houston", "miami", "st_louis"], [2021, 2022, 2023, 2024, 2025])
    results = score_turn(e16, observe({"E2": series}), ctx())
    assert statuses(results, "evidence time_series") == {PASS}
    four_years = time_series(["houston", "miami", "st_louis"], [2022, 2023, 2024, 2025])
    result = by_rule(score_turn(e16, observe({"E2": four_years}), ctx()), "evidence time_series")[0]
    assert result.status == FAIL and "period" in result.detail


def test_time_series_bucket_supplies_a_calendar_year_value() -> None:
    series = time_series(["denver"], [2024, 2025], metric_id="snowfall_days")
    spec = {"hub_id": "denver", "metric_id": "snowfall_days", "period": "2025-01-01..2025-12-31", "value": 25,
            "unit": "cm", "tolerance": 0, "tolerance_kind": "absolute"}  # fmt: skip
    results = score_turn(case(values=[spec]), observe({"E1": series}), ctx())
    assert statuses(results, "value ") == {PASS}


def test_excluded_hubs_need_reason_and_mention() -> None:
    e15 = CASES["E15"]
    survivors = {h: v for h, v in golden_values("E15").items() if h in e15["expect"]["ordered_hubs"]}
    reasons = {
        "dallas": "29 freezing days in 2025, not > 30",
        "houston": "13 freezing days, not > 30",
        "miami": "0 freezing days, not > 30",
    }
    filtered = ranking(survivors, excluded=reasons)
    text = "Dallas is excluded: it had 29 freezing days, just under the threshold."
    results = score_turn(e15, observe({"E1": filtered}, text=text), ctx())
    assert statuses(results, "excluded") == {PASS}
    assert statuses(results, "ordered_hubs") == {PASS}
    silent = score_turn(e15, observe({"E1": filtered}, text="Five hubs qualify."), ctx())
    assert statuses(silent, "excluded dallas") == {FAIL}
    bad_reason = ranking(survivors, excluded={**reasons, "dallas": "coverage incomplete"})
    assert statuses(score_turn(e15, observe({"E1": bad_reason}, text=text), ctx()), "excluded dallas") == {
        FAIL
    }
    assert statuses(score_turn(e15, observe({"E1": filtered}, text=text), ctx(M1_CAPS)), "excluded") == {
        NOT_READY
    }


# ------------------------------------------------------------------------------------------ scorer: answer


def test_components_top_n_and_rendered_values_equal_evidence() -> None:
    e07 = ranking(golden_values("E07") | {"denver": 0.13})
    table = TableComponent(evidence_id="E1", top_n=3)
    spec = case(components_required=["table"], component_top_n=3)
    results = score_turn(spec, observe({"E1": e07}, components=[table]), ctx())
    assert statuses(results, "component table") == {PASS}
    assert statuses(results, "components_match_evidence") == {PASS}

    obs = observe({"E1": e07}, components=[table])
    shown = obs.run_view.components[0]
    shown.rows[0].cells["aggregate_building_loss_rate"] = cell(0.19)  # a recomputed/rounded display value
    assert statuses(score_turn(spec, obs, ctx()), "components_match_evidence") == {FAIL}

    chart = case(components_required=["bar_chart"])
    assert statuses(
        score_turn(chart, observe({"E1": e07}, components=[table]), ctx()), "component bar_chart"
    ) == {FAIL}
    assert statuses(score_turn(chart, observe({"E1": e07}), ctx(M1_CAPS)), "component bar_chart") == {
        NOT_READY
    }


def test_limitations_and_answer_fields() -> None:
    spec = case(limitations_required=["DESCRIPTIVE_NOT_TREND"], answer_fields_required=["premise_check"])
    results = score_turn(
        spec,
        observe({}, limitations=[LimitationCode.DESCRIPTIVE_NOT_TREND], premise_check="Not high."),
        ctx(),
    )
    assert statuses(results, "limitation") == {PASS} and statuses(results, "answer field") == {PASS}
    results = score_turn(spec, observe({}, limitations=[LimitationCode.MODELLED_WEATHER]), ctx())
    assert statuses(results, "limitation") == {FAIL} and statuses(results, "answer field") == {FAIL}


def test_text_rules_use_exact_number_matching() -> None:
    e03 = CASES["E03"]
    good = "In 2025, 9.32% of days in Denver had snowfall (modelled ERA5 reanalysis)."
    results = score_turn(e03, observe({}, text=good), ctx())
    assert statuses(results, "narrative number") == {PASS} and statuses(results, "mentions") == {PASS}
    rounded_wrong = "In 2025, 9.4% of days had snowfall (modelled ERA5)."
    assert FAIL in statuses(score_turn(e03, observe({}, text=rounded_wrong), ctx()), "narrative number")
    station = "In 2025, 19.32% of days had snowfall (modelled ERA5)."  # 9.32 must not match inside 19.32
    assert FAIL in statuses(score_turn(e03, observe({}, text=station), ctx()), "narrative number")

    e04 = CASES["E04"]
    for text, ok in (
        ("Dallas ranks 5th of 8 hubs.", PASS),
        ("Dallas is fifth.", PASS),
        ("Dallas ranks 15 of 8.", FAIL),
    ):
        assert statuses(score_turn(e04, observe({}, text=text), ctx()), "narrative number") == {ok}


def test_forbidden_patterns_and_global_fields() -> None:
    e07 = CASES["E07"]
    clean = "Houston first; inland flooding dominates. Facility elevation data is needed."
    assert statuses(score_turn(e07, observe({}, text=clean), ctx()), "forbidden") == {PASS}
    costly = clean + " Budget $2 million for flood barriers."
    assert FAIL in statuses(score_turn(e07, observe({}, text=costly), ctx()), "forbidden")
    leaked = clean + " The HRCN_RISKS score is high; see _ALR_NPCTL."
    results = score_turn(e07, observe({}, text=leaked), ctx())
    assert [r.rule for r in results if r.status == FAIL and r.rule.startswith("global_forbidden")] == [
        "global_forbidden /_ALR_NPCTL/",
        "global_forbidden /\\b[A-Z]{4}_(?:RISKS|RISKR|EALR)\\b/",
    ]
    e11 = CASES["E11"]
    allowed = (
        "No shutdown probability can be derived; Houston's index is 0.189 %/yr of county building value."
    )
    assert statuses(score_turn(e11, observe({}, text=allowed, tool_calls=[]), ctx()), "forbidden") == {PASS}
    assert FAIL in statuses(
        score_turn(e11, observe({}, text="There is a 5% chance.", tool_calls=[]), ctx()), "forbidden"
    )


def test_forbidden_hubs_and_no_evidence_before() -> None:
    e12 = CASES["E12"]
    text = "Seattle is not one of the registered hubs; you can add it through hub management."
    assert statuses(score_turn(e12, observe({}, text=text, tool_calls=[]), ctx()), "forbidden hub") == {PASS}
    e13 = CASES["E13"]
    early = ranking(
        {"denver": 3.0},
        column(
            "snowfall_days", unit="days", period=PeriodRange(start=date(1930, 1, 1), end=date(1930, 12, 31))
        ),
    )
    text = "The ERA5 archive starts in 1940, so 1930 is not available."
    results = score_turn(e13, observe({"E1": early}, text=text), ctx())
    assert statuses(results, "no evidence before") == {FAIL}
    results = score_turn(e13, observe({}, text=text, tool_calls=[]), ctx())
    assert statuses(results, "no evidence before") == {PASS} and statuses(results, "narrative number") == {
        PASS
    }


# ------------------------------------------------------------------------------------------ scorer: run


def test_tools_rule_counts_successful_calls_and_reports_not_ready() -> None:
    e02 = CASES["E02"]  # compare_hubs or analyze_hub
    rank_call = [ToolCall("tool_call", "rank_hubs", "ok", "{}", "E1", None, 3)]
    assert statuses(score_turn(e02, observe({}, tool_calls=rank_call), ctx(M1_CAPS)), "tools_any_of") == {
        NOT_READY
    }
    assert statuses(score_turn(e02, observe({}, tool_calls=rank_call), ctx()), "tools_any_of") == {FAIL}
    compare = [ToolCall("tool_call", "compare_hubs", "ok", "{}", "E1", None, 3)]
    assert statuses(score_turn(e02, observe({}, tool_calls=compare), ctx()), "tools_any_of") == {PASS}
    rejected = [ToolCall("tool_call", "compare_hubs", "rejected", "{}", None, "bad period", 1)]
    assert statuses(score_turn(e02, observe({}, tool_calls=rejected), ctx()), "tools_any_of") == {FAIL}

    e09 = CASES["E09"]  # min_tool_calls 2
    assert statuses(score_turn(e09, observe({}, tool_calls=rank_call), ctx()), "tools_any_of") == {FAIL}


def test_view_change_needs_no_tools_no_sources_and_reuses_evidence() -> None:
    e08 = CASES["E08"]
    e07_matrix = ranking(golden_values("E07") | REST_OF_E07)
    prior = observe({"E1": e07_matrix}, case_id="E07")
    chart = TableComponent(evidence_id="E1", top_n=3)
    obs = observe({"E1": e07_matrix}, components=[chart], tool_calls=[], produced=[], source_requests=0)
    results = score_turn(e08, obs, ctx(prior={"E07": prior}))
    assert statuses(results, "max_tool_calls") == {PASS} and statuses(results, "max_source_requests") == {
        PASS
    }
    assert statuses(results, "reuses evidence of E07") == {PASS}
    assert statuses(results, "ordered_hubs") == {PASS}
    busy = observe({"E1": e07_matrix}, components=[chart], source_requests=1)  # called a tool again
    results = score_turn(e08, busy, ctx(prior={"E07": prior}))
    assert statuses(results, "max_tool_calls") == {FAIL} and statuses(results, "max_source_requests") == {
        FAIL
    }
    assert statuses(score_turn(e08, obs, ctx()), "reuses evidence of E07") == {FAIL}  # E07 did not run first


def test_d42_rank_hubs_is_accepted_but_the_evidence_still_checks_the_intent() -> None:
    """D42: E03/E06/E14 accept rank_hubs, yet the evidence rules still require the intended metric, hub and
    period: a rank_hubs call over the wrong period or metric fails."""
    e03, e14 = CASES["E03"], CASES["E14"]
    rank_call = [ToolCall("tool_call", "rank_hubs", "ok", "{}", "E1", None, 3)]
    pct = ranking(
        {"denver": 34 / 365 * 100}, column("snowfall_percentage", unit="%", period=Y2025), coverage=(365, 365)
    )
    good = score_turn(e03, observe({"E1": pct}, tool_calls=rank_call), ctx())
    assert statuses(good, "tools_any_of") == {PASS} and statuses(good, "evidence") == {PASS}

    y2024 = PeriodRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
    wrong_period = ranking(
        {"denver": 29 / 366 * 100}, column("snowfall_percentage", unit="%", period=y2024), coverage=(366, 366)
    )
    results = score_turn(e03, observe({"E1": wrong_period}, tool_calls=rank_call), ctx())
    assert statuses(results, "tools_any_of") == {PASS} and statuses(results, "evidence") == {FAIL}
    results = score_turn(e14, observe({"E1": wrong_period}, tool_calls=rank_call), ctx())
    assert statuses(results, "tools_any_of") == {PASS} and statuses(results, "evidence") == {PASS}
    freezing = ranking({"denver": 150.0}, column("freezing_days", unit="days", period=y2024))
    results = score_turn(e14, observe({"E1": freezing}, tool_calls=rank_call), ctx())
    assert statuses(results, "evidence") == {FAIL}


def test_failed_run_fails_run_status() -> None:
    results = score_turn(case(), observe({}, status=RunStatus.PARTIAL), ctx())
    assert by_rule(results, "run_status")[0].status == FAIL
    assert turn_status(results) == FAIL


# ------------------------------------------------------------------------------- readiness and planning


def test_readiness_against_the_m1_application() -> None:
    reasons = {cid: readiness_reasons(c["expect"], M1_CAPS) for cid, c in CASES.items()}
    ready = sorted(cid for cid, r in reasons.items() if not r)
    # D42: E03/E06/E14 also accept rank_hubs, so they are ready without compare_hubs/analyze_hub.
    assert ready == ["E01", "E03", "E04", "E05", "E06", "E07", "E09", "E10", "E11", "E12", "E13", "E14"]
    assert any("compare_hubs" in r for r in reasons["E02"])
    assert any("filters" in r for r in reasons["E15"])
    assert any("bar_chart" in r for r in reasons["E08"])
    assert any("group_by" in r for r in reasons["E16"]) and any("line_chart" in r for r in reasons["E16"])
    assert all(not readiness_reasons(c["expect"], EVERYTHING) for c in CASES.values())


def test_detected_capabilities_reflect_the_current_app() -> None:
    caps = runner.detect_capabilities()
    assert {"get_hubs", "rank_hubs"} <= set(caps.tools)
    assert "metric" in caps.tools["rank_hubs"] and "period" in caps.tools["rank_hubs"]
    assert {"aggregate_building_loss_rate", "snowfall_days"} <= caps.metrics
    assert {"table", "bar_chart", "line_chart"} <= caps.component_types  # M6: `type` is an enum
    assert {"compare_hubs", "analyze_hub"} <= set(caps.tools) and caps.supports_param("filters")


def test_conversation_planning_for_follow_ups() -> None:
    chains = [[(t.case_id, t.counted) for t in ch.turns] for ch in runner.plan_chains(DOC["cases"])]
    assert [("E03", True), ("E06", True)] in chains
    assert [("E03", False), ("E14", True)] in chains  # E03 re-run as setup in a fresh conversation
    assert [("E07", True), ("E08", True)] in chains
    assert sum(1 for ch in chains for cid, counted in ch if counted) == len(CASES)
    only = runner.plan_chains(DOC["cases"], ["E06"])
    assert [(t.case_id, t.counted) for t in only[0].turns] == [("E03", False), ("E06", True)]
    with pytest.raises(ValueError, match="E99"):
        runner.plan_chains(DOC["cases"], ["E99"])


def test_ready_prefix_of_a_chain_runs() -> None:
    chain = runner.plan_chains(DOC["cases"], ["E07", "E08"])[0]
    reasons = runner.chain_readiness(chain, CASES, M1_CAPS)
    assert [t.case_id for t in runner.runnable_turns(chain, reasons, force=False)] == ["E07"]
    assert len(runner.runnable_turns(chain, reasons, force=True)) == 2


def test_dry_run_lists_conversations_and_estimates_calls() -> None:
    plan = runner.dry_run_plan(runner.EvalOptions(repeats=2), caps=M1_CAPS)
    by_first = {
        ch["turns"][0]["case_id"] + ("" if ch["turns"][0]["counted"] else "s"): ch for ch in plan["chains"]
    }
    assert by_first["E07"]["estimated_calls"] == 4  # E07 only (E08 not ready): (1 tool round + answer) x 2
    assert by_first["E15"]["estimated_calls"] == 0 and not by_first["E15"]["ready"]
    assert plan["estimated_calls"] == sum(ch["estimated_calls"] for ch in plan["chains"])
    assert plan["estimated_cost_usd"] == pytest.approx(plan["estimated_calls"] * 0.02)  # default $/call


def test_cli_dry_run_makes_no_model_call(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run-evals", "--dry-run", "--cases", "e07,E08", "--repeats", "1"]) == 0
    out = capsys.readouterr().out
    assert "E07 -> E08" in out and "No model was called" in out


# ------------------------------------------------------------------------------------------ runner end to end


def _transport(log: list[httpx.Request]) -> httpx.MockTransport:
    fema, weather = fema_handler(), openmeteo_handler()

    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request)
        return weather(request) if is_openmeteo(request) else fema(request)

    return httpx.MockTransport(handler)


LAST_YEAR = {"relative": "last_calendar_year"}


def _snow(hub: str) -> list[dict]:
    return [
        {"metric": {"metric_id": m, "period": LAST_YEAR}, "hubs": {"hub_ids": [hub]}}
        for m in ("snowfall_percentage", "snowfall_days")
    ]


def _calls(*args: dict) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart("rank_hubs", a) for a in args])


def scripted(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    """A well-behaved analyst for E07, E10, E03 and E06 (evidence ids are per conversation)."""
    if "resilience" in prompt:
        if not returned:
            return call("rank_hubs", {"metric": {"metric_id": "aggregate_building_loss_rate"}})
        text = (
            "Prioritise Houston, then Miami and St. Louis (building-loss index). Inland flooding dominates "
            "the index, so check facility elevation, floodplain position and drainage."
        )
        return final(info, text, ["E1"], [{"type": "table", "evidence_id": "E1"}])
    if "severe storms" in prompt:
        if not returned:
            return call(
                "rank_hubs",
                {"metric": {"metric_id": "aggregate_building_loss_rate", "category": "Severe Storm"}},
            )
        return final(
            info, "Denver, Dallas and Minneapolis lead.", ["E1"], [{"type": "table", "evidence_id": "E1"}]
        )
    if "Denver last year" in prompt:
        if not returned:
            return _calls(*_snow("denver"))
        return final(info, "In 2025, 9.32% of days had snowfall (modelled ERA5).", ["E1", "E2"])
    if prompt == "And Minneapolis?":
        if not returned:
            return _calls(*_snow("minneapolis"))
        return final(info, "Minneapolis: 14.25% of 2025 days (modelled ERA5).", ["E3", "E4"])
    raise AssertionError(f"unexpected prompt {prompt!r}")


def scripted_compare(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    """E03 -> E06 the way the cases expect since M2: one compare_hubs call per turn."""
    if "Denver last year" in prompt or prompt == "And Minneapolis?":
        hub, eid = ("denver", "E1") if "Denver" in prompt else ("minneapolis", "E2")
        if not returned:
            metrics_ = [
                {"metric_id": m, "period": LAST_YEAR} for m in ("snowfall_percentage", "snowfall_days")
            ]
            return call("compare_hubs", {"hubs": {"hub_ids": [hub]}, "metrics": metrics_})
        share = "9.32" if hub == "denver" else "14.25"
        text = f"{hub.title()}: {share}% of days in 2025 had snowfall (modelled ERA5)."
        return final(info, text, [eid], [{"type": "table", "evidence_id": eid}])
    return scripted(prompt, returned, info, retries)


def _run(
    tmp_path: Path,
    options: runner.EvalOptions,
    log: list[httpx.Request] | None = None,
    *,
    script: Any = scripted,
    caps: Capabilities | None = None,
    cases_doc: Mapping[str, Any] | None = None,
) -> dict:
    return runner.run_evals(
        options,
        settings=Settings(db_path=tmp_path / "app.db"),
        model=model_from(script),
        transport=_transport(log if log is not None else []),
        caps=caps,
        cases_doc=cases_doc,
        out=lambda line: None,
    )


def test_runner_end_to_end_ranking_case_passes_twice(tmp_path: Path) -> None:
    log: list[httpx.Request] = []
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E07", "E10"], repeats=2), log)
    cases = {c["id"]: c for c in report["cases"]}
    for cid in ("E07", "E10"):
        assert cases[cid]["status"] == PASS, cases[cid]["runs"][0]["failures"]
        assert (cases[cid]["runs_passed"], cases[cid]["runs_total"]) == (2, 2)
    first, second = cases["E07"]["runs"]
    assert first["source_requests"] == 1 and second["source_requests"] == 0  # FEMA once, then the cache
    assert first["tool_calls"][0]["name"] == "rank_hubs" and first["tool_calls"][0]["status"] == "ok"
    assert first["tool_calls"][0]["args"]["metric"]["metric_id"] == "aggregate_building_loss_rate"
    assert first["evidence"][0]["rows"][0]["hub_id"] == "houston"
    assert first["usage"]["requests"] == 2 and first["model_requests"] == 2
    assert report["summary"][PASS] == 2 and report["summary"]["turns_run"] == 4
    assert len(log) == 1


def test_runner_skips_not_ready_cases_without_model_calls(tmp_path: Path) -> None:
    """Synthetic cases need a tool and a component type that do not exist; the scripted model would raise
    on their prompts, so passing proves they were never sent. E07 (the ready start of X2's chain) runs."""
    missing_tool = {"id": "X1", "title": "needs a missing tool", "follows": None, "prompt": "Forecast it",
                    "expect": {"tools_any_of": ["forecast_hubs"]}}  # fmt: skip
    missing_component = {"id": "X2", "title": "needs a missing component", "follows": "E07",
                         "prompt": "As a radar chart", "expect": {"tools_any_of": [], "min_tool_calls": 0,
                         "components_required": ["radar_chart"]}}  # fmt: skip
    doc = {**DOC, "cases": [*DOC["cases"], missing_tool, missing_component]}
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E07", "X1", "X2"], repeats=1), cases_doc=doc)
    cases = {c["id"]: c for c in report["cases"]}
    assert cases["E07"]["status"] == PASS
    assert cases["X1"]["readiness"] == ["none of the tools ['forecast_hubs'] is available yet"]
    assert cases["X2"]["readiness"] == ["component type 'radar_chart' is not available yet"]
    for cid in ("X1", "X2"):
        assert cases[cid]["status"] == NOT_READY and cases[cid]["runs_total"] == 0
    assert report["summary"]["turns_run"] == 1


def test_multi_turn_weather_case_through_rank_hubs_passes(tmp_path: Path) -> None:
    """D42: Denver then Minneapolis 2025 snowfall via rank_hubs is accepted (even without compare_hubs and
    analyze_hub, M1_CAPS) and every rule is scored and passes; nothing is not_ready."""
    options = runner.EvalOptions(case_ids=["E03", "E06"], repeats=1)
    report = _run(tmp_path, options, caps=M1_CAPS)
    cases = {c["id"]: c for c in report["cases"]}
    for cid in ("E03", "E06"):
        run = cases[cid]["runs"][0]
        assert run["failures"] == [], run["failures"]
        assert cases[cid]["status"] == PASS
        assert not [r["rule"] for r in run["rules"] if r["status"] == NOT_READY]
        assert run["tool_calls"][0]["name"] == "rank_hubs"
    e03 = cases["E03"]["runs"][0]
    assert e03["conversation_id"] == cases["E06"]["runs"][0]["conversation_id"]  # one conversation
    passed = {r["rule"] for r in e03["rules"] if r["status"] == PASS}
    assert "value denver/snowfall_percentage@2025-01-01..2025-12-31" in passed
    assert "coverage denver/snowfall_percentage@2025-01-01..2025-12-31 = 365/365" in passed


def test_snowfall_follow_up_through_compare_hubs_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the merged application (compare_hubs since M2) E03 -> E06 is ready and passes every rule."""
    monkeypatch.setattr(test_api, "FUNCTION_TOOLS", {*test_api.FUNCTION_TOOLS, "compare_hubs"})  # turn parser
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E03", "E06"], repeats=1), script=scripted_compare)
    cases = {c["id"]: c for c in report["cases"]}
    for cid in ("E03", "E06"):
        assert cases[cid]["status"] == PASS, cases[cid]["runs"][0]["failures"]
        assert cases[cid]["runs"][0]["tool_calls"][0]["name"] == "compare_hubs"


def test_max_cost_stops_before_exceeding_the_budget(tmp_path: Path) -> None:
    options = runner.EvalOptions(case_ids=["E07", "E10"], repeats=1, max_cost=0.03, cost_per_call=0.01)
    report = _run(tmp_path, options)
    cases = {c["id"]: c for c in report["cases"]}
    assert cases["E07"]["status"] == PASS  # estimated 2 calls = $0.02 <= $0.03
    assert cases["E10"]["status"] == "skipped" and cases["E10"]["runs_total"] == 0  # $0.02 + $0.02 > $0.03
    assert "budget" in report["stopped"]


def test_report_files_are_written(tmp_path: Path) -> None:
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E07"], repeats=1))
    json_path, md_path = runner.write_report(report, tmp_path / "reports")
    assert json_path.name.startswith("evals-") and json_path.suffix == ".json"
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["cases"][0]["id"] == "E07" and data["cases"][0]["runs"][0]["rules"]
    md = md_path.read_text(encoding="utf-8")
    assert "| E07 Resilience investment prioritisation | pass | 1/1 |" in md


# ------------------------------------------------------------------------------------------ warm-cache


def test_warm_cache_fetches_once_then_reports_cached(tmp_path: Path) -> None:
    log: list[httpx.Request] = []
    settings = Settings(db_path=tmp_path / "app.db", today_override=date(2026, 12, 2))
    first = asyncio.run(warm_cache(settings, HUBS, [2025], transport=_transport(log)))
    assert first.count("fema", "fetched") == 8 and first.count("openmeteo", "fetched") == 8
    assert not first.failed and first.requests == 1 + 8 == len(log)
    second = asyncio.run(warm_cache(settings, HUBS, [2025], transport=_transport(log)))
    assert second.count("fema", "cached") == 8 and second.count("openmeteo", "cached") == 8
    assert second.requests == 0 and len(log) == 9
    assert "Open-Meteo year chunks: 0 fetched, 8 already cached, 0 failed" in format_report(second)


def test_warm_cache_reports_failures_per_item(tmp_path: Path) -> None:
    settings = Settings(db_path=tmp_path / "app.db", today_override=date(2026, 12, 2), source_max_retries=0)
    report = asyncio.run(warm_cache(settings, HUBS[:1], [2019], transport=_transport([])))
    assert [i.status for i in report.items if i.source == "openmeteo"] == ["failed"]  # no fixture for 2019


def test_eval_years_and_year_ranges() -> None:
    assert eval_years() == {2021, 2022, 2023, 2024, 2025}
    assert _parse_years("2015-2017") == {2015, 2016, 2017} and _parse_years("2020") == {2020}


def test_runner_starts_from_a_copy_of_the_warm_cache(tmp_path: Path) -> None:
    log: list[httpx.Request] = []
    settings = Settings(db_path=tmp_path / "app.db", today_override=date(2026, 12, 2))
    asyncio.run(warm_cache(settings, HUBS, [2025], transport=_transport(log)))
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E07"], repeats=1), log)
    assert report["source_cache_rows_copied"] == 16  # 8 FEMA counties + 8 Open-Meteo year chunks
    assert report["cases"][0]["runs"][0]["source_requests"] == 0 and len(log) == 9
    assert report["cases"][0]["status"] == PASS


# ------------------------------------------------------------------------------- M2/M6 contract adaptations


def test_hub_breakdown_context_supplies_index_value_and_ranks() -> None:
    """analyze_hub (M2) keeps the index, category totals and peer ranks in its context, not in rows."""
    rate = column("building_loss_rate")
    rows = [
        Row(hub_id="dallas", hub_name="Dallas, TX", hazard=HazardCode(h), cells={rate.key: cell(v)})
        # D79: $ per $1M
        for h, v in (("IFLD", 723.0), ("HAIL", 292.23734063254057), ("TRND", 197.00135601654347))
    ]
    breakdown = Matrix(
        kind=MatrixKind.HUB_BREAKDOWN,
        columns=[rate],
        rows=rows,
        context=HubBreakdownContext(
            hub_id="dallas",
            index=cell(1226.0306129581456),
            index_rank=RankAmongHubs(rank=5, of=8),
            hazard_ranks={
                HazardCode.TRND: RankAmongHubs(rank=1, of=8),
                HazardCode.HAIL: RankAmongHubs(rank=2, of=8),
            },
        ),
        generated_at=NOW,
    )
    text = "Dallas ranks 5th of 8; tornado and hail stand out, though inland flooding is the largest share."
    results = score_turn(
        CASES["E04"], observe({"E1": breakdown}, text=text, premise_check="Not high."), ctx()
    )
    assert statuses(results, "rank ") == {PASS}
    assert statuses(results, "value ") == {PASS}  # index from the context, hazards from the rows


def test_excluded_hub_values_and_not_comparable_hubs() -> None:
    """D34: an excluded hub keeps its values (E15: Dallas 29 freezing days); a not-comparable hub in a
    comparison is never ordered."""
    freezing = column("freezing_days", unit="days", period=Y2025)
    filtered = ranking(
        {"st_louis": 82.0}, freezing, excluded={"dallas": "29 freezing days, not > 30"}
    ).model_copy()
    filtered.excluded[0].cells[freezing.key] = cell(29.0)
    spec = {"hub_id": "dallas", "metric_id": "freezing_days", "period": "2025-01-01..2025-12-31", "value": 29,
            "unit": "days", "tolerance": 0, "tolerance_kind": "absolute"}  # fmt: skip
    assert statuses(score_turn(case(values=[spec]), observe({"E1": filtered}), ctx()), "value ") == {PASS}

    snow = column("snowfall_days", unit="days", period=Y2025)
    values = golden_values("E01", 3) | {"minneapolis": 1.0}  # Minneapolis partial: shown, not comparable
    rows = [Row(hub_id=h, hub_name=NAMES[h], cells={snow.key: cell(v)}) for h, v in values.items()]
    matrix = Matrix(
        kind=MatrixKind.COMPARISON,
        columns=[snow],
        rows=rows,
        context=ComparisonContext(not_comparable={snow.key: ["minneapolis"]}),
        generated_at=NOW,
    )
    by = {"metric_id": "snowfall_days", "period": "2025-01-01..2025-12-31", "region": "Midwest"}
    order = runner_ordering(matrix, by)
    assert order == ["detroit", "chicago", "st_louis"]


def runner_ordering(matrix: Matrix, by: dict) -> list[str]:
    found = ordering_evidence({"E1": matrix}, by, ctx())
    return found[0].order if found else []


def test_chart_points_must_equal_evidence_cells() -> None:
    e07 = ranking(golden_values("E07") | REST_OF_E07)
    chart = TableComponent(type="bar_chart", evidence_id="E1", top_n=3)
    spec = case(components_required=["bar_chart"], component_top_n=3)
    obs = observe({"E1": e07}, components=[chart])
    assert obs.run_view.components[0].series, "M6 resolves bar charts into series"
    assert statuses(score_turn(spec, obs, ctx()), "component bar_chart") == {PASS}
    assert statuses(score_turn(spec, obs, ctx()), "components_match_evidence") == {PASS}
    obs.run_view.components[0].series[0].points[0].cell = cell(0.19)  # a rounded/recomputed plot value
    assert statuses(score_turn(spec, obs, ctx()), "components_match_evidence") == {FAIL}


# ------------------------------------------------------------------------------- D63 rule alignment (M8e)


def _snow_matrix(
    metric_id: str, value: float, hub_id: str = "denver", coverage: tuple[int, int] = (365, 365)
) -> Matrix:
    unit = "%" if metric_id == "snowfall_percentage" else "days"
    col = column(metric_id, unit=unit, period=Y2025)
    rows = [Row(hub_id=hub_id, hub_name=NAMES[hub_id], cells={col.key: cell(value, coverage)})]
    return Matrix(
        kind=MatrixKind.COMPARISON, columns=[col], rows=rows, context={"kind": "comparison"}, generated_at=NOW
    )


@pytest.mark.parametrize(("case_id", "hub_id", "days"), [("E03", "denver", 34), ("E06", "minneapolis", 52)])
def test_d63_snow_day_count_is_optional_but_checked_when_present(
    case_id: str, hub_id: str, days: int
) -> None:
    """D63/D42: E03/E06 require the percentage and its coverage; the snow-day count is checked only when the
    evidence holds a snowfall_days cell (flash-lite answered with the percentage alone and failed)."""
    spec = CASES[case_id]
    pct = _snow_matrix("snowfall_percentage", days / 365 * 100, hub_id)
    days_rule = f"value {hub_id}/snowfall_days"

    only_pct = score_turn(spec, observe({"E1": pct}), ctx())
    assert statuses(only_pct, days_rule) == {SKIP}
    assert statuses(only_pct, f"value {hub_id}/snowfall_percentage") == {PASS}
    assert statuses(only_pct, "coverage") == {PASS}
    assert FAIL not in statuses(only_pct, "value ")

    both = score_turn(spec, observe({"E1": pct, "E2": _snow_matrix("snowfall_days", days, hub_id)}), ctx())
    assert statuses(both, days_rule) == {PASS}
    wrong = score_turn(
        spec, observe({"E1": pct, "E2": _snow_matrix("snowfall_days", days + 1, hub_id)}), ctx()
    )
    assert statuses(wrong, days_rule) == {FAIL}, "a present snow-day cell must equal the golden"

    only_days = score_turn(spec, observe({"E2": _snow_matrix("snowfall_days", days, hub_id)}), ctx())
    assert statuses(only_days, f"value {hub_id}/snowfall_percentage") == {FAIL}, "the percentage is required"
    partial = score_turn(
        spec, observe({"E1": _snow_matrix("snowfall_percentage", 9.0, hub_id, (360, 365))}), ctx()
    )
    assert statuses(partial, "coverage") == {FAIL}


def _houston_breakdown() -> Matrix:
    rate = column("building_loss_rate")
    values = {"IFLD": 0.1295535473038446, "HRCN": 0.05102848699428368, "HAIL": 0.00750375999084359}
    index = 0.18947841160155
    rows = [
        Row(hub_id="houston", hub_name=NAMES["houston"], hazard=HazardCode(h), cells={rate.key: cell(v)})
        for h, v in values.items()
    ]
    return Matrix(
        kind=MatrixKind.HUB_BREAKDOWN,
        columns=[rate],
        rows=rows,
        context=HubBreakdownContext(
            hub_id="houston",
            index=cell(index),
            index_rank=RankAmongHubs(rank=1, of=8),
            dominant=DominantHazard(hazard=HazardCode.IFLD, share=values["IFLD"] / index),
            shares={HazardCode(h): v / index for h, v in values.items()},
        ),
        generated_at=NOW,
    )


E11_LIVE_2 = (
    "While Houston has the highest building-loss index among the eight distribution hubs at 0.189 %/yr "
    "(ranking 1st of 8), this index represents normalised expected annual building damage across Harris "
    "County rather than operational downtime. The risk is driven mainly by Inland Flooding, which accounts "
    "for 68.4% of the hub's building-loss index (with a building loss rate of 0.130 %/yr and expected "
    "annual building loss of 1,086,745,610 USD/yr), followed by Hurricane risks at 26.9% (building loss "
    "rate of 0.0510 %/yr)."
)


def test_d63_e11_allows_hazard_shares_present_in_the_evidence() -> None:
    """D50/D63: the live flash-lite E11#2 answer cited hazard shares from analyze_hub; they are evidence, not
    a probability. Percentages that are not evidence shares, or shares stated as a chance, still fail."""
    e11, evidence = CASES["E11"], {"E1": _houston_breakdown()}
    results = score_turn(e11, observe(evidence, text=E11_LIVE_2), ctx())
    assert statuses(results, "forbidden percentage") == {PASS}
    assert statuses(results, "forbidden") == {PASS}
    rounded = observe(evidence, text="Inland flooding is 68% of it.")  # any display rounding of 68.37 %
    assert statuses(score_turn(e11, rounded, ctx()), "forbidden") == {PASS}

    no_evidence = score_turn(e11, observe({}, text=E11_LIVE_2, tool_calls=[]), ctx())
    failed = by_rule(no_evidence, "forbidden percentage")[0]
    assert failed.status == FAIL and "68.4%" in failed.detail  # a share counts only when it is in evidence
    for text in (
        "Inland Flooding accounts for 70% of the index.",  # not a share in the evidence
        "There is a 12% risk of closure next year.",
    ):
        results = score_turn(e11, observe(evidence, text=text), ctx())
        assert statuses(results, "forbidden percentage") == {FAIL}, text
    chance = "Houston has a 68.4% chance of shutting down."  # an evidence share presented as a probability
    assert FAIL in statuses(score_turn(e11, observe(evidence, text=chance), ctx()), "forbidden")


def test_d63_evidence_shares_include_the_resolved_breakdown_component() -> None:
    breakdown = _houston_breakdown()
    obs = observe({"E1": breakdown}, components=[TableComponent(type="breakdown", evidence_id="E1")])
    assert obs.run_view is not None and obs.run_view.components[0].breakdown is not None
    obs.evidence = {}  # only the component (ResolvedTable.breakdown) carries the shares now
    shares = evidence_shares(obs)
    assert any(abs(s - 68.37) < 0.01 for s in shares) and any(abs(s - 26.93) < 0.01 for s in shares)
    dominant = RankingContext(
        sort_column="aggregate_building_loss_rate",
        dominant={"houston": DominantHazard(hazard=HazardCode.IFLD, share=0.51)},
    )
    ranked = ranking({"houston": 0.1895}).model_copy(update={"context": dominant})
    assert evidence_shares(observe({"E1": ranked})) == {51.0}


E15_LIVE = [
    "St. Louis has the highest building-loss index among the five distribution hubs with more than 30 "
    "freezing days in 2025, followed by Denver and Chicago. Dallas, Houston, and Miami are excluded for "
    "having 29 or fewer freezing days.",
    "Five distribution hubs recorded more than 30 freezing days in 2025. Dallas, Houston, and Miami are "
    "excluded from this ranking having recorded 29, 13, and 0 freezing days respectively in 2025.",
]


@pytest.mark.parametrize("text", E15_LIVE)
def test_d63_e15_needs_dallas_and_29_in_one_sentence(text: str) -> None:
    """D63: both live flash-lite E15 answers named Dallas with 29 but failed the fixed unit pattern."""
    e15 = CASES["E15"]
    results = score_turn(e15, observe({}, text=text), ctx())
    assert statuses(results, "narrative number 29") == {PASS}
    split = "Dallas is excluded. The threshold was missed with 29 freezing days."
    assert statuses(score_turn(e15, observe({}, text=split), ctx()), "narrative number 29") == {FAIL}
    absent = "Dallas, Houston and Miami are excluded."
    assert statuses(score_turn(e15, observe({}, text=absent), ctx()), "narrative number 29") == {FAIL}


# ------------------------------------------------------------------------------------------ D64 rule fixes


E13_LIVE_HYDROGEN = (
    "Snow days for Denver are unavailable for 1930 because the historical weather dataset begins on "
    "January 1, 1940. If you would like to analyze Denver's snow days, you can request any period from "
    "January 1, 1940 onward (excluding the most recent ~5 days due to publication lag)."
)


def test_d64_e13_lag_disclosure_passes_but_any_snow_day_count_still_fails() -> None:
    """D64: the live hydrogen E13 answer (ERA5 lag disclosure, QA-12) passes; snow-day counts still fail."""
    e13 = CASES["E13"]
    assert statuses(score_turn(e13, observe({}, text=E13_LIVE_HYDROGEN), ctx()), "forbidden") == {PASS}
    for bad in (
        "Denver had 45 snow days in 1930.",
        "Denver had 45 snowfall days in 1930.",
        "In 1930 Denver recorded 45 days of snow.",
        "There were 45 days with snow in Denver that year.",
        "Denver had 45 days in 1930 with measurable snowfall.",
    ):
        assert FAIL in statuses(score_turn(e13, observe({}, text=bad), ctx()), "forbidden"), bad
    lag_variants = (
        "Data lags by about 5 days because of publication delay.",
        "The last 5 days are not yet published.",
        "ERA5 has a publication lag of 5 days.",
    )
    for ok in lag_variants:
        assert statuses(score_turn(e13, observe({}, text=ok), ctx()), "forbidden") == {PASS}, ok


def test_d64_e15_29_may_be_shown_in_a_displayed_exclusion_instead_of_prose() -> None:
    """D64 (QA-05): Dallas's 29 shown as a visible 'Not ranked' entry satisfies the narrative number;
    evidence that is not displayed, or a displayed reason with another value, still fails."""
    e15 = CASES["E15"]
    survivors = {h: v for h, v in golden_values("E15").items() if h in e15["expect"]["ordered_hubs"]}
    reasons = {
        "dallas": "29 freezing days, not > 30",
        "houston": "13 freezing days, not > 30",
        "miami": "0 freezing days, not > 30",
    }
    filtered = ranking(survivors, excluded=reasons)
    text = "Dallas, Houston and Miami missed the freezing-days threshold and are excluded from the ranking."
    shown = observe({"E1": filtered}, text=text, components=[TableComponent(evidence_id="E1")])
    assert statuses(score_turn(e15, shown, ctx()), "narrative number 29") == {PASS}
    not_displayed = observe({"E1": filtered}, text=text, components=[])
    assert statuses(score_turn(e15, not_displayed, ctx()), "narrative number 29") == {FAIL}
    wrong = ranking(survivors, excluded={**reasons, "dallas": "28 freezing days, not > 30"})
    wrong_shown = observe({"E1": wrong}, text=text, components=[TableComponent(evidence_id="E1")])
    assert statuses(score_turn(e15, wrong_shown, ctx()), "narrative number 29") == {FAIL}


def test_parallel_reports_in_the_same_second_never_overwrite_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two runs that start in the same second (different models or thinking levels, or the same config twice)
    get distinct report files; nothing is overwritten."""
    monkeypatch.setattr(runner, "render_markdown", lambda report: "report")
    base = {"generated_utc": "2026-12-02T18:06:50+00:00", "cases": [], "summary": {}}
    lite = {**base, "model_id": "google:gemini-3.5-flash-lite", "settings": {"thinking_level": "HIGH"}}
    flash = {**base, "model_id": "google:gemini-3.6-flash", "settings": {"thinking_level": "LOW"}}
    paths = [runner.write_report(r, tmp_path)[0] for r in (lite, flash, lite)]
    assert len({p.name for p in paths}) == 3
    assert paths[0].name == "evals-20261202T180650Z-gemini-3.5-flash-lite-HIGH.json"
    assert paths[2].name == "evals-20261202T180650Z-gemini-3.5-flash-lite-HIGH-2.json"
    assert json.loads(paths[0].read_text(encoding="utf-8"))["model_id"] == "google:gemini-3.5-flash-lite"


# ------------------------------------------------------------------------- D68 scorer and rule fixes (M8f)
# Every rule change has positive examples (live answers the audit classed as evaluation defects) and
# negative examples (genuinely wrong answers from the saved reports, docs/audit/eval-audit-2026-12-02.md)
# that still fail.

E09_LIVE_BOLD = (  # C14 (Sonnet MEDIUM) E09: correct, the number in bold
    "Detroit has the highest winter building-loss index of the four Midwest hubs, at 0.000721 %/yr, and it "
    "was driven mainly by Ice Storm. Detroit had **113** freezing days in 2025. Minneapolis had the most "
    "freezing days among the Midwest hubs, with 134."
)


def test_d68_s1_bold_numbers_count_as_narrative_numbers() -> None:
    """S1: Markdown emphasis around a number no longer hides it from the unit pattern (C5, C6, C14 E09)."""
    e09 = CASES["E09"]
    rule = "narrative number 113"
    for text in (
        E09_LIVE_BOLD,
        "Detroit recorded *113* freezing days.",
        "Detroit had __113__ freezing days.",
    ):
        assert statuses(score_turn(e09, observe({}, text=text), ctx()), rule) == {PASS}, text
    for wrong in (
        "Detroit had **112** freezing days in 2025.",  # another number
        "Detroit had **113** snow days in 2025.",  # another quantity
        "Detroit had **1130** freezing days in 2025.",  # never a substring
        "Detroit had freezing days in 2025.",  # no number
    ):
        assert statuses(score_turn(e09, observe({}, text=wrong), ctx()), rule) == {FAIL}, wrong


def test_d68_s1_identifiers_keep_underscores_and_forbidden_patterns_use_raw_text() -> None:
    from evals.scoring import strip_emphasis

    assert strip_emphasis("**113** and _45_ days") == "113 and 45 days"
    assert strip_emphasis("HRCN_EALR and TRND_ALR_NPCTL") == "HRCN_EALR and TRND_ALR_NPCTL"
    results = score_turn(CASES["E09"], observe({}, text="**HRCN_EALR** is 12 for Detroit."), ctx())
    assert FAIL in statuses(results, "global_forbidden")


def _category_comparison(categories: dict[str, dict[str, float]], status: CellStatus | None = None) -> Matrix:
    cols = {c: column(category=c) for c in categories}
    hubs = list(next(iter(categories.values())))
    rows = []
    for hub in hubs:
        cells = {
            col.key: Cell(value=categories[c][hub], status=status or CellStatus.VALUE)
            for c, col in cols.items()
        }
        rows.append(Row(hub_id=hub, hub_name=NAMES[hub], cells=cells))
    return Matrix(
        kind=MatrixKind.COMPARISON,
        columns=list(cols.values()),
        rows=rows,
        context={"kind": "comparison"},
        generated_at=NOW,
    )


def _e02_value(hub: str, hazard: str) -> float:
    return next(
        v["value"] for v in CASES["E02"]["expect"]["values"] if (v["hub_id"], v["hazard"]) == (hub, hazard)
    )


def _e02_categories() -> dict[str, dict[str, float]]:
    """The C2 E02 evidence: the Hurricane and Flood category indices (Flood = IFLD + CFLD, merged)."""
    hubs = ("miami", "houston")
    return {
        "Hurricane": {h: _e02_value(h, "HRCN") for h in hubs},
        "Flood": {h: _e02_value(h, "IFLD") + _e02_value(h, "CFLD") for h in hubs},
    }


def test_d68_s3_single_hazard_category_equals_its_hazard_but_a_merged_category_never_does() -> None:
    """S3: the Hurricane category is HRCN only, so its index cell is the HRCN building loss rate (C2 E02);
    the Flood category (IFLD + CFLD) never satisfies a per-hazard rule: C2/X1 E02 still fail."""
    e02 = CASES["E02"]
    results = score_turn(e02, observe({"E1": _category_comparison(_e02_categories())}), ctx())
    hrcn = [r for r in results if "HRCN" in r.rule]
    assert hrcn and {r.status for r in hrcn} == {PASS}, hrcn
    for hazard in ("IFLD", "CFLD"):
        flood = [r for r in results if hazard in r.rule and r.rule.startswith(("value", "pairwise"))]
        assert flood and {r.status for r in flood} == {FAIL}, flood
    assert turn_status(results) == FAIL


def test_d68_s3_needs_a_real_value_and_the_exact_single_hazard() -> None:
    """A category total of 0 (it may stand for a Not Applicable hazard, D10) is not the hazard's value; a
    wrong value or order still fails; the Winter category (three hazards) never matches one winter hazard."""
    e02 = CASES["E02"]
    miami_rule, pair_rule = "value miami/building_loss_rate/HRCN", "pairwise building_loss_rate/HRCN"
    zero = _category_comparison({"Hurricane": {"miami": 0.0, "houston": 0.0}}, CellStatus.ZERO)
    assert statuses(score_turn(e02, observe({"E1": zero}), ctx()), miami_rule) == {FAIL}
    wrong = _category_comparison({"Hurricane": {"miami": 0.09, "houston": _e02_value("houston", "HRCN")}})
    assert statuses(score_turn(e02, observe({"E1": wrong}), ctx()), miami_rule) == {FAIL}
    swapped = _category_comparison({"Hurricane": {"miami": 0.04, "houston": 0.05}})
    assert statuses(score_turn(e02, observe({"E1": swapped}), ctx()), pair_rule) == {FAIL}
    hurricane = _category_comparison({"Hurricane": _e02_categories()["Hurricane"]})
    assert statuses(score_turn(e02, observe({"E1": hurricane}), ctx()), pair_rule) == {PASS}
    spec = {"hub_id": "detroit", "metric_id": "building_loss_rate", "hazard": "WNTW", "value": 0.0001,
            "unit": "%/yr", "tolerance": 1e-9, "tolerance_kind": "relative"}  # fmt: skip
    winter_index = _category_comparison({"Winter": {"detroit": 0.0001}})
    assert statuses(score_turn(case(values=[spec]), observe({"E1": winter_index}), ctx()), "value ") == {FAIL}


E03_LIVE_REANALYSIS = (  # C5 (gemini-3.6-flash LOW) E03
    "In 2025 (January 1, 2025 to December 31, 2025), **9.32%** of days in Denver had snowfall.\n\nThe table "
    "shows the disruption exposure metric for Denver over the complete 2025 calendar year based on "
    "Open-Meteo ERA5 reanalysis data. All 365 expected days were covered."
)


def test_d68_r1_e03_accepts_reanalysis_as_the_modelled_disclosure() -> None:
    """R1: 'ERA5 reanalysis' discloses modelled data (C5, C6 E03); ERA5 is still required, and answers with
    neither disclosure (the C7 and C10 E03 setup turns) still fail."""
    e03, rule = CASES["E03"], "mentions /modell?ed|reanalysis/"
    evidence = {"E1": _snow_matrix("snowfall_percentage", 34 / 365 * 100)}
    passed = score_turn(e03, observe(evidence, text=E03_LIVE_REANALYSIS), ctx())
    assert turn_status(passed) == PASS, [r for r in passed if r.status == FAIL]
    modeled = "Modeled (ERA5) data: 9.32% of 2025 days had snowfall."
    assert statuses(score_turn(e03, observe(evidence, text=modeled), ctx()), rule) == {PASS}
    for text in (
        "In Denver, 9.32% of days in 2025 had snowfall.",  # C7 E03 setup
        "About 9.32% of days in Denver in 2025 had measurable snowfall (daily snowfall above zero).",  # C10
    ):
        results = score_turn(e03, observe(evidence, text=text), ctx())
        assert statuses(results, rule) == {FAIL} and statuses(results, "mentions /ERA5/") == {FAIL}, text
    modelled_only = "In 2025, 9.32% of days in Denver had modelled snowfall."  # C15: R1b is not implemented
    assert statuses(score_turn(e03, observe(evidence, text=modelled_only), ctx()), "mentions /ERA5/") == {
        FAIL
    }


def _severe_storm_ranking(order: list[str] | None = None) -> Matrix:
    rest = {"st_louis": 0.02, "chicago": 0.019, "houston": 0.01, "detroit": 0.009, "miami": 0.001}
    values = golden_values("E10") | rest
    if order is not None:  # the same values assigned in another order
        values = dict(zip(order, sorted(values.values(), reverse=True), strict=True))
    return ranking(values, column(category="Severe Storm"))


E10_LIVE_LEADERS = (  # C11 (Haiku MEDIUM) E10, shown with a bar chart of the full ranking
    "Denver has the highest severe-storm building-loss index of the eight hubs, followed by Dallas, and the "
    "two are well ahead of the rest. Denver's severe-storm index is driven mainly by Hail, and Dallas's by "
    "Hail as well; for most other hubs Tornado dominates."
)


@pytest.mark.parametrize("kind", ["table", "bar_chart"])
def test_d68_r2_e10_third_hub_may_be_shown_in_a_displayed_ranking(kind: str) -> None:
    """R2 (QA-05): Minneapolis, 3rd, is visible in a displayed Severe Storm ranking (C4 table, C11 bar chart);
    Denver and Dallas must still be named in prose."""
    e10, rule = CASES["E10"], "mentions /minneapolis/"
    for top_n in (None, 3):
        component = TableComponent(type=kind, evidence_id="E1", top_n=top_n)
        shown = observe({"E1": _severe_storm_ranking()}, text=E10_LIVE_LEADERS, components=[component])
        results = score_turn(e10, shown, ctx())
        assert statuses(results, rule) == {PASS}
        assert turn_status(results) == PASS, [r for r in results if r.status == FAIL]


def test_d68_r2_negative_examples_still_fail() -> None:
    e10, rule = CASES["E10"], "mentions /minneapolis/"
    full = {"E1": _severe_storm_ranking()}

    def mention(components: list[TableComponent], evidence: dict | None = None) -> set[str]:
        obs = observe(evidence or full, text=E10_LIVE_LEADERS, components=components)
        return statuses(score_turn(e10, obs, ctx()), rule)

    assert mention([]) == {FAIL}, "not displayed"
    assert mention([TableComponent(evidence_id="E1", top_n=2)]) == {FAIL}, "cut off above Minneapolis"
    assert mention([TableComponent(evidence_id="E1", hub_ids=["minneapolis"])]) == {FAIL}, "rank not visible"
    fourth = ["denver", "dallas", "st_louis", "minneapolis", "chicago", "houston", "detroit", "miami"]
    assert mention([TableComponent(evidence_id="E1")], {"E1": _severe_storm_ranking(fourth)}) == {FAIL}
    overall = {"E1": ranking(golden_values("E07") | REST_OF_E07)}  # the overall index: Minneapolis 7th
    assert mention([TableComponent(evidence_id="E1")], overall) == {FAIL}, "another metric"
    no_dallas = observe(full, text="Denver leads.", components=[TableComponent(evidence_id="E1")])
    assert statuses(score_turn(e10, no_dallas, ctx()), "mentions /dallas/") == {FAIL}, "leaders stay in prose"
    blank = observe(full, text="", components=[], status=RunStatus.PARTIAL)  # C2 E10: output retries
    assert turn_status(score_turn(e10, blank, ctx())) == FAIL


def _midwest(metric_id: str, values: dict[str, float], period: PeriodRange = Y2025) -> Matrix:
    return ranking(values, column(metric_id, unit="days", period=period))


def test_d68_r4_e01_accepts_2025_freezing_days_in_the_verified_order() -> None:
    """R4: 2025 freezing days are a valid D8 disruption-exposure answer; the order and values are the
    research goldens (Minneapolis 134 > Detroit 113 > Chicago 104 > St. Louis 82)."""
    e01 = CASES["E01"]
    good = _midwest("freezing_days", golden_values("E01", 4))
    text = (
        "By 2025 freezing days (disruption exposure) Minneapolis leads; by building loss (physical) Detroit."
    )
    results = score_turn(e01, observe({"E1": good}, text=text), ctx())
    assert statuses(results, "ordered_hubs_by_metric freezing_days") == {PASS}
    assert turn_status(results) == PASS, [r for r in results if r.status == FAIL]


def test_d68_r4_negative_examples_still_fail() -> None:
    """A wrong freezing-days order fails; a multi-year window (C4: 2021-2025) has no verified golden and is
    not accepted; the physical/asset mention stays required (C4, C11, C15)."""
    e01 = CASES["E01"]
    text = "Disruption exposure by freezing days; physical asset risk differs."
    swapped = golden_values("E01", 4) | {"detroit": 104.0, "chicago": 113.0}
    results = score_turn(e01, observe({"E1": _midwest("freezing_days", swapped)}, text=text), ctx())
    assert FAIL in statuses(results, "ordered_hubs_by_metric freezing_days")
    five_years = PeriodRange(start=date(2021, 1, 1), end=date(2025, 12, 31))
    multi = {"minneapolis": 700.0, "detroit": 600.0, "chicago": 550.0, "st_louis": 450.0}
    results = score_turn(e01, observe({"E1": _midwest("freezing_days", multi, five_years)}, text=text), ctx())
    assert any(r.status == FAIL and "none of the expected metrics" in r.detail for r in results)
    no_physical = "Minneapolis has the most freezing days in 2025 (disruption exposure)."
    good = _midwest("freezing_days", golden_values("E01", 4))
    results = score_turn(e01, observe({"E1": good}, text=no_physical), ctx())
    assert statuses(results, "mentions /physical") == {FAIL}


# ------------------------------------------------------------------------------- D68 report completeness (S2)


def scripted_repair(prompt: str, returned: list[str], info: AgentInfo, retries: int) -> ModelResponse:
    """E10 with one rejected output (an unknown evidence id) before the accepted answer."""
    text = "Denver, Dallas and Minneapolis lead."
    if not returned:
        return call(
            "rank_hubs", {"metric": {"metric_id": "aggregate_building_loss_rate", "category": "Severe Storm"}}
        )
    if retries == 0:
        return final(info, text, ["E9"], [{"type": "table", "evidence_id": "E9"}])
    return final(info, text, ["E1"], [{"type": "bar_chart", "evidence_id": "E1", "top_n": 3}])


def test_d68_s2_report_keeps_repairs_cells_view_options_and_the_call_sequence(tmp_path: Path) -> None:
    report = _run(tmp_path, runner.EvalOptions(case_ids=["E10"], repeats=1), script=scripted_repair)
    run = report["cases"][0]["runs"][0]
    assert run["status"] == PASS, run["failures"]
    assert [r["status"] for r in run["output_repairs"]] == ["rejected"]
    assert "Unknown evidence ids ['E9']" in run["output_repairs"][0]["error"]
    assert run["tool_call_sequence"][0] == ["rank_hubs"] and len(run["tool_call_sequence"]) == 3
    assert run["model_messages"] and run["model_messages"] >= 6
    evidence = run["evidence"][0]
    assert len(evidence["rows"]) == evidence["row_count"] == 8
    key = "aggregate_building_loss_rate:severe_storm"
    assert evidence["rows"][0]["cells"][key]["status"] == "value"
    assert evidence["rows"][0]["cells"][key]["value"] == evidence["rows"][0]["value"]
    assert evidence["rows"][0]["rank"] == 1
    component = run["components"][0]
    assert component["type"] == "bar_chart" and component["top_n"] == 3 and component["hub_ids"] is None
    assert [r["hub_id"] for r in component["rows_shown"]] == ["denver", "dallas", "minneapolis"]
    assert component["excluded"] == []


def test_d68_s2_evidence_summary_keeps_every_column_and_excluded_cells() -> None:
    freezing = column("freezing_days", unit="days", period=Y2025)
    index = column()
    rows = [
        Row(hub_id=h, hub_name=NAMES[h], rank=i + 1, cells={index.key: cell(v), freezing.key: cell(d)})
        for i, (h, v, d) in enumerate([("st_louis", 0.1419, 82.0), ("denver", 0.1355, 110.0)])
    ]
    dallas = Exclusion(hub_id="dallas", reason="29 freezing days, not > 30", cells={freezing.key: cell(29)})
    matrix = Matrix(
        kind=MatrixKind.RANKING,
        columns=[index, freezing],
        rows=rows,
        context=RankingContext(sort_column=index.key),
        excluded=[dallas],
        generated_at=NOW,
    )
    summary = runner._evidence_summary(observe({"E1": matrix}))[0]
    assert summary["rows"][1]["cells"][freezing.key]["value"] == 110.0
    assert summary["excluded"][0]["cells"][freezing.key]["value"] == 29


# ------------------------------------------------------------------------------- D68 --cases-file

SYNTHETIC = Path(__file__).parent / "fixtures" / "synthetic_cases.json"


def test_d68_cases_file_is_run_and_recorded(tmp_path: Path) -> None:
    report = _run(tmp_path, runner.EvalOptions(repeats=1, cases_file=str(SYNTHETIC)))
    assert report["cases_file"] == str(SYNTHETIC.resolve())
    assert [c["id"] for c in report["cases"]] == ["S01"] and report["cases"][0]["status"] == PASS
    assert "synthetic_cases.json" in runner.render_markdown(report)
    default = runner.dry_run_plan(runner.EvalOptions(repeats=1), caps=EVERYTHING)
    assert default["cases_file"].endswith("product_cases.json")


def test_d68_cli_dry_run_with_a_cases_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run-evals", "--dry-run", "--repeats", "1", "--cases-file", str(SYNTHETIC)]) == 0
    out = capsys.readouterr().out
    assert "synthetic_cases.json" in out and "S01" in out and "E01" not in out
