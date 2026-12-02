"""M2/M3 integration (deterministic core): FEMA and weather through one engine dispatch, weather filters
(E15), multi-period comparisons, the D34 comparability policy, D33 requested vs effective period, D35 labels,
D31 periods. Weather comes from the recorded Open-Meteo fixtures; FEMA from the recorded NRI fixture."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app import engine
from app.contracts import (
    CellStatus,
    ComparisonContext,
    Coverage,
    DailyWeather,
    LimitationCode,
    MetricFilter,
    MetricRequest,
    PeriodRange,
    PeriodSpec,
    RankingContext,
    RelativePeriod,
    WeatherVariable,
)
from app.engine import SourceData, period_key
from app.hubs import load_registry
from app.periods import PeriodError, resolve_period
from app.sources.fema import normalise
from tests.fema_fixture import attributes_by_fips
from tests.openmeteo_fixture import weather
from tests.test_fema_analytics import CASES

NOW = datetime(2026, 12, 2, tzinfo=UTC)
CLOCK = date(2026, 12, 2)
Y2025 = PeriodRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
Y2024 = PeriodRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
SPEC_2025 = PeriodSpec(start=Y2025.start, end=Y2025.end)
SPEC_2024 = PeriodSpec(start=Y2024.start, end=Y2024.end)
ALL = ["chicago", "dallas", "denver", "detroit", "houston", "miami", "minneapolis", "st_louis"]
REGISTRY = load_registry()
HUBS = [REGISTRY.snapshot(h) for h in ALL]
FEMA = {fips: normalise(a) for fips, a in attributes_by_fips().items()}
WEATHER_2025 = {h: weather(h, Y2025.start, Y2025.end) for h in ALL}
AGG = MetricRequest(metric_id="aggregate_building_loss_rate")


def wreq(metric_id: str, spec: PeriodSpec = SPEC_2025) -> MetricRequest:
    return MetricRequest(metric_id=metric_id, period=spec)


def data(series: dict[str, DailyWeather] | None = None, *specs: tuple[PeriodSpec, PeriodRange]) -> SourceData:
    pairs = specs or ((SPEC_2025, Y2025),)
    periods = {period_key(MetricRequest(metric_id="x", period=s)): r for s, r in pairs}
    return SourceData(fema=FEMA, weather=series if series is not None else WEATHER_2025, periods=periods)


def truncated(series: DailyWeather, keep_days: int) -> DailyWeather:
    """The series with every value after the first `keep_days` days set to null (missing, never 0)."""
    return series.model_copy(
        update={
            "values": {
                v: vals[:keep_days] + [None] * (len(vals) - keep_days) for v, vals in series.values.items()
            }
        }
    )


def rank(metric: MetricRequest, d: SourceData, hubs=HUBS, **kw):
    kw.setdefault("order", "desc")
    kw.setdefault("limit", None)
    return engine.build_ranking(metric=metric, hubs=hubs, data=d, generated_at=NOW, sources=[], **kw)


# --------------------------------------------------------------------------- E15: weather threshold filter


def test_e15_weather_filter_then_fema_ranking_golden():
    expect = CASES["E15"]["expect"]
    flt = MetricFilter(metric=wreq("freezing_days"), op="gt", value=30)
    m = rank(AGG, data(), filters=[flt])
    assert [r.hub_id for r in m.rows] == expect["ordered_hubs"]
    excluded = {e.hub_id: e.reason for e in m.excluded}
    assert excluded == {e["hub_id"]: e["reason"] for e in expect["excluded"]}  # "29 freezing days, not > 30"
    assert [c.key for c in m.columns] == ["aggregate_building_loss_rate", "freezing_days:2025"]
    dallas = next(e for e in m.excluded if e.hub_id == "dallas")
    assert dallas.cells["freezing_days:2025"].value == 29  # the excluded hub's value stays visible
    assert {LimitationCode.MODELLED_WEATHER, LimitationCode.BUILDING_INDEX_NOT_DISRUPTION} <= set(
        m.limitation_codes
    )
    assert m.context.ranked_count == 5
    assert "filters freezing_days 2025-01-01..2025-12-31 gt 30" in engine.summarize(m)


def test_weather_filter_hub_without_data_is_excluded_never_zero():
    series = {h: s for h, s in WEATHER_2025.items() if h != "denver"}
    m = rank(AGG, data(series), filters=[MetricFilter(metric=wreq("freezing_days"), op="gt", value=30)])
    reasons = {e.hub_id: e.reason for e in m.excluded}
    assert reasons["denver"] == "unavailable freezing days, not > 30"
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes


# --------------------------------------------------------------------------- FEMA + weather, multi-period


def test_mixed_fema_and_weather_comparison_and_multiple_periods():
    series = {
        "denver": engine_merge(weather("denver", Y2024.start, Y2024.end), WEATHER_2025["denver"]),
        "dallas": WEATHER_2025["dallas"],
    }
    requests = [
        AGG,
        MetricRequest(metric_id="building_loss_rate", hazard="HAIL"),
        wreq("snowfall_days"),
        wreq("snowfall_days", SPEC_2024),
    ]
    m = engine.build_comparison(
        metric_requests=requests,
        hubs=[REGISTRY.snapshot("denver"), REGISTRY.snapshot("dallas")],
        data=data(series, (SPEC_2025, Y2025), (SPEC_2024, Y2024)),
        generated_at=NOW,
        sources=[],
    )
    keys = [c.key for c in m.columns]
    assert keys == [
        "aggregate_building_loss_rate",
        "building_loss_rate:HAIL",
        "snowfall_days:2025",
        "snowfall_days:2024",
    ]
    labels = {c.key: c.label for c in m.columns}
    assert labels["snowfall_days:2025"] == "Snow days — 2025"  # D35
    denver_row = next(r for r in m.rows if r.hub_id == "denver")
    assert denver_row.cells["snowfall_days:2025"].value == 34
    dallas_row = next(r for r in m.rows if r.hub_id == "dallas")
    assert dallas_row.cells["snowfall_days:2024"].status == CellStatus.UNAVAILABLE  # no 2024 data for Dallas
    assert m.context.highest["aggregate_building_loss_rate"] == ["denver"]
    assert m.context.highest["snowfall_days:2024"] == ["denver"]
    assert {
        LimitationCode.MODELLED_WEATHER,
        LimitationCode.BUILDING_INDEX_NOT_DISRUPTION,
        LimitationCode.INCOMPLETE_DATA,
    } <= set(m.limitation_codes)


def engine_merge(*parts: DailyWeather) -> DailyWeather:
    from app.weather import merge_series

    return merge_series(list(parts))


def test_weather_ranking_through_the_shared_dispatch_matches_m3_builder():
    via_shared = rank(wreq("snowfall_days"), data())
    via_m3 = engine.build_weather_ranking(
        metric=wreq("snowfall_days"),
        period=Y2025,
        hubs=HUBS,
        weather=WEATHER_2025,
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert [(r.hub_id, r.rank) for r in via_shared.rows] == [(r.hub_id, r.rank) for r in via_m3.rows]
    assert [r.hub_id for r in via_shared.rows[:2]] == ["minneapolis", "detroit"]


# --------------------------------------------------------------------------- D34 comparability policy


def test_d34_cumulative_partial_hub_is_not_ranked_but_stays_visible():
    # Denver complete (34 snow days of 365); Minneapolis observed only 100 days: never ranked against it.
    series = {"denver": WEATHER_2025["denver"], "minneapolis": truncated(WEATHER_2025["minneapolis"], 100)}
    hubs = [REGISTRY.snapshot("denver"), REGISTRY.snapshot("minneapolis")]
    m = rank(wreq("snowfall_days"), data(series), hubs=hubs)
    assert [r.hub_id for r in m.rows] == ["denver"] and m.rows[0].rank == 1
    assert m.context.ranked_count == 1
    (ex,) = m.excluded
    assert ex.hub_id == "minneapolis" and ex.reason.startswith("not comparable:")
    assert "from 100 of 365 days" in ex.reason and "365 of 365" in ex.reason
    cell = ex.cells["snowfall_days:2025"]
    assert cell.value is not None and cell.coverage.valid_days == 100  # value + coverage shown, not imputed
    assert {LimitationCode.NOT_COMPARABLE_COVERAGE, LimitationCode.PARTIAL_COVERAGE} <= set(
        m.limitation_codes
    )


def test_d34_equal_partial_coverage_is_comparable():
    # Every hub misses the same last days (like year_to_date with the ERA5 delay): comparable, flagged.
    series = {h: truncated(s, 330) for h, s in WEATHER_2025.items()}
    m = rank(wreq("freezing_days"), data(series))
    assert len(m.rows) == 8 and m.excluded == []
    assert LimitationCode.PARTIAL_COVERAGE in m.limitation_codes
    assert LimitationCode.NOT_COMPARABLE_COVERAGE not in m.limitation_codes
    assert all(r.cells["freezing_days:2025"].coverage.valid_days == 330 for r in m.rows)


def test_d34_normalized_metric_uses_its_minimum_coverage_rule():
    series = {
        "denver": WEATHER_2025["denver"],  # 100 %
        "chicago": truncated(WEATHER_2025["chicago"], 355),  # 97 %: still comparable for a share
        "minneapolis": truncated(WEATHER_2025["minneapolis"], 100),  # 27 %: not comparable
    }
    hubs = [REGISTRY.snapshot(h) for h in series]
    m = rank(wreq("snowfall_percentage"), data(series), hubs=hubs)
    assert {r.hub_id for r in m.rows} == {"denver", "chicago"}
    (ex,) = m.excluded
    assert ex.hub_id == "minneapolis" and "27% coverage" in ex.reason and "at least 95%" in ex.reason
    # The same 355-day hub is NOT comparable for a cumulative count (equal coverage required).
    counts = rank(wreq("snowfall_days"), data(series), hubs=hubs)
    assert {e.hub_id for e in counts.excluded} == {"chicago", "minneapolis"}


def test_d34_filters_and_comparisons_follow_the_policy():
    series = dict(WEATHER_2025)
    series["minneapolis"] = truncated(WEATHER_2025["minneapolis"], 100)
    flt = MetricFilter(metric=wreq("freezing_days"), op="gt", value=30)
    m = rank(AGG, data(series), filters=[flt])
    reason = {e.hub_id: e.reason for e in m.excluded}["minneapolis"]
    assert reason.startswith("not comparable:") and "freezing days" in reason
    cmp = engine.build_comparison(
        metric_requests=[wreq("snowfall_days")], hubs=HUBS, data=data(series), generated_at=NOW, sources=[]
    )
    assert isinstance(cmp.context, ComparisonContext)
    assert cmp.context.not_comparable == {"snowfall_days:2025": ["minneapolis"]}
    assert cmp.context.highest["snowfall_days:2025"] == [
        "detroit"
    ]  # Minneapolis (52 complete) not eligible here
    row = next(r for r in cmp.rows if r.hub_id == "minneapolis")
    assert row.cells["snowfall_days:2025"].value is not None  # shown, just not compared


# --------------------------------------------------------------------------- D61 (D43 revision)
# `snowfall_percentage` (rule "min_coverage", 95 %): a hub is eligible when its coverage is >= 95 % OR every
# compared hub (every hub with a value) has identical observed days (same valid-day count over the same
# period). The exception is all-or-nothing; otherwise the >= 95 % rule applies per hub.

SPEC_30 = PeriodSpec(start=date(2025, 1, 1), end=date(2025, 1, 30))
SPEC_90 = PeriodSpec(start=date(2025, 1, 1), end=date(2025, 3, 31))  # 31 + 28 + 31 days
P30 = PeriodRange(start=date(2025, 1, 1), end=date(2025, 1, 30))
P90 = PeriodRange(start=date(2025, 1, 1), end=date(2025, 3, 31))


def observed(days: dict[str, int]) -> dict[str, DailyWeather]:
    """2025 series where hub h has values only on its first `days[h]` days (later days null, like the ERA5
    delay); the 30- and 90-day periods start on 1 January, so this is the hub's valid-day count."""
    return {h: truncated(WEATHER_2025[h], n) for h, n in days.items()}


