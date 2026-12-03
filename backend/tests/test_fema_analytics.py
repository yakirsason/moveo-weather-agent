"""M2 FEMA analytics, deterministic core: every FEMA metric, categories, comparison, hub breakdown and numeric
filters. Golden values are recomputed from the read-only Phase 1 research results (backend/evals/goldens.py)
and from the product evaluation cases, never typed by hand."""

from __future__ import annotations

import importlib.util
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import engine, metrics
from app.contracts import (
    Category,
    CellStatus,
    ComparisonContext,
    Dimension,
    HazardCode,
    HubBreakdownContext,
    LimitationCode,
    Matrix,
    MatrixKind,
    MetricFilter,
    MetricRequest,
    PeriodSpec,
    RankingContext,
)
from app.engine import SourceData
from app.hubs import load_registry
from app.sources.fema import FEMA_FIELDS, normalise
from tests.fema_fixture import attributes_by_fips

BACKEND = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 2, tzinfo=UTC)
AGG = MetricRequest(metric_id="aggregate_building_loss_rate")


def _goldens():
    name = "eval_goldens"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, BACKEND / "evals" / "goldens.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


goldens = _goldens()
RESEARCH = goldens.load_research()
CASES = {c["id"]: c for c in goldens.load_cases()["cases"]}


@pytest.fixture(scope="module")
def data() -> SourceData:
    return SourceData(fema={fips: normalise(a) for fips, a in attributes_by_fips().items()})


@pytest.fixture(scope="module")
def registry():
    return load_registry()


@pytest.fixture(scope="module")
def hubs(registry):
    return [registry.snapshot(h.hub_id) for h in registry.list_active()]


def _select(hubs, ids):
    by_id = {h.hub_id: h for h in hubs}
    return [by_id[i] for i in ids]


def _midwest(registry):
    return [registry.snapshot(h.hub_id) for h in registry.list_active("Midwest")]


def _rank(metric, hubs, data, **kw):
    kw.setdefault("order", "desc")
    kw.setdefault("limit", None)
    return engine.build_ranking(metric=metric, hubs=hubs, data=data, generated_at=NOW, sources=[], **kw)


def _close(actual: float | None, expected: float, rel: float = 1e-9) -> bool:
    return actual is not None and abs(actual - expected) <= rel * max(abs(actual), abs(expected))


# --------------------------------------------------------------------------- every FEMA metric vs research


@pytest.mark.parametrize(
    "metric_id", ["building_loss_rate", "building_expected_annual_loss", "hazard_frequency"]
)
def test_per_hazard_metrics_match_research(metric_id, hubs, data):
    for hub in hubs:
        for hazard in HazardCode:
            result = engine.cell_for(MetricRequest(metric_id=metric_id, hazard=hazard), hub, data)
            expected = goldens.metric_value(
                RESEARCH, hub_id=hub.hub_id, metric_id=metric_id, hazard=hazard.value
            )
            if expected is None:  # FEMA "Not Applicable": flagged, never 0 (D10)
                assert result.cell.status == CellStatus.NOT_APPLICABLE and result.cell.value is None
            else:
                assert _close(result.cell.value, expected), (hub.hub_id, hazard, result.cell, expected)


def test_building_exposure_matches_research(hubs, data):
    for hub in hubs:
        for hazard in HazardCode:
            cell = engine.cell_for(
                MetricRequest(metric_id="building_exposure", hazard=hazard), hub, data
            ).cell
            raw = RESEARCH.profiles[hub.hub_id]["hazards"][hazard.value]
            if raw["status"] == "not_applicable":
                assert cell.status == CellStatus.NOT_APPLICABLE
            else:
                assert _close(cell.value, raw["EXPB"]) or cell.value == raw["EXPB"] == 0


