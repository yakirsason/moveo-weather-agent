"""Weather matrices from the engine (pure): ranking, multi-period comparison, grouped time series with
descriptive period statistics, coverage and limitation codes."""

from datetime import UTC, date, datetime

import pytest

from app import engine
from app.contracts import (
    CellStatus,
    GroupBy,
    LimitationCode,
    MatrixKind,
    MetricRequest,
    PeriodRange,
    PeriodSpec,
    RelativePeriod,
    WeatherVariable,
)
from app.hubs import load_registry
from app.periods import PeriodError
from tests.openmeteo_fixture import weather

NOW = datetime(2026, 12, 2, tzinfo=UTC)
Y2024 = PeriodRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
Y2025 = PeriodRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
ALL = ["chicago", "dallas", "denver", "detroit", "houston", "miami", "minneapolis", "st_louis"]
REGISTRY = load_registry()


def req(metric_id: str) -> MetricRequest:
    return MetricRequest(metric_id=metric_id, period=PeriodSpec(relative=RelativePeriod.LAST_CALENDAR_YEAR))


def snapshots(ids: list[str]):
    return [REGISTRY.snapshot(h) for h in ids]


def series_2025(ids: list[str]):
    return {h: weather(h, Y2025.start, Y2025.end) for h in ids}


def test_snow_day_ranking_2025_with_ties_and_real_zero() -> None:
    m = engine.build_weather_ranking(
        metric=req("snowfall_days"),
        period=Y2025,
        hubs=snapshots(ALL),
        weather=series_2025(ALL),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    col = m.columns[0]
    assert col.key == "snowfall_days:2025" and col.period == Y2025 and col.dataset_version == "ERA5"
    assert col.label == "Snow days — 2025" and col.unit == "days"  # D35 readable label
    order = [(r.hub_id, r.rank, r.cells[col.key].value) for r in m.rows]
    assert order == [
        ("minneapolis", 1, 52),
        ("detroit", 2, 48),
        ("chicago", 3, 45),
        ("denver", 4, 34),
        ("st_louis", 5, 19),
        ("dallas", 6, 2),
        ("houston", 6, 2),
        ("miami", 8, 0),
    ]
    assert m.rows[-1].cells[col.key].status == CellStatus.ZERO
    assert m.limitation_codes == [LimitationCode.MODELLED_WEATHER]
    assert all(r.cells[col.key].coverage.valid_days == 365 for r in m.rows)


def test_hub_without_weather_is_excluded_with_a_reason_not_ranked_as_zero() -> None:
    hubs = ["dallas", "houston", "miami"]
    data = series_2025(["dallas", "houston"])  # Miami's source failed
    m = engine.build_weather_ranking(
        metric=req("freezing_days"),
        period=Y2025,
        hubs=snapshots(hubs),
        weather=data,
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert [(r.hub_id, r.cells["freezing_days:2025"].value) for r in m.rows] == [
        ("dallas", 29),
        ("houston", 13),
    ]
    assert [e.hub_id for e in m.excluded] == ["miami"] and "unavailable" in m.excluded[0].reason
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes
    assert {h.hub_id for h in m.hub_snapshots} == set(hubs)


def test_ranking_limit_and_ascending_order() -> None:
    m = engine.build_weather_ranking(
        metric=req("maximum_wind_gust"),
        period=Y2025,
        hubs=snapshots(ALL),
        weather=series_2025(ALL),
        order="asc",
        limit=2,
        generated_at=NOW,
        sources=[],
    )
    assert [r.hub_id for r in m.rows] == ["miami", "denver"]  # 58.3, 63.0 km/h
    assert m.rows[0].cells["maximum_wind_gust:2025"].value_date == date(2025, 12, 15)


def test_comparison_with_several_periods_and_metrics() -> None:
    denver = weather("denver", Y2024.start, Y2024.end)
    denver_2025 = weather("denver", Y2025.start, Y2025.end)
    merged = denver.model_copy(
        update={
            "dates": denver.dates + denver_2025.dates,
            "values": {v: denver.values[v] + denver_2025.values[v] for v in WeatherVariable},
        }
    )
    m = engine.build_weather_comparison(
        requests=[
            (req("snowfall_days"), Y2024),
            (req("snowfall_days"), Y2025),
            (req("snowfall_percentage"), Y2025),
            (req("snowfall_days"), Y2025),  # duplicate pair -> merged
        ],
        hubs=snapshots(["denver"]),
        weather={"denver": merged},
        generated_at=NOW,
        sources=[],
    )
    assert m.kind == MatrixKind.COMPARISON
    assert [c.key for c in m.columns] == [
        "snowfall_days:2024",
        "snowfall_days:2025",
        "snowfall_percentage:2025",
    ]
    cells = m.rows[0].cells
    assert (
        cells["snowfall_days:2024"].value == 29 and cells["snowfall_days:2024"].coverage.expected_days == 366
    )
    assert cells["snowfall_days:2025"].value == 34
    assert cells["snowfall_percentage:2025"].value == pytest.approx(34 / 365 * 100)


def test_monthly_time_series_matches_research_snow_days_by_month() -> None:
    m = engine.build_time_series(
        requests=[req("snowfall_days")],
        period=Y2025,
        group_by=GroupBy.MONTH,
        hubs=snapshots(["denver"]),
        weather=series_2025(["denver"]),
        generated_at=NOW,
        sources=[],
    )
    key = "snowfall_days:2025"
    assert m.columns[0].group_by == GroupBy.MONTH
    by_month = [int(r.cells[key].value) for r in m.rows]
    assert by_month == [13, 10, 3, 4, 0, 0, 0, 0, 0, 0, 2, 2]  # research denver_snowfall_2025.json
    assert [r.period_label for r in m.rows][:2] == ["Jan 2025", "Feb 2025"]
    assert m.rows[1].cells[key].coverage.expected_days == 28
    assert LimitationCode.DESCRIPTIVE_NOT_TREND in m.limitation_codes
    stats = m.context.period_stats[0]
    assert (stats.first_label, stats.first, stats.last_label, stats.last) == ("Jan 2025", 13, "Dec 2025", 2)
    assert (stats.change, stats.max, stats.max_label, stats.min, stats.min_label) == (
        -11,
        13,
        "Jan 2025",
        0,
        "May 2025",
    )
    assert stats.periods_with_value == 12


def test_yearly_series_with_partial_last_year_flags_coverage() -> None:
    period = PeriodRange(start=date(2024, 1, 1), end=date(2025, 12, 31))
    d24, d25 = weather("denver", Y2024.start, Y2024.end), weather("denver", Y2025.start, Y2025.end)
    values = {v: d24.values[v] + d25.values[v][:-5] + [None] * 5 for v in WeatherVariable}
    merged = d24.model_copy(update={"dates": d24.dates + d25.dates, "values": values})
    m = engine.build_time_series(
        requests=[req("snowfall_days"), req("freezing_days")],
        period=period,
        group_by=GroupBy.YEAR,
        hubs=snapshots(["denver"]),
        weather={"denver": merged},
        generated_at=NOW,
        sources=[],
    )
    assert [c.key for c in m.columns] == ["snowfall_days:2024-2025", "freezing_days:2024-2025"]
    assert len(m.rows) == 2 and len(m.context.period_stats) == 2
    cov = m.rows[1].cells["snowfall_days:2024-2025"].coverage
    assert (cov.valid_days, cov.expected_days) == (360, 365)
    assert LimitationCode.PARTIAL_COVERAGE in m.limitation_codes
    assert engine.summarize(m).startswith(
        "time_series | snowfall_days:2024-2025, freezing_days:2024-2025 | 1 hubs"
    )
    assert "by year: 2024, 2025" in engine.summarize(m) and "ERA5" in engine.summarize(m)


def test_series_with_missing_hub_keeps_unavailable_rows() -> None:
    m = engine.build_time_series(
        requests=[req("total_snowfall")],
        period=Y2025,
        group_by=GroupBy.YEAR,
        hubs=snapshots(["denver", "miami"]),
        weather=series_2025(["denver"]),
        generated_at=NOW,
        sources=[],
    )
    miami = [r for r in m.rows if r.hub_id == "miami"]
    assert len(miami) == 1 and miami[0].cells["total_snowfall:2025"].status == CellStatus.UNAVAILABLE
    stats = {s.hub_id: s for s in m.context.period_stats}
    assert stats["miami"].periods_with_value == 0 and stats["miami"].change is None
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes


def test_monthly_grouping_over_60_months_is_rejected() -> None:
    with pytest.raises(PeriodError, match="60 months"):
        engine.build_time_series(
            requests=[req("total_snowfall")],
            period=PeriodRange(start=date(2015, 1, 1), end=date(2025, 12, 31)),
            group_by=GroupBy.MONTH,
            hubs=snapshots(["denver"]),
            weather={},
            generated_at=NOW,
            sources=[],
        )


def test_fema_summaries_are_unchanged() -> None:
    m = engine.build_hub_list(hubs=snapshots(ALL), region=None, generated_at=NOW)
    assert engine.summarize(m).startswith("hub_list | hubs | 8 hubs | hubs ")
