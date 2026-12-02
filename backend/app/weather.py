"""Historical-weather orchestration (no LLM): hubs + resolved periods -> cached Open-Meteo fetch -> engine.

Keeps the agent's tool wrappers thin: `agent.py` validates the request, resolves the period with the
clock (`periods.resolve_period`) and calls one function here, which returns a typed `Matrix` plus warnings
for the model (clipping, ERA5-delay disclosure, per-hub source failures). A source failure for one hub makes
that hub's cells `unavailable`; the rest of the result stays valid (docs/architecture.md §5.6).
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from app import engine, metrics
from app.contracts import (
    DailyWeather,
    GroupBy,
    HubSnapshot,
    Matrix,
    MetricRequest,
    PeriodRange,
    SourceErrorCode,
    SourceRef,
)
from app.periods import ResolvedPeriod
from app.sources.http import Deadline, SourceError
from app.sources.openmeteo import OpenMeteoClient


@dataclass(frozen=True)
class WeatherTarget:
    """A hub to fetch weather for: its immutable snapshot plus the timezone used for daily aggregation."""

    hub: HubSnapshot
    timezone: str


@dataclass
class WeatherData:
    series: dict[str, DailyWeather] = field(default_factory=dict)  # hub_id -> daily series
    sources: list[SourceRef] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    failures: dict[str, SourceErrorCode] = field(default_factory=dict)  # [M5b] hub_id -> why its fetch failed


def merge_series(parts: list[DailyWeather]) -> DailyWeather:
    """Union of several (possibly overlapping or disjoint) daily series of one location."""
    first = parts[0]
    if len(parts) == 1:
        return first
    by_day: dict[date, tuple[DailyWeather, int]] = {}
    for part in parts:
        for i, d in enumerate(part.dates):
            by_day.setdefault(d, (part, i))
    days = sorted(by_day)
    return first.model_copy(
        update={
            "dates": days,
            "values": {v: [by_day[d][0].values[v][by_day[d][1]] for d in days] for v in first.values},
        }
    )


def _combined_source(sources: list[SourceRef]) -> list[SourceRef]:
    if not sources:
        return []
    accessed = [s.accessed_at for s in sources if s.accessed_at is not None]
    return [
        sources[0].model_copy(
            update={
                "accessed_at": max(accessed) if accessed else None,
                "stale": any(s.stale for s in sources),
            }
        )
    ]


async def fetch(
    client: OpenMeteoClient,
    targets: Sequence[WeatherTarget],
    ranges: Sequence[PeriodRange],
    *,
    today: date,
    deadline: Deadline | None = None,
) -> WeatherData:
    """Fetch every distinct period for every hub (concurrently across hubs; the shared HTTP client bounds
    concurrency). Year chunks are cached, so overlapping periods reuse data. `deadline` (the run's remaining
    time) bounds every request and retry. A hub whose fetch fails is recorded in `failures` with its typed
    code and a readable warning; the other hubs are unaffected."""
    distinct = sorted({(r.start, r.end) for r in ranges})

    async def one(
        target: WeatherTarget,
    ) -> tuple[str, DailyWeather | None, list[SourceRef], SourceErrorCode | None]:
        parts: list[DailyWeather] = []
        refs: list[SourceRef] = []
        try:
            for start, end in distinct:
                weather, ref = await client.daily(
                    target.hub.lat,
                    target.hub.lon,
                    target.timezone,
                    start,
                    end,
                    today=today,
                    deadline=deadline,
                )
                parts.append(weather)
                refs.append(ref)
        except SourceError as exc:
            return target.hub.hub_id, None, refs, exc.code
        return target.hub.hub_id, merge_series(parts), refs, None

    data = WeatherData()
    all_refs: list[SourceRef] = []
    names = {t.hub.hub_id: t.hub.name for t in targets}
    for hub_id, series, refs, code in await asyncio.gather(*(one(t) for t in targets)):
        all_refs.extend(refs)
        if series is not None:
            data.series[hub_id] = series
        if code is not None:
            data.failures[hub_id] = code
    by_code: dict[SourceErrorCode, list[str]] = {}
    for hub_id, code in data.failures.items():
        by_code.setdefault(code, []).append(names[hub_id])
    data.warnings.extend(
        metrics.source_failure_message(metrics.WEATHER_SOURCE, code, hubs) for code, hubs in by_code.items()
    )
    data.sources = _combined_source(all_refs)
    if any(s.stale for s in data.sources):
        data.warnings.append("Open-Meteo was unreachable; cached weather data (possibly outdated) was used.")
    return data


def _period_warnings(resolved: Sequence[ResolvedPeriod]) -> list[str]:
    notes: list[str] = []
    for p in resolved:
        notes.extend(n for n in p.notes if n not in notes)
    return notes


async def ranking(
    client: OpenMeteoClient,
    *,
    metric: MetricRequest,
    period: ResolvedPeriod,
    targets: Sequence[WeatherTarget],
    order: engine.Order,
    limit: int | None,
    today: date,
) -> tuple[Matrix, list[str]]:
    data = await fetch(client, targets, [period.range], today=today)
    matrix = engine.build_weather_ranking(
        metric=metric,
        period=period.range,
        hubs=[t.hub for t in targets],
        weather=data.series,
        order=order,
        limit=limit,
        generated_at=datetime.now(UTC),
        sources=data.sources,
    )
    return matrix, _period_warnings([period]) + data.warnings


async def comparison(
    client: OpenMeteoClient,
    *,
    requests: Sequence[tuple[MetricRequest, ResolvedPeriod]],
    targets: Sequence[WeatherTarget],
    today: date,
) -> tuple[Matrix, list[str]]:
    """Several weather metrics and/or several periods per comparison (one row per hub)."""
    data = await fetch(client, targets, [p.range for _, p in requests], today=today)
    matrix = engine.build_weather_comparison(
        requests=[(m, p.range) for m, p in requests],
        hubs=[t.hub for t in targets],
        weather=data.series,
        generated_at=datetime.now(UTC),
        sources=data.sources,
    )
    return matrix, _period_warnings([p for _, p in requests]) + data.warnings


async def time_series(
    client: OpenMeteoClient,
    *,
    requests: Sequence[MetricRequest],
    period: ResolvedPeriod,
    group_by: GroupBy,
    targets: Sequence[WeatherTarget],
    today: date,
    max_months: int = 60,
) -> tuple[Matrix, list[str]]:
    """Grouped history (year or month) for line charts, with descriptive period statistics."""
    data = await fetch(client, targets, [period.range], today=today)
    matrix = engine.build_time_series(
        requests=list(requests),
        period=period.range,
        group_by=group_by,
        hubs=[t.hub for t in targets],
        weather=data.series,
        generated_at=datetime.now(UTC),
        sources=data.sources,
        max_months=max_months,
    )
    return matrix, _period_warnings([period]) + data.warnings