@pytest.mark.parametrize("category", [None, *Category])
def test_aggregate_index_and_categories_match_research(category, hubs, data):
    for hub in hubs:
        result = engine.cell_for(
            MetricRequest(metric_id="aggregate_building_loss_rate", category=category), hub, data
        )
        expected = goldens.metric_value(
            RESEARCH,
            hub_id=hub.hub_id,
            metric_id="aggregate_building_loss_rate",
            category=category.value if category else None,
        )
        assert _close(result.cell.value, expected), (hub.hub_id, category)
        assert result.aggregated


def test_aggregate_expected_annual_loss_sums_hazards_with_d10(hubs, data):
    request = MetricRequest(metric_id="building_expected_annual_loss", category=Category.FLOOD)
    for hub in hubs:
        result = engine.cell_for(request, hub, data)
        raw = RESEARCH.profiles[hub.hub_id]["hazards"]
        expected = sum(raw[h]["EALB"] or 0.0 for h in ("IFLD", "CFLD"))  # Not Applicable contributes 0
        assert _close(result.cell.value, expected)
        if raw["CFLD"]["status"] == "not_applicable":
            assert HazardCode.CFLD in result.not_applicable
    # Miami vs Houston dollars (research findings §5.C): Harris larger on dollars, Miami larger on rate.
    miami, houston = _select(hubs, ["miami", "houston"])
    eal = MetricRequest(metric_id="building_expected_annual_loss", hazard=HazardCode.HRCN)
    assert engine.cell_for(eal, houston, data).cell.value > engine.cell_for(eal, miami, data).cell.value


def test_frequency_units_and_record_periods_per_hazard():
    expected_units = {
        "days/yr": {"WNTW", "CWAV", "ISTM", "IFLD", "HWAV"},  # D79: was event-days/yr
        "events/yr": {"HRCN", "TRND", "HAIL", "SWND"},
    }
    for unit, hazards in expected_units.items():
        for h in hazards:
            assert metrics.unit_for(MetricRequest(metric_id="hazard_frequency", hazard=h)) == unit
    assert (
        metrics.unit_for(MetricRequest(metric_id="hazard_frequency", hazard="CFLD")) == "modelled events/yr"
    )
    col = engine.make_column(MetricRequest(metric_id="hazard_frequency", hazard="WNTW"), "December 2025")
    assert col.unit == "days/yr" and "2005-2024" in col.label
    assert col.dimension == Dimension.DISRUPTION_EXPOSURE  # frequencies are Disruption Exposure (D8)
    for spec in goldens.iter_value_specs(CASES["E01"]["expect"]):
        if spec["metric_id"] == "hazard_frequency":
            assert (
                metrics.unit_for(MetricRequest(metric_id="hazard_frequency", hazard=spec["hazard"]))
                == spec["unit"]
            )


def test_no_expected_annual_losses_is_a_real_zero(hubs, data):
    (miami,) = _select(hubs, ["miami"])
    cell = engine.cell_for(MetricRequest(metric_id="building_loss_rate", hazard="WNTW"), miami, data).cell
    assert cell.status == CellStatus.ZERO and cell.value == 0


# --------------------------------------------------------------------------- golden acceptance cases


def test_midwest_winter_golden_e01(registry, data):
    entry = CASES["E01"]["expect"]["ordered_hubs_by_metric"][0]
    assert entry["by"] == {
        "metric_id": "aggregate_building_loss_rate",
        "category": "Winter",
        "region": "Midwest",
        "order": "desc",
    }
    m = _rank(
        MetricRequest(metric_id="aggregate_building_loss_rate", category="Winter"), _midwest(registry), data
    )
    assert (
        [r.hub_id for r in m.rows]
        == entry["ordered_hubs"]
        == ["detroit", "st_louis", "chicago", "minneapolis"]
    )
    key = m.columns[0].key
    for spec in entry["values"]:
        row = next(r for r in m.rows if r.hub_id == spec["hub_id"])
        assert _close(row.cells[key].value, spec["value"], spec["tolerance"])
    assert m.columns[0].dimension == Dimension.PHYSICAL_ASSET_RISK