def share(spec: PeriodSpec, series: dict[str, DailyWeather], **kw):
    period = P30 if spec == SPEC_30 else P90
    return rank(wreq("snowfall_percentage", spec), data(series, (spec, period)), **kw)


def share_cells(m) -> list:
    key = m.context.sort_column
    return [r.cells[key] for r in m.rows]


@pytest.mark.parametrize(("spec", "valid", "expected"), [(SPEC_30, 24, 30), (SPEC_90, 84, 90)])
def test_d61_equal_observed_days_below_min_coverage_are_ranked_with_coverage_disclosed(spec, valid, expected):
    """All hubs 24/30 (80 %) or 84/90 (93.3 %), the real 2026-12-02 last-30/90-days situation: identical
    observed days for every hub, so the share is ranked; coverage stays on every cell and PARTIAL_COVERAGE
    is disclosed; nothing is imputed."""
    m = share(spec, observed(dict.fromkeys(ALL, valid)))
    assert isinstance(m.context, RankingContext)
    assert m.excluded == [] and m.context.ranked_count == 8 and len(m.rows) == 8
    assert all(r.rank is not None for r in m.rows)
    assert {(c.coverage.valid_days, c.coverage.expected_days) for c in share_cells(m)} == {(valid, expected)}
    assert LimitationCode.PARTIAL_COVERAGE in m.limitation_codes
    assert LimitationCode.NOT_COMPARABLE_COVERAGE not in m.limitation_codes


