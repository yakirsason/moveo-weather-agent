"""Weather metrics in the registry: golden values from the Phase 1 research (ERA5, 2025, hub timezone),
null handling (coverage, never zero), validation of weather metric requests."""

import csv
from datetime import date
from pathlib import Path

import pytest

from app import metrics
from app.contracts import CellStatus, Dimension, MetricRequest, PeriodSpec, RelativePeriod, WeatherVariable
from tests.openmeteo_fixture import weather

RESULTS = Path(__file__).resolve().parents[2] / "research" / "data-feasibility" / "results"
Y2025 = (date(2025, 1, 1), date(2025, 12, 31))
LAST_YEAR = PeriodSpec(relative=RelativePeriod.LAST_CALENDAR_YEAR)


def research_rows() -> dict[str, dict]:
    with (RESULTS / "hub_weather_2025_summary.csv").open(encoding="utf-8") as f:
        return {r["hub_id"]: r for r in csv.DictReader(f)}


def test_denver_2025_snowfall_golden() -> None:
    w = weather("denver", *Y2025)
    days = metrics.weather_cell("snowfall_days", w, *Y2025)
    pct = metrics.weather_cell("snowfall_percentage", w, *Y2025)
    assert days.value == 34 and days.status == CellStatus.VALUE
    assert pct.value == pytest.approx(34 / 365 * 100, rel=1e-12)  # 9.315... -> 9.32 %
    assert round(pct.value, 2) == 9.32
    assert (pct.coverage.valid_days, pct.coverage.expected_days) == (365, 365)
    assert metrics.weather_cell("total_snowfall", w, *Y2025).value == pytest.approx(58.52, abs=1e-9)


@pytest.mark.parametrize("hub_id", sorted(research_rows()))
def test_all_hubs_2025_match_the_research_summary(hub_id: str) -> None:
    row = research_rows()[hub_id]
    w = weather(hub_id, *Y2025)

    def cell(metric_id: str):
        return metrics.weather_cell(metric_id, w, *Y2025)

    assert cell("snowfall_days").value == int(row["snow_days_gt0"])
    assert cell("freezing_days").value == int(row["freezing_days_tmin_lt_0C"])
    assert round(cell("total_snowfall").value, 1) == float(row["total_snowfall_cm"])
    assert round(cell("total_precipitation").value, 1) == float(row["annual_precipitation_mm"])
    gust = cell("maximum_wind_gust")
    assert gust.value == float(row["max_daily_wind_gust_kmh"])
    assert gust.value_date == date.fromisoformat(row["date_of_max_gust"])
    assert all(cell(m).coverage.valid_days == 365 for m in metrics.WEATHER_SPECS)


def test_minneapolis_follow_up_golden() -> None:  # E06
    pct = metrics.weather_cell("snowfall_percentage", weather("minneapolis", *Y2025), *Y2025)
    assert pct.value == pytest.approx(52 / 365 * 100, rel=1e-12)


def test_real_zero_is_zero_not_missing() -> None:
    cell = metrics.weather_cell("snowfall_days", weather("miami", *Y2025), *Y2025)
    assert cell.status == CellStatus.ZERO and cell.value == 0 and cell.coverage.valid_days == 365


def _with_nulls(n: int):
    w = weather("denver", *Y2025)
    values = dict(w.values)
    values[WeatherVariable.SNOWFALL_SUM] = values[WeatherVariable.SNOWFALL_SUM][:-n] + [None] * n
    return w.model_copy(update={"values": values})


def test_nulls_reduce_coverage_and_are_never_zero() -> None:
    w = _with_nulls(5)  # the ERA5 delay at the end of a period
    days = metrics.weather_cell("snowfall_days", w, *Y2025)
    pct = metrics.weather_cell("snowfall_percentage", w, *Y2025)
    assert (days.coverage.valid_days, days.coverage.expected_days) == (360, 365)
    december_snow = sum(
        1
        for d, v in zip(w.dates, weather("denver", *Y2025).values[WeatherVariable.SNOWFALL_SUM], strict=True)
        if d >= date(2025, 12, 27) and v and v > 0
    )
    assert days.value == 34 - december_snow
    assert pct.value == pytest.approx(days.value / 360 * 100)  # share among VALID days only
    # Other variables are unaffected: coverage is per metric variable.
    assert metrics.weather_cell("freezing_days", w, *Y2025).coverage.valid_days == 365