@pytest.mark.parametrize("index", [1, 2])
def test_midwest_winter_frequency_orderings_e01(index, registry, data):
    entry = CASES["E01"]["expect"]["ordered_hubs_by_metric"][index]
    hazard = entry["by"]["hazard"]
    m = _rank(MetricRequest(metric_id="hazard_frequency", hazard=hazard), _midwest(registry), data)
    assert [r.hub_id for r in m.rows] == entry["ordered_hubs"]
    assert m.columns[0].dimension.value == entry["dimension"]
    key = m.columns[0].key
    for spec in entry["values"]:
        row = next(r for r in m.rows if r.hub_id == spec["hub_id"])
        assert _close(row.cells[key].value, spec["value"], spec["tolerance"])
        assert m.columns[0].unit == spec["unit"]
    assert LimitationCode.FREQUENCY_BASIS_DIFFERS in m.limitation_codes
    assert LimitationCode.BUILDING_INDEX_NOT_DISRUPTION not in m.limitation_codes


def test_miami_vs_houston_comparison_e02(hubs, data):
    expect = CASES["E02"]["expect"]
    requests = [MetricRequest(metric_id="building_loss_rate", hazard=h) for h in ("HRCN", "IFLD", "CFLD")]
    m = engine.build_comparison(
        metric_requests=requests,
        hubs=_select(hubs, ["miami", "houston"]),
        data=data,
        generated_at=NOW,
        sources=[],
    )
    assert m.kind == MatrixKind.COMPARISON and isinstance(m.context, ComparisonContext)
    assert [r.hub_id for r in m.rows] == ["miami", "houston"] and all(r.rank is None for r in m.rows)
    for spec in expect["values"]:
        row = next(r for r in m.rows if r.hub_id == spec["hub_id"])
        assert _close(
            row.cells[f"building_loss_rate:{spec['hazard']}"].value, spec["value"], spec["tolerance"]
        )
    for pair in expect["pairwise"]:
        assert m.context.highest[f"building_loss_rate:{pair['hazard']}"] == [pair["greater"]]
    assert m.excluded == []
    Matrix.model_validate_json(m.model_dump_json())


def test_dallas_breakdown_e04(hubs, data):
    (dallas,) = _select(hubs, ["dallas"])
    m = engine.build_hub_breakdown(hub=dallas, peers=hubs, data=data, generated_at=NOW, sources=[])
    ctx = m.context
    assert m.kind == MatrixKind.HUB_BREAKDOWN and isinstance(ctx, HubBreakdownContext)
    for spec in CASES["E04"]["expect"]["ranks"]:
        if spec["metric_id"] == "aggregate_building_loss_rate":
            got = ctx.index_rank
        else:
            got = ctx.hazard_ranks[HazardCode(spec["hazard"])]
        assert (got.rank, got.of) == (spec["rank"], spec["of"]), spec
    # Inland flooding is the largest single contributor (59 %); hail and tornado follow.
    assert ctx.dominant.hazard == HazardCode.IFLD and round(ctx.dominant.share, 2) == 0.59
    assert [r.hazard for r in m.rows[:3]] == [HazardCode.IFLD, HazardCode.HAIL, HazardCode.TRND]
    assert len(m.rows) == 10 and all(r.hub_id == "dallas" for r in m.rows)
    assert sum(ctx.shares.values()) == pytest.approx(1.0)
    assert ctx.shares[HazardCode.CFLD] == 0  # Not Applicable: 0 in the index only, still flagged in its row
    cfld = next(r for r in m.rows if r.hazard == HazardCode.CFLD)
    assert cfld.cells["building_loss_rate"].status == CellStatus.NOT_APPLICABLE
    assert LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO in m.limitation_codes
    expected_index = goldens.metric_value(RESEARCH, hub_id="dallas", metric_id="aggregate_building_loss_rate")
    assert _close(ctx.index.value, expected_index)
    severe = goldens.metric_value(
        RESEARCH, hub_id="dallas", metric_id="aggregate_building_loss_rate", category="Severe Storm"
    )
    assert _close(ctx.category_totals[Category.SEVERE_STORM].value, severe)
    assert sum(c.value for c in ctx.category_totals.values()) == pytest.approx(ctx.index.value)
    assert sorted(ctx.peer_hub_ids) == sorted(h.hub_id for h in hubs)
    assert engine.summarize(m).startswith(
        "hub_breakdown | building_loss_rate, building_expected_annual_loss | hub dallas | 10 hazards"
    )
    Matrix.model_validate_json(m.model_dump_json())