def test_d61_mixed_coverage_below_min_not_all_identical_so_no_hub_is_ranked():
    """Seven hubs 84/90 (93 %) plus Minneapolis 60/90 (67 %): the compared hubs do NOT all have identical
    observed days, so the equal-days exception does not apply and the >= 95 % rule applies per hub. Every
    hub is below 95 %, so none is ranked; each keeps its value, coverage and own reason."""
    m = share(SPEC_90, observed(dict.fromkeys(ALL, 84) | {"minneapolis": 60}))
    assert m.rows == [] and m.context.ranked_count == 0
    reasons = {e.hub_id: e.reason for e in m.excluded}
    assert set(reasons) == set(ALL)
    assert "from 60 of 90 days" in reasons["minneapolis"] and "67% coverage" in reasons["minneapolis"]
    assert "from 84 of 90 days" in reasons["chicago"] and "93% coverage" in reasons["chicago"]
    assert all(r.startswith("not comparable:") and "at least 95%" in r for r in reasons.values())
    key = m.context.sort_column
    assert all(e.cells[key].value is not None for e in m.excluded)  # shown, not ranked
    assert LimitationCode.NOT_COMPARABLE_COVERAGE in m.limitation_codes


def test_d61_mixed_coverage_hubs_above_min_ranked_and_the_low_hub_excluded_with_its_reason():
    """Seven hubs 88/90 (98 %) plus Minneapolis 60/90 (67 %): not all identical, so the per-hub >= 95 %
    rule applies: the seven are ranked and Minneapolis is excluded with its reason."""
    m = share(SPEC_90, observed(dict.fromkeys(ALL, 88) | {"minneapolis": 60}))
    assert {r.hub_id for r in m.rows} == set(ALL) - {"minneapolis"}
    (ex,) = m.excluded
    assert ex.hub_id == "minneapolis" and "67% coverage" in ex.reason and "at least 95%" in ex.reason


