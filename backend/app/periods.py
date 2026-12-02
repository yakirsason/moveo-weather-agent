"""Weather period resolution against an injected clock (A7). Pure: no I/O and no `now()` calls.

- Relative tokens: `last_calendar_year`, `year_to_date`, `last_n_years` (the last n COMPLETE calendar
  years, D31 default), `last_n_years_to_date` (n calendar years ending with the current year to date),
  `last_n_days` (the n days ending yesterday). Explicit periods are inclusive ISO dates.
- Availability: ERA5 starts on 1940-01-01. The latest requestable day is yesterday; later ends are
  clipped and disclosed. Days within the ERA5 delay (~5 days) stay in the period: missing values reduce
  coverage and are never treated as zero (D10).
- Limits: `max_years` (MAX_WEATHER_YEARS) per period; `max_months` for monthly grouping.

`PeriodError` messages are written to be returned to the model as corrections (ModelRetry).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from app.contracts import GroupBy, PeriodRange, PeriodSpec, RelativePeriod

ERA5_START = date(1940, 1, 1)
ERA5_SETTLE_DAYS = 7  # days before the clock date that may still be missing or revised (cache rule, §7)


class PeriodError(ValueError):
    """Unsupported or unavailable period; the message is a correction for the model."""


@dataclass(frozen=True)
class ResolvedPeriod:
    start: date
    end: date
    label: str
    requested_end: date | None = None  # set when the end was clipped
    notes: tuple[str, ...] = ()

    @property
    def clipped(self) -> bool:
        return self.requested_end is not None

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def range(self) -> PeriodRange:
        return PeriodRange(start=self.start, end=self.end)


@dataclass(frozen=True)
class Bucket:
    label: str
    start: date
    end: date


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 February
        return d.replace(year=d.year + years, day=28)


def _month_end(year: int, month: int) -> date:
    first_next = date(year + month // 12, month % 12 + 1, 1)
    return first_next - timedelta(days=1)


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def date_range_text(start: date, end: date) -> str:
    """Exact range in words, as the UI writes it (frontend/src/display.ts `dateRange`): '1 Jan – 1 Dec 2026',
    '15 Dec 2025 – 3 Jan 2026', '4 Mar 2026'."""

    def full(d: date) -> str:
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"

    if start == end:
        return full(start)
    if start.year == end.year:
        return f"{start.day} {MONTHS[start.month - 1]} – {full(end)}"
    return f"{full(start)} – {full(end)}"


def readable_period(start: date, end: date) -> str:
    """D51: the period as users read it, identical to the UI (`display.ts` `periodText`): '2025' (one full
    year), '2021–2025' (full years), 'Mar 2025' (one full month), else the exact range in words."""
    if start.month == 1 and start.day == 1 and end.month == 12 and end.day == 31:
        return str(start.year) if start.year == end.year else f"{start.year}–{end.year}"
    if (start.year, start.month) == (end.year, end.month) and start.day == 1:
        if end == _month_end(end.year, end.month):
            return f"{MONTHS[start.month - 1]} {start.year}"
    return date_range_text(start, end)


def period_label(start: date, end: date) -> str:
    """Machine-stable period token for column keys (`<metric_id>:<token>`, D35) and the evidence index:
    '2025' (one full year), '2021-2025' (full years), '2025-03' (one full month), else 'start..end'. Users see
    `readable_period` instead (D51); keys stay unchanged, so existing evidence and components keep working."""
    if start.month == 1 and start.day == 1 and end.month == 12 and end.day == 31:
        return str(start.year) if start.year == end.year else f"{start.year}-{end.year}"
    if (start.year, start.month) == (end.year, end.month) and start.day == 1:
        if end == _month_end(end.year, end.month):
            return f"{start.year}-{start.month:02d}"
    return f"{start.isoformat()}..{end.isoformat()}"


def latest_available_day(today: date) -> date:
    return today - timedelta(days=1)


def resolve_period(spec: PeriodSpec, today: date, *, max_years: int = 30) -> ResolvedPeriod:
    """Resolve a `PeriodSpec` to concrete inclusive dates, validating availability and size."""
    latest = latest_available_day(today)
    requested_end: date | None = None
    if spec.relative is None:
        assert spec.start is not None and spec.end is not None  # guaranteed by PeriodSpec
        start, end = spec.start, spec.end
        if start > latest:
            raise PeriodError(
                f"The period starts on {start.isoformat()}, after the latest available day "
                f"({latest.isoformat()}). Historical weather covers 1940-01-01 to yesterday."
            )
        if end > latest:
            requested_end, end = end, latest
    elif spec.relative == RelativePeriod.LAST_CALENDAR_YEAR:
        start, end = date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    elif spec.relative == RelativePeriod.YEAR_TO_DATE:
        start, end = date(today.year, 1, 1), latest
        if end < start:
            raise PeriodError(
                "No day of the current year is available yet; use last_n_days or last_calendar_year."
            )
    elif spec.relative == RelativePeriod.LAST_N_YEARS:
        assert spec.n is not None
        start, end = date(today.year - spec.n, 1, 1), date(today.year - 1, 12, 31)
    elif spec.relative == RelativePeriod.LAST_N_YEARS_TO_DATE:  # D31: includes the current year so far
        assert spec.n is not None
        start, end = date(today.year - spec.n + 1, 1, 1), latest
    else:  # LAST_N_DAYS
        assert spec.n is not None
        start, end = today - timedelta(days=spec.n), latest

    if start < ERA5_START:
        raise PeriodError(
            f"Historical weather (ERA5) is available from 1940-01-01 only; the requested period starts on "
            f"{start.isoformat()}. Ask for a period starting on or after 1940-01-01, or explain that "
            f"earlier data is not available."
        )
    if end >= add_years(start, max_years):
        raise PeriodError(
            f"The period {start.isoformat()}..{end.isoformat()} is longer than the maximum of {max_years} "
            f"years per request; use a shorter period."
        )

    notes: list[str] = []
    if requested_end is not None:
        notes.append(
            f"The requested end {requested_end.isoformat()} is after the latest available day; the period "
            f"was clipped to end on {end.isoformat()}."
        )
    if end > today - timedelta(days=ERA5_SETTLE_DAYS):
        notes.append(
            "ERA5 data for roughly the last 5 days before "
            f"{today.isoformat()} may not be available yet; missing days reduce coverage and are never "
            "counted as zero."
        )
    return ResolvedPeriod(
        start=start,
        end=end,
        label=period_label(start, end),
        requested_end=requested_end,
        notes=tuple(notes),
    )


def group_buckets(start: date, end: date, group_by: GroupBy, *, max_months: int = 60) -> list[Bucket]:
    """Calendar buckets (years or months) covering start..end, clipped to the period."""
    buckets: list[Bucket] = []
    if group_by == GroupBy.YEAR:
        for year in range(start.year, end.year + 1):
            buckets.append(Bucket(str(year), max(start, date(year, 1, 1)), min(end, date(year, 12, 31))))
        return buckets
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if months > max_months:
        raise PeriodError(
            f"Monthly grouping covers {months} months; the maximum is {max_months} months. Use "
            f"group_by='year' or a shorter period."
        )
    year, month = start.year, start.month
    for _ in range(months):
        buckets.append(
            Bucket(
                f"{MONTHS[month - 1]} {year}",  # D51: readable bucket label (row period_label, chart axis)
                max(start, date(year, month, 1)),
                min(end, _month_end(year, month)),
            )
        )
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return buckets