def test_dallas_vs_denver_pairwise_e05(hubs, data):
    requests = [AGG, MetricRequest(metric_id="building_loss_rate", hazard="HAIL")]
    m = engine.build_comparison(
        metric_requests=requests,
        hubs=_select(hubs, ["dallas", "denver"]),
        data=data,
        generated_at=NOW,
        sources=[],
    )
    for pair in CASES["E05"]["expect"]["pairwise"]:
        key = metrics.column_key(MetricRequest(metric_id=pair["metric_id"], hazard=pair.get("hazard")))
        assert m.context.highest[key] == [pair["greater"]]
    assert set(m.context.dominant["aggregate_building_loss_rate"]) == {"dallas", "denver"}


@pytest.mark.parametrize("case_id", ["E07", "E10"])
def test_category_and_overall_orderings(case_id, hubs, data):
    expect = CASES[case_id]["expect"]
    by = expect["ordered_by"]
    m = _rank(MetricRequest(metric_id=by["metric_id"], category=by.get("category")), hubs, data)
    assert [r.hub_id for r in m.rows] == expect["ordered_hubs"]


# ------------------------------------------------------------------------- numeric filters (FEMA thresholds)

HAIL_GT = {"metric_id": "building_loss_rate", "hazard": "HAIL", "op": "gt", "value": 200}  # D79: 0.02 %/yr


def _flt(spec: dict) -> MetricFilter:
    return MetricFilter(
        metric=MetricRequest(
            metric_id=spec["metric_id"], hazard=spec.get("hazard"), category=spec.get("category")
        ),
        op=spec["op"],
        value=spec["value"],
    )


def test_filter_by_fema_threshold_excludes_with_reasons(hubs, data):
    by = {"metric_id": "aggregate_building_loss_rate", "order": "desc", "filters": [HAIL_GT]}
    expected_order = goldens.ranking(RESEARCH, by)
    _, expected_excluded = goldens.apply_filters(RESEARCH, by)
    m = _rank(AGG, hubs, data, filters=[_flt(HAIL_GT)])
    assert [r.hub_id for r in m.rows] == expected_order
    assert [r.rank for r in m.rows] == list(range(1, len(expected_order) + 1))
    assert {e.hub_id for e in m.excluded} == {e["hub_id"] for e in expected_excluded}
    assert 0 < len(m.excluded) < len(hubs)
    for e in m.excluded:
        assert re.fullmatch(r"(<0\.01|[\d,]+(\.\d+)?) building loss rate \(Hail\), not > 200", e.reason), (
            e.reason
        )
    # The filter column is part of the matrix and shown for the kept hubs.
    assert [c.key for c in m.columns] == ["aggregate_building_loss_rate", "building_loss_rate:HAIL"]
    assert all(r.cells["building_loss_rate:HAIL"].value > 200 for r in m.rows)
    assert m.context.filters == [_flt(HAIL_GT)]
    assert LimitationCode.INCOMPLETE_DATA not in m.limitation_codes
    assert "filters building_loss_rate:HAIL gt 200" in engine.summarize(m)


