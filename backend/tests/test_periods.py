"""Period resolution against an injected clock (pure, A7): relative tokens, explicit dates, ERA5
availability from 1940, clipping + disclosure of the ERA5 delay, MAX_WEATHER_YEARS, grouping buckets."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.contracts import GroupBy, PeriodSpec, RelativePeriod
from app.periods import (
    ERA5_START,
    PeriodError,
    group_buckets,
    period_label,
    readable_period,
    resolve_period,
)

CLOCK = date(2026, 12, 2)  # TODAY_OVERRIDE used by the evaluations


def rel(token: str, n: int | None = None) -> PeriodSpec:
    return PeriodSpec(relative=RelativePeriod(token), n=n)


def explicit(start: str, end: str) -> PeriodSpec:
    return PeriodSpec(start=date.fromisoformat(start), end=date.fromisoformat(end))


# --------------------------------------------------------------------------- relative tokens


def test_last_calendar_year_on_eval_clock_is_2025() -> None:
    p = resolve_period(rel("last_calendar_year"), CLOCK)
    assert (p.start, p.end) == (date(2025, 1, 1), date(2025, 12, 31))
    assert p.label == "2025" and p.days == 365 and not p.clipped and p.notes == ()


def test_follow_up_and_2024_is_the_explicit_calendar_year() -> None:
    p = resolve_period(explicit("2024-01-01", "2024-12-31"), CLOCK)
    assert (p.start, p.end, p.label, p.days) == (date(2024, 1, 1), date(2024, 12, 31), "2024", 366)


def test_last_n_years_means_complete_calendar_years() -> None:
    p = resolve_period(rel("last_n_years", 5), CLOCK)  # E16: "the last five years"
    assert (p.start, p.end, p.label) == (date(2021, 1, 1), date(2025, 12, 31), "2021-2025")


def test_year_to_date_ends_yesterday_and_discloses_the_era5_delay() -> None:
    p = resolve_period(rel("year_to_date"), CLOCK)
    assert (p.start, p.end) == (date(2026, 1, 1), date(2026, 12, 1))
    assert p.label == "2026-01-01..2026-12-01"
    assert any("ERA5" in n and "coverage" in n for n in p.notes)


def test_year_to_date_on_new_years_day_is_a_corrective_error() -> None:
    with pytest.raises(PeriodError, match="last_n_days"):
        resolve_period(rel("year_to_date"), date(2026, 1, 1))


def test_last_n_days_ends_yesterday() -> None:
    p = resolve_period(rel("last_n_days", 30), CLOCK)
    assert (p.start, p.end, p.days) == (date(2026, 11, 2), date(2026, 12, 1), 30)
    assert p.notes  # within the ERA5 delay window


def test_period_ending_before_the_settle_window_has_no_delay_note() -> None:
    assert resolve_period(explicit("2026-10-01", "2026-10-31"), CLOCK).notes == ()


# --------------------------------------------------------------------------- availability and limits


def test_1930_is_rejected_with_the_availability_start() -> None:
    with pytest.raises(PeriodError, match="1940-01-01"):
        resolve_period(explicit("1930-01-01", "1930-12-31"), CLOCK)


def test_period_straddling_1940_is_rejected() -> None:
    with pytest.raises(PeriodError, match="1940-01-01"):
        resolve_period(explicit("1935-01-01", "1945-12-31"), CLOCK)


def test_first_available_day_is_accepted() -> None:
    assert resolve_period(explicit("1940-01-01", "1940-12-31"), CLOCK).start == ERA5_START


def test_future_period_is_rejected() -> None:
    with pytest.raises(PeriodError, match="2026-12-01"):
        resolve_period(explicit("2027-01-01", "2027-12-31"), CLOCK)


def test_end_after_latest_day_is_clipped_and_disclosed() -> None:
    p = resolve_period(explicit("2026-01-01", "2026-12-31"), CLOCK)
    assert p.end == date(2026, 12, 1) and p.clipped and p.requested_end == date(2026, 12, 31)
    assert any("clipped" in n for n in p.notes)


def test_max_weather_years_is_enforced() -> None:
    assert resolve_period(rel("last_n_years", 30), CLOCK, max_years=30).label == "1996-2025"
    with pytest.raises(PeriodError, match="30 years"):
        resolve_period(rel("last_n_years", 31), CLOCK, max_years=30)
    with pytest.raises(PeriodError, match="5 years"):
        resolve_period(explicit("2015-01-01", "2025-12-31"), CLOCK, max_years=5)


# --------------------------------------------------------------------------- PeriodSpec structure


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"start": "2024-01-01"},
        {"start": "2024-12-31", "end": "2024-01-01"},
        {"start": "2024-01-01", "end": "2024-12-31", "relative": "last_calendar_year"},
        {"relative": "last_n_years"},
        {"relative": "last_calendar_year", "n": 2},
        {"relative": "last_n_days", "n": 0},
        {"start": "2024-01-01", "end": "2024-12-31", "n": 3},
    ],
)
def test_malformed_period_specs_fail_validation(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        PeriodSpec.model_validate(kwargs)


# --------------------------------------------------------------------------- labels and buckets


def test_labels() -> None:
    assert period_label(date(2025, 1, 1), date(2025, 12, 31)) == "2025"
    assert period_label(date(2021, 1, 1), date(2025, 12, 31)) == "2021-2025"
    assert period_label(date(2025, 3, 1), date(2025, 3, 31)) == "2025-03"
    assert period_label(date(2025, 3, 1), date(2025, 5, 31)) == "2025-03-01..2025-05-31"


def test_d51_readable_period_labels_match_the_ui() -> None:
    """D51: what users read (column labels, CSV, copied text) mirrors frontend/src/display.ts `periodText`;
    the machine token in column keys is unchanged (D35), so existing evidence keys keep working."""
    assert readable_period(date(2025, 1, 1), date(2025, 12, 31)) == "2025"
    assert readable_period(date(2021, 1, 1), date(2025, 12, 31)) == "2021–2025"
    assert readable_period(date(2025, 3, 1), date(2025, 3, 31)) == "Mar 2025"
    assert readable_period(date(2026, 1, 1), date(2026, 12, 1)) == "1 Jan – 1 Dec 2026"
    assert readable_period(date(2025, 12, 15), date(2026, 1, 3)) == "15 Dec 2025 – 3 Jan 2026"
    assert readable_period(date(2026, 3, 4), date(2026, 3, 4)) == "4 Mar 2026"
    assert period_label(date(2026, 1, 1), date(2026, 12, 1)) == "2026-01-01..2026-12-01"  # key token


def test_year_buckets_clip_to_the_period() -> None:
    buckets = group_buckets(date(2024, 7, 1), date(2026, 3, 15), GroupBy.YEAR)
    assert [(b.label, b.start, b.end) for b in buckets] == [
        ("2024", date(2024, 7, 1), date(2024, 12, 31)),
        ("2025", date(2025, 1, 1), date(2025, 12, 31)),
        ("2026", date(2026, 1, 1), date(2026, 3, 15)),
    ]


def test_month_buckets() -> None:
    buckets = group_buckets(date(2024, 11, 15), date(2025, 2, 28), GroupBy.MONTH)
    assert [b.label for b in buckets] == ["Nov 2024", "Dec 2024", "Jan 2025", "Feb 2025"]
    assert buckets[0].start == date(2024, 11, 15) and buckets[1].end == date(2024, 12, 31)
    assert buckets[-1].end == date(2025, 2, 28)


def test_month_grouping_limit() -> None:
    assert len(group_buckets(date(2021, 1, 1), date(2025, 12, 31), GroupBy.MONTH, max_months=60)) == 60
    with pytest.raises(PeriodError, match="60 months"):
        group_buckets(date(2020, 12, 1), date(2025, 12, 31), GroupBy.MONTH, max_months=60)