def test_d61_hub_without_any_value_does_not_block_the_equal_days_exception():
    """A hub with no valid day has no value to compare: it is excluded as unavailable (never 0), and the
    hubs that do have a value (all 24/30) still share identical observed days, so they are ranked."""
    series = observed(dict.fromkeys(ALL, 24) | {"miami": 0})
    m = share(SPEC_30, series)
    assert {r.hub_id for r in m.rows} == set(ALL) - {"miami"}
    (ex,) = m.excluded
    assert ex.hub_id == "miami" and ex.reason == "no weather data for the period (unavailable)"


def test_d61_identical_days_means_same_valid_and_expected_days():
    """The exception compares (valid_days, expected_days): the strongest equality the Cell stores (per-day
    validity is not kept on the cell)."""

    def c(valid: int, expected: int) -> engine.Cell:
        return engine.Cell(
            value=10.0, status=CellStatus.VALUE, coverage=Coverage(valid_days=valid, expected_days=expected)
        )

    req = wreq("snowfall_percentage", SPEC_30)
    assert engine.comparability(req, {"a": c(24, 30), "b": c(24, 30)}) == {}
    assert set(engine.comparability(req, {"a": c(24, 30), "b": c(24, 31)})) == {"a", "b"}
    assert set(engine.comparability(req, {"a": c(24, 30), "b": c(30, 30)})) == {"a"}