def test_filter_reason_matches_e15_format():
    period = PeriodSpec(start="2025-01-01", end="2025-12-31")
    days = MetricFilter(metric=MetricRequest(metric_id="freezing_days", period=period), op="gt", value=30)
    cell = engine.Cell(value=29.0, status=CellStatus.VALUE)
    assert engine.exclusion_reason(days, cell) == "29 freezing days, not > 30"
    # [D79] a FEMA value reads as the table shows it ($ per $1M: whole dollars, 3 significant digits, <0.01)
    flt = MetricFilter(metric=MetricRequest(metric_id="aggregate_building_loss_rate"), op="gt", value=30)
    for value, shown in ((7.2132, "7.21 "), (1893.42, "1,893 "), (0.0004, "<0.01 ")):
        assert engine.exclusion_reason(flt, engine.Cell(value=value, status=CellStatus.VALUE)).startswith(
            shown
        )
    assert engine.format_number(1.2e-7, 4) == "1.2e-07"
    assert engine.format_number(1086658092.28, 0) == "1086658092"


def test_filter_on_not_applicable_excludes_never_zero(hubs, data):
    flt = MetricFilter(metric=MetricRequest(metric_id="hazard_frequency", hazard="HRCN"), op="gte", value=0)
    m = _rank(AGG, hubs, data, filters=[flt])
    excluded = {e.hub_id: e.reason for e in m.excluded}
    assert set(excluded) == {"denver", "minneapolis"}
    assert excluded["denver"] == "not applicable hazard frequency (Hurricane), not >= 0"
    assert len(m.rows) == 6


def test_multiple_filters_first_failure_is_the_reason_and_limit_applies_after(hubs, data):
    filters = [
        _flt({"metric_id": "aggregate_building_loss_rate", "op": "gte", "value": 1000}),
        _flt({"metric_id": "building_loss_rate", "hazard": "IFLD", "op": "lt", "value": 1200}),
    ]
    m = _rank(AGG, hubs, data, filters=filters, limit=2, order="asc")
    by = {
        "metric_id": "aggregate_building_loss_rate",
        "filters": [
            {"metric_id": "aggregate_building_loss_rate", "op": "gte", "value": 1000},
            {"metric_id": "building_loss_rate", "hazard": "IFLD", "op": "lt", "value": 1200},
        ],
    }
    kept, expected_excluded = goldens.apply_filters(RESEARCH, by)
    asc = goldens.ranking(RESEARCH, {**by, "order": "asc"})
    assert [r.hub_id for r in m.rows] == asc[:2]
    assert {e.hub_id for e in m.excluded} == {e["hub_id"] for e in expected_excluded}
    for e in m.excluded:
        # Same reason as the research-derived golden, except our label also names the filter's hazard and the
        # value is rounded for display: '<value> <metric> [(<hazard>)], not <op> <threshold>'.
        golden_suffix = next(x["reason"] for x in expected_excluded if x["hub_id"] == e.hub_id).split(" ", 1)[
            1
        ]
        if golden_suffix.startswith("building loss rate,"):
            golden_suffix = golden_suffix.replace(
                "building loss rate,", "building loss rate (Inland Flooding),", 1
            )
        assert e.reason.split(" ", 1)[1] == golden_suffix
    # Only one column for a metric used both as ranking metric and filter.
    assert [c.key for c in m.columns] == ["aggregate_building_loss_rate", "building_loss_rate:IFLD"]
    assert len(kept) >= 2


def test_insufficient_data_filter_value_is_excluded_not_zero(hubs, data):
    attrs = attributes_by_fips()
    dallas = dict(attrs["48113"])
    dallas["TRND_EALR"], dallas["TRND_ALRB"] = "Insufficient Data", None
    patched = SourceData(fema={**data.fema, "48113": normalise(dallas)})
    tornado = MetricRequest(metric_id="building_loss_rate", hazard="TRND")
    flt = MetricFilter(metric=tornado, op="lt", value=10_000)
    m = _rank(AGG, hubs, patched, filters=[flt])
    assert {e.hub_id: e.reason for e in m.excluded} == {
        "dallas": "insufficient data building loss rate (Tornado), not < 10000"
    }
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes
    # The index itself is incomplete for Dallas: unranked and excluded, never 0.
    m2 = _rank(AGG, hubs, patched)
    assert {e.hub_id for e in m2.excluded} == {"dallas"} and "insufficient data" in m2.excluded[0].reason