def test_days_outside_the_series_count_as_missing() -> None:
    w = weather("denver", *Y2025)
    cell = metrics.weather_cell("snowfall_days", w, date(2024, 12, 1), date(2025, 1, 31))
    assert (cell.coverage.valid_days, cell.coverage.expected_days) == (31, 62)


def test_no_valid_day_is_unavailable() -> None:
    w = _with_nulls(365)
    cell = metrics.weather_cell("total_snowfall", w, *Y2025)
    assert cell.status == CellStatus.UNAVAILABLE and cell.value is None
    assert metrics.weather_cell("total_snowfall", None, *Y2025).status == CellStatus.UNAVAILABLE


def test_weather_metrics_are_registered_as_disruption_exposure() -> None:
    for metric_id in metrics.WEATHER_SPECS:
        d = metrics.REGISTRY[metric_id]
        assert d.dimension == Dimension.DISRUPTION_EXPOSURE and not d.release_based
        assert d.source == "Open-Meteo ERA5"
    assert metrics.REGISTRY["snowfall_percentage"].unit == "%"
    assert "period (required)" in metrics.catalog_text()


def test_weather_metric_validation() -> None:
    assert metrics.validate(MetricRequest(metric_id="snowfall_days", period=LAST_YEAR))
    with pytest.raises(metrics.MetricValidationError, match="needs a 'period'"):
        metrics.validate(MetricRequest(metric_id="snowfall_days"))
    with pytest.raises(metrics.MetricValidationError, match="no 'hazard'"):
        metrics.validate(MetricRequest(metric_id="freezing_days", hazard="WNTW", period=LAST_YEAR))
    with pytest.raises(metrics.MetricValidationError, match="takes no 'period'"):
        metrics.validate(MetricRequest(metric_id="aggregate_building_loss_rate", period=LAST_YEAR))


# --------------------------------------------------------------------------- M12 (D73): FEMA vs ERA5 wording


def test_m12_registry_text_separates_fema_long_run_frequency_from_era5_history():
    """FEMA frequencies are long-run averages over each hazard's record period; ERA5 metrics are reanalysis
    history for the requested period. Labels, descriptions and the limitation say which is which; the metric
    ids are unchanged."""
    freq = metrics.REGISTRY["hazard_frequency"]
    assert freq.label == "FEMA annualized frequency"
    assert "long-run" in freq.description and "record period" in freq.description
    assert "not a count for a particular year" in freq.description and "not ERA5" in freq.description
    hail = MetricRequest(metric_id="hazard_frequency", hazard="HAIL")
    assert metrics.column_label(hail) == "FEMA annualized frequency - Hail (1986-2023)"
    limitation = metrics.LIMITATION_TEXT[metrics.LimitationCode.FREQUENCY_BASIS_DIFFERS]
    assert "long-run averages" in limitation and "not ERA5 weather history" in limitation
    for metric_id in metrics.WEATHER_SPECS:
        description = metrics.REGISTRY[metric_id].description
        assert "ERA5 reanalysis history for the requested period" in description, metric_id
        assert "not a FEMA long-run frequency" in description, metric_id
    for metric_id in ("building_loss_rate", "aggregate_building_loss_rate"):
        assert "long-term" in metrics.REGISTRY[metric_id].description
    assert set(metrics.REGISTRY) == {
        "building_loss_rate",
        "aggregate_building_loss_rate",
        "building_expected_annual_loss",
        "building_exposure",
        "hazard_frequency",
        *metrics.WEATHER_SPECS,
    }
