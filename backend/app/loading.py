"""Source-data loading shared by the agent's tools and the alert check (D70 prerequisite).

Moved out of `agent.py` without behaviour change so a non-agent caller (`alerts.py`) can load the same
inputs without importing the Pydantic AI layer: weather-period resolution against the clock, and one
consolidated fetch per source (FEMA NRI county records, Open-Meteo year chunks) turned into
`engine.SourceData`. A source failure becomes typed per-hub failures plus a readable warning, never
invented values (docs/architecture.md §5.6).

No `pydantic_ai` here (A1 boundary) and no outbound HTTP of its own: the source clients in `app/sources/`
do the requests.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app import engine, metrics, weather
from app.contracts import HubSnapshot, MetricRequest, PeriodRange, PeriodSpec, SourceErrorCode, SourceRef
from app.hubs import HubRegistry
from app.periods import PeriodError, ResolvedPeriod, resolve_period
from app.sources import Deadline, SourceError
from app.sources.fema import FemaClient
from app.sources.openmeteo import OpenMeteoClient


class SelectionError(ValueError):
    """A request that cannot be loaded as asked (e.g. an unsupported weather period). The message is written
    as a correction: the agent returns it to the model as a `ModelRetry`; the alert check reports it."""


@dataclass(frozen=True)
class Checked:
    """A validated request: resolved hubs and every distinct weather period resolved against the clock."""

    hubs: list[HubSnapshot]
    periods: dict[str, ResolvedPeriod]  # engine.period_key(request) -> resolved period


@dataclass(frozen=True)
class Loaded:
    """Source inputs of one tool call: engine data, source references, readable warnings for the model and
    the trace, and [M5b] which hubs' source requests failed (column source -> hub_id -> code)."""

    data: engine.SourceData
    sources: list[SourceRef]
    warnings: list[str]
    failed: dict[str, dict[str, SourceErrorCode]]


@dataclass(frozen=True)
class SourceClients:
    """What loading needs from its caller: the source clients, the hub registry (timezones for daily
    weather aggregation) and the clock of the request."""

    fema: FemaClient
    weather: OpenMeteoClient | None
    registry: HubRegistry
    today: date


def resolve_weather_period(spec: PeriodSpec | None, today: date, *, max_years: int) -> ResolvedPeriod:
    """[M3] Resolve a weather period against the clock; unsupported periods become corrections."""
    if spec is None:
        raise SelectionError(f"Weather metrics need a 'period'. {metrics.PERIOD_HELP}")
    try:
        return resolve_period(spec, today, max_years=max_years)
    except PeriodError as exc:
        raise SelectionError(str(exc)) from None


def resolve_weather_periods(
    requests: Sequence[MetricRequest], today: date, *, max_years: int
) -> dict[str, ResolvedPeriod]:
    """Every distinct weather period of `requests`, resolved once (in request order)."""
    resolved: dict[str, ResolvedPeriod] = {}
    for request in requests:
        if metrics.is_weather(request.metric_id):
            key = engine.period_key(request)
            if key not in resolved:
                resolved[key] = resolve_weather_period(request.period, today, max_years=max_years)
    return resolved


def weather_targets(registry: HubRegistry, hubs: list[HubSnapshot]) -> list[weather.WeatherTarget]:
    return [weather.WeatherTarget(h, registry.get(h.hub_id).timezone) for h in hubs]


async def load_source_data(
    clients: SourceClients,
    hubs: list[HubSnapshot],
    requests: list[MetricRequest],
    checked: Checked,
    deadline: Deadline | None = None,
) -> Loaded:
    """Fetch what the requested metrics need, per source: one consolidated FEMA request; Open-Meteo year
    chunks per hub for every distinct resolved period (cached). `deadline` is the run's remaining time
    (sources/http.py fails fast past it). A source failure becomes `unavailable` cells marked with the typed
    `SourceErrorCode` (`engine.apply_source_failures`) plus a readable warning, never invented values."""
    needed = {metrics.REGISTRY[r.metric_id].source for r in requests}
    sources: list[SourceRef] = []
    warnings: list[str] = []
    failed: dict[str, dict[str, SourceErrorCode]] = {}
    fema: dict = {}
    series: dict = {}
    if metrics.FEMA_SOURCE in needed:
        try:
            fema, source = await clients.fema.counties((h.county_fips for h in hubs), deadline=deadline)
            sources.append(source)
            missing = [h.name for h in hubs if h.county_fips not in fema]
            if missing:  # FEMA answered without these counties: no data, not a failed request
                warnings.append(f"FEMA NRI returned no record for the county of: {', '.join(missing)}")
        except SourceError as exc:  # whole-source outage: every FEMA cell becomes unavailable
            failed[metrics.FEMA_SOURCE] = {h.hub_id: exc.code for h in hubs}
            warnings.append(
                metrics.source_failure_message(metrics.FEMA_SOURCE, exc.code, [h.name for h in hubs])
            )
    if metrics.WEATHER_SOURCE in needed:
        if clients.weather is None:
            raise RuntimeError("the weather source is not configured")
        used = [checked.periods[engine.period_key(r)] for r in requests if metrics.is_weather(r.metric_id)]
        data = await weather.fetch(
            clients.weather,
            weather_targets(clients.registry, hubs),
            [p.range for p in used],
            today=clients.today,
            deadline=deadline,
        )
        series = data.series
        sources.extend(data.sources)
        if data.failures:
            failed[metrics.WEATHER_SOURCE] = dict(data.failures)
        for period in used:
            warnings.extend(n for n in period.notes if n not in warnings)
        warnings.extend(data.warnings)
    periods = {key: p.range for key, p in checked.periods.items()}
    requested = {
        key: PeriodRange(start=p.start, end=p.requested_end)
        for key, p in checked.periods.items()
        if p.requested_end is not None
    }
    source_data = engine.SourceData(fema=fema, weather=series, periods=periods, requested=requested)
    return Loaded(data=source_data, sources=sources, warnings=warnings, failed=failed)