def test_comparison_filters_and_unavailable_rows(hubs, data):
    partial = SourceData(fema={f: r for f, r in data.fema.items() if f != "12086"})  # Miami missing
    flt = _flt({"metric_id": "aggregate_building_loss_rate", "op": "gt", "value": 1300})
    m = engine.build_comparison(
        metric_requests=[MetricRequest(metric_id="hazard_frequency", hazard="HAIL")],
        hubs=_select(hubs, ["houston", "miami", "denver", "detroit"]),
        data=partial,
        generated_at=NOW,
        sources=[],
        filters=[flt],
    )
    assert [r.hub_id for r in m.rows] == ["houston", "denver"]
    reasons = {e.hub_id: e.reason for e in m.excluded}
    assert reasons["miami"].startswith("unavailable aggregate building loss rate")
    assert reasons["detroit"].startswith("749 aggregate building loss rate, not > 1300")
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes
    no_filter = engine.build_comparison(
        metric_requests=[AGG],
        hubs=_select(hubs, ["miami", "houston"]),
        data=partial,
        generated_at=NOW,
        sources=[],
    )
    assert no_filter.rows[0].cells["aggregate_building_loss_rate"].status == CellStatus.UNAVAILABLE
    assert no_filter.context.highest == {"aggregate_building_loss_rate": ["houston"]}


def test_metric_filter_contract_rejects_bad_values():
    with pytest.raises(ValidationError):
        MetricFilter(metric=AGG, op="eq", value=1)
    with pytest.raises(ValidationError):
        MetricFilter(metric=AGG, op="gt", value=float("nan"))


# --------------------------------------------------------------------------- validation and forbidden fields


@pytest.mark.parametrize(
    ("request_kwargs", "message"),
    [
        ({"metric_id": "hazard_frequency", "category": "Winter"}, "never summed across hazards"),
        ({"metric_id": "hazard_frequency"}, "requires a 'hazard'"),
        ({"metric_id": "building_exposure", "category": "Flood"}, "does not take a 'category'"),
        ({"metric_id": "building_expected_annual_loss", "hazard": "IFLD", "category": "Flood"}, "not both"),
        ({"metric_id": "aggregate_building_loss_rate", "hazard": "IFLD"}, "does not take a 'hazard'"),
        ({"metric_id": "risk_score"}, "Unknown metric_id"),
    ],
)
def test_invalid_metric_requests_have_corrective_messages(request_kwargs, message):
    with pytest.raises(metrics.MetricValidationError, match=re.escape(message)):
        metrics.validate(MetricRequest(**request_kwargs))


def test_fema_metrics_reject_a_period():
    class WithPeriod(MetricRequest):  # stands in for M3's MetricRequest.period
        period: dict | None = None

    with pytest.raises(metrics.MetricValidationError, match="release-based"):
        metrics.validate(
            WithPeriod(metric_id="building_loss_rate", hazard="HAIL", period={"relative": "last_n_years"})
        )
    for metric_id in (
        "building_loss_rate",
        "aggregate_building_loss_rate",
        "building_expected_annual_loss",
        "building_exposure",
        "hazard_frequency",
    ):
        assert metrics.REGISTRY[metric_id].release_based