def test_d61_filters_and_comparisons_follow_the_same_rule():
    equal = data(observed(dict.fromkeys(ALL, 84)), (SPEC_90, P90))
    mixed = data(observed(dict.fromkeys(ALL, 84) | {"minneapolis": 60}), (SPEC_90, P90))
    flt = MetricFilter(metric=wreq("snowfall_percentage", SPEC_90), op="gte", value=0)
    # Filter path: equal observed days -> every hub passes; mixed -> every hub excluded as not comparable.
    assert rank(AGG, equal, filters=[flt]).excluded == []
    mixed_filter = rank(AGG, mixed, filters=[flt])
    assert mixed_filter.rows == []
    assert all(e.reason.startswith("not comparable:") for e in mixed_filter.excluded)

    # Comparison path: the same rule decides `not_comparable` and `highest`.
    def compare(d: SourceData):
        return engine.build_comparison(
            metric_requests=[wreq("snowfall_percentage", SPEC_90)],
            hubs=HUBS,
            data=d,
            generated_at=NOW,
            sources=[],
        )

    eq = compare(equal)
    key = eq.columns[0].key
    assert isinstance(eq.context, ComparisonContext)
    assert eq.context.not_comparable == {} and eq.context.highest[key]
    assert LimitationCode.PARTIAL_COVERAGE in eq.limitation_codes
    mx = compare(mixed)
    assert isinstance(mx.context, ComparisonContext)
    assert mx.context.not_comparable == {key: sorted(ALL)} and key not in mx.context.highest
    assert all(r.cells[key].value is not None for r in mx.rows)  # values still shown


def test_fema_metrics_are_always_comparable():
    assert engine.comparability(AGG, {"a": engine.Cell(value=1.0, status=CellStatus.VALUE)}) == {}


# --------------------------------------------------------------------------- D31, D33, D35


def test_d31_period_tokens():
    def spec(token: str, n: int | None = None) -> PeriodSpec:
        return PeriodSpec(relative=RelativePeriod(token), n=n)

    assert (resolve_period(spec("last_n_years", 5), CLOCK).label) == "2021-2025"  # complete years (default)
    to_date = resolve_period(spec("last_n_years_to_date", 5), CLOCK)
    assert (to_date.start, to_date.end) == (date(2022, 1, 1), date(2026, 12, 1))  # includes the current year
    rolling = resolve_period(spec("last_n_days", 90), CLOCK)
    assert (rolling.start, rolling.end) == (date(2026, 9, 3), date(2026, 12, 1))
    ytd = resolve_period(spec("year_to_date"), CLOCK)
    assert ytd.notes and "never counted as zero" in ytd.notes[-1]  # ERA5 delay disclosed
    with pytest.raises(ValueError):
        PeriodSpec(relative=RelativePeriod.LAST_N_YEARS_TO_DATE)  # needs n


def test_d33_clipped_period_keeps_requested_and_effective_period():
    requested = PeriodSpec(start=date(2026, 1, 1), end=date(2026, 12, 31))
    resolved = resolve_period(requested, CLOCK)
    assert resolved.end == date(2026, 12, 1) and resolved.requested_end == date(2026, 12, 31)
    req = wreq("freezing_days", requested)
    key = period_key(req)
    series = {"denver": truncated(WEATHER_2025["denver"], 330)}
    d = SourceData(
        weather={
            "denver": series["denver"].model_copy(
                update={"dates": [x.replace(year=2026) for x in series["denver"].dates]}
            )
        },
        periods={key: resolved.range},
        requested={key: PeriodRange(start=resolved.start, end=resolved.requested_end)},
    )
    m = rank(req, d, hubs=[REGISTRY.snapshot("denver")])
    col = m.columns[0]
    assert (col.period.start, col.period.end) == (date(2026, 1, 1), date(2026, 12, 1))
    assert col.requested_period.end == date(2026, 12, 31)
    assert {LimitationCode.PERIOD_CLIPPED, LimitationCode.PARTIAL_COVERAGE} <= set(m.limitation_codes)
    cell = m.rows[0].cells[col.key]
    assert (
        cell.coverage.expected_days == 335 and cell.coverage.valid_days < 335
    )  # never presented as complete
    with pytest.raises(PeriodError, match="1940-01-01"):
        resolve_period(PeriodSpec(start=date(1930, 1, 1), end=date(1930, 12, 31)), CLOCK)
    with pytest.raises(PeriodError, match="after the latest available day"):
        resolve_period(PeriodSpec(start=date(2027, 1, 1), end=date(2027, 1, 31)), CLOCK)


def test_d35_keys_are_machine_readable_labels_readable():
    col = engine.column_for(wreq("snowfall_days"), data())
    assert col.key == "snowfall_days:2025" and col.label == "Snow days — 2025"
    assert isinstance(rank(AGG, data()).context, RankingContext)
    assert WeatherVariable.SNOWFALL_SUM in WEATHER_2025["denver"].values