def test_forbidden_fema_fields_are_never_requested():
    fields = FEMA_FIELDS.split(",")
    for forbidden in ("_ALR_NPCTL", "_RISKS", "_RISKR"):
        assert not any(f.endswith(forbidden) for f in fields), forbidden
    assert "ALR_VALB" not in fields and "ALR_NPCTL" not in fields and "RISK_SCORE" not in fields
    text = metrics.catalog_text()
    assert "NPCTL" not in text and "RISKS" not in text and "ALR_VALB" not in text


def test_registry_entries_have_complete_definitions():
    for metric_id, d in metrics.REGISTRY.items():
        info = metrics.describe(metric_id)
        assert info.metric_id == metric_id and info.limitations
        assert all(code in metrics.LIMITATION_TEXT for code in d.limitation_codes)
    info = metrics.describe("hazard_frequency")
    assert info.hazard == "required" and info.hazard_units[HazardCode.TRND] == "events/yr, 1986-2023"
    assert metrics.describe("building_expected_annual_loss").hazard == "optional"
    text = metrics.catalog_text()
    assert "hazard_frequency units: WNTW days/yr (2005-2024)" in text
    assert "Winter = WNTW+CWAV+ISTM" in text


def test_ranking_context_and_summary_without_filters_unchanged(hubs, data):
    m = _rank(AGG, hubs, data)
    assert isinstance(m.context, RankingContext) and m.context.filters == []
    assert engine.summarize(m) == (
        "ranking | aggregate_building_loss_rate | 8 hubs | FEMA NRI December 2025"
        " | hubs houston, miami, st_louis, denver, dallas, chicago, minneapolis, detroit"
        ' | labels aggregate_building_loss_rate = "Building-loss index" ($ per $1M/yr)'
    )


# ------------------------------------------------------- limitation codes follow the evidence (QA-02)

L = LimitationCode
AGGREGATE_ONLY = {L.POTENTIAL_HAZARD_OVERLAP, L.NOT_APPLICABLE_COUNTED_AS_ZERO, L.IFLD_DOMINANT}


@pytest.mark.parametrize(
    ("request_kwargs", "expected", "absent"),
    [
        (  # single hazard with N/A counties: N/A flagged as such, no aggregate caveats, not "incomplete"
            {"metric_id": "building_loss_rate", "hazard": "HRCN"},
            {
                L.BUILDING_INDEX_NOT_DISRUPTION,
                L.RELEASE_BASED_ESTIMATE,
                L.COUNTY_LEVEL_PROXY,
                L.NOT_APPLICABLE_HAZARD,
            },
            AGGREGATE_ONLY | {L.INCOMPLETE_DATA, L.FREQUENCY_BASIS_DIFFERS, L.COUNTY_DOLLAR_SCALE},
        ),
        (  # single hazard everywhere applicable: only the basic FEMA disclosures
            {"metric_id": "building_loss_rate", "hazard": "TRND"},
            {L.BUILDING_INDEX_NOT_DISRUPTION, L.RELEASE_BASED_ESTIMATE, L.COUNTY_LEVEL_PROXY},
            AGGREGATE_ONLY | {L.INCOMPLETE_DATA, L.NOT_APPLICABLE_HAZARD},
        ),
        (  # overall index: aggregate caveats apply
            {"metric_id": "aggregate_building_loss_rate"},
            {
                L.BUILDING_INDEX_NOT_DISRUPTION,
                L.POTENTIAL_HAZARD_OVERLAP,
                L.NOT_APPLICABLE_COUNTED_AS_ZERO,
                L.IFLD_DOMINANT,
            },
            {L.INCOMPLETE_DATA, L.NOT_APPLICABLE_HAZARD},
        ),
        (  # category index without N/A hazards: overlap disclosed, IFLD dominance not (category-specific)
            {"metric_id": "aggregate_building_loss_rate", "category": "Severe Storm"},
            {L.POTENTIAL_HAZARD_OVERLAP},
            {L.NOT_APPLICABLE_COUNTED_AS_ZERO, L.IFLD_DOMINANT, L.NOT_APPLICABLE_HAZARD},
        ),
        (
            {"metric_id": "hazard_frequency", "hazard": "TRND"},
            {L.FREQUENCY_BASIS_DIFFERS, L.RELEASE_BASED_ESTIMATE},
            AGGREGATE_ONLY | {L.BUILDING_INDEX_NOT_DISRUPTION, L.COUNTY_DOLLAR_SCALE},
        ),
        (
            {"metric_id": "building_expected_annual_loss", "hazard": "HRCN"},
            {L.COUNTY_DOLLAR_SCALE, L.NOT_APPLICABLE_HAZARD},
            AGGREGATE_ONLY | {L.BUILDING_INDEX_NOT_DISRUPTION, L.FREQUENCY_BASIS_DIFFERS},
        ),
        (
            {"metric_id": "building_expected_annual_loss", "category": "Flood"},
            {L.COUNTY_DOLLAR_SCALE, L.POTENTIAL_HAZARD_OVERLAP, L.NOT_APPLICABLE_COUNTED_AS_ZERO},
            {L.IFLD_DOMINANT, L.NOT_APPLICABLE_HAZARD},
        ),
        (
            {"metric_id": "building_exposure", "hazard": "CFLD"},
            {L.COUNTY_DOLLAR_SCALE, L.NOT_APPLICABLE_HAZARD},
            AGGREGATE_ONLY | {L.BUILDING_INDEX_NOT_DISRUPTION},
        ),
    ],
)
def test_limitation_codes_per_metric(request_kwargs, expected, absent, hubs, data):
    m = _rank(MetricRequest(**request_kwargs), hubs, data)
    codes = set(m.limitation_codes)
    assert expected <= codes, codes
    assert not (absent & codes), absent & codes


def test_not_applicable_is_not_reported_as_missing_data(hubs, data):
    m = _rank(MetricRequest(metric_id="building_loss_rate", hazard="HRCN"), hubs, data)
    reasons = {e.hub_id: e.reason for e in m.excluded}
    assert set(reasons) == {"denver", "minneapolis"}
    assert all(r.startswith("not applicable") and "not missing data" in r for r in reasons.values())
    assert LimitationCode.INCOMPLETE_DATA not in m.limitation_codes
    partial = SourceData(fema={f: r for f, r in data.fema.items() if f != "12086"})  # Miami record missing
    m2 = _rank(MetricRequest(metric_id="building_loss_rate", hazard="HRCN"), hubs, partial)
    reasons2 = {e.hub_id: e.reason for e in m2.excluded}
    assert reasons2["miami"] == "no comparable value (unavailable)"
    assert {LimitationCode.INCOMPLETE_DATA, LimitationCode.NOT_APPLICABLE_HAZARD} <= set(m2.limitation_codes)
    texts = {c: metrics.LIMITATION_TEXT[c] for c in LimitationCode}
    assert "not missing data" in texts[LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO]
    assert "never treated as 0" in texts[LimitationCode.INCOMPLETE_DATA]


def test_comparison_and_breakdown_limitations_follow_their_metrics(hubs, data):
    single = engine.build_comparison(
        metric_requests=[MetricRequest(metric_id="building_loss_rate", hazard="HRCN")],
        hubs=_select(hubs, ["miami", "houston"]),
        data=data,
        generated_at=NOW,
        sources=[],
    )
    assert not (AGGREGATE_ONLY & set(single.limitation_codes))
    (dallas,) = _select(hubs, ["dallas"])
    breakdown = engine.build_hub_breakdown(hub=dallas, peers=hubs, data=data, generated_at=NOW, sources=[])
    codes = set(breakdown.limitation_codes)
    assert {L.POTENTIAL_HAZARD_OVERLAP, L.NOT_APPLICABLE_COUNTED_AS_ZERO, L.NOT_APPLICABLE_HAZARD} <= codes
    assert L.IFLD_DOMINANT not in codes and L.INCOMPLETE_DATA not in codes
