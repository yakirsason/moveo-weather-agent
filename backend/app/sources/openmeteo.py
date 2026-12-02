"""Open-Meteo historical weather (archive API, ERA5): explicit model, hub timezone, the 7 daily variables
with explicit units, strict response validation, and a calendar-year chunk cache (C6).

Cache policy (docs/architecture.md §7): one request per hub for the missing contiguous range of calendar
years, split into one `source_cache` row per location x model x year. A chunk is stored PERMANENTLY
(`fresh_until` = NULL) only when it is complete: every day of the year lies before `today - 7 days` AND
every variable is non-null on every day. Any other chunk (current year, recent days, nulls) gets
`fresh_until` = the next day and is re-fetched after that; it is never promoted to permanent by age alone.
On an outage, an expired chunk is served and the source is flagged `stale`.

Nulls are preserved as `None` (they reduce coverage downstream and are never 0, D10).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from app import store
from app.contracts import (
    CacheOutcome,
    DailyWeather,
    SourceErrorCode,
    SourceRef,
    WeatherAvailability,
    WeatherVariable,
)
from app.sources.http import Deadline, SourceError, SourceHttp

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPENMETEO_DOCS_URL = "https://open-meteo.com/en/docs/historical-weather-api"
OPENMETEO_SOURCE_NAME = "Open-Meteo Historical Weather API (ERA5 reanalysis)"
OPENMETEO_ATTRIBUTION = (
    "Weather data by Open-Meteo.com (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change "
    "Service. Values are modelled for the hub's grid cell, not station measurements."
)
MODEL = "era5"
OPENMETEO_CACHE_SOURCE = "openmeteo_archive"
SETTLE_DAYS = 7  # cache completeness rule: every day of a permanent chunk is before today - 7 days
AVAILABILITY_WINDOW = (14, 8)  # check_availability: days before today (start, end), all settled
VARIABLES = tuple(WeatherVariable)
EXPECTED_UNITS: dict[WeatherVariable, str] = {
    WeatherVariable.SNOWFALL_SUM: "cm",
    WeatherVariable.TEMPERATURE_2M_MIN: "°C",
    WeatherVariable.TEMPERATURE_2M_MAX: "°C",
    WeatherVariable.PRECIPITATION_SUM: "mm",
    WeatherVariable.RAIN_SUM: "mm",
    WeatherVariable.WIND_SPEED_10M_MAX: "km/h",
    WeatherVariable.WIND_GUSTS_10M_MAX: "km/h",
}
_UNIT_PARAMS = {
    "temperature_unit": "celsius",
    "wind_speed_unit": "kmh",
    "precipitation_unit": "mm",
    "timeformat": "iso8601",
}


def request_params(lat: float, lon: float, timezone: str, start: date, end: date) -> dict[str, str]:
    """Always explicit: model, timezone (omitting it silently means GMT), variables and units."""
    return {
        "latitude": f"{lat}",
        "longitude": f"{lon}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ",".join(v.value for v in VARIABLES),
        "models": MODEL,
        "timezone": timezone,
        **_UNIT_PARAMS,
    }


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SourceError(f"Open-Meteo returned a non-numeric daily value: {value!r}")
    return float(value)


def parse_response(body: dict[str, Any], *, start: date, end: date, timezone: str) -> DailyWeather:
    """Validate an archive response: error flag, timezone, units, exact date sequence, aligned arrays."""
    if body.get("error"):
        raise SourceError(f"Open-Meteo error: {body.get('reason')}")
    if body.get("timezone") != timezone:
        raise SourceError(f"Open-Meteo returned timezone {body.get('timezone')!r}, expected {timezone!r}")
    daily, units = body.get("daily"), body.get("daily_units")
    if not isinstance(daily, dict) or not isinstance(units, dict):
        raise SourceError("Open-Meteo response has no 'daily' data")
    for variable, unit in EXPECTED_UNITS.items():
        if units.get(variable.value) != unit:
            raise SourceError(
                f"Open-Meteo unit for {variable.value} is {units.get(variable.value)!r}, expected {unit!r}"
            )
    raw_dates = daily.get("time")
    if not isinstance(raw_dates, list):
        raise SourceError("Open-Meteo response has no daily 'time' list")
    try:
        dates = [date.fromisoformat(d) for d in raw_dates]
    except (TypeError, ValueError):
        raise SourceError("Open-Meteo returned an invalid date") from None
    if dates != _days(start, end):
        raise SourceError(
            f"Open-Meteo dates do not match {start.isoformat()}..{end.isoformat()} (got {len(dates)} dates)"
        )
    values: dict[WeatherVariable, list[float | None]] = {}
    for variable in VARIABLES:
        series = daily.get(variable.value)
        if not isinstance(series, list) or len(series) != len(dates):
            raise SourceError(f"Open-Meteo series {variable.value} is missing or not aligned with dates")
        values[variable] = [_number(v) for v in series]
    return DailyWeather(
        grid_lat=float(body["latitude"]),
        grid_lon=float(body["longitude"]),
        elevation_m=_number(body.get("elevation")),
        timezone=timezone,
        model=MODEL,
        dates=dates,
        values=values,
    )


def slice_weather(weather: DailyWeather, start: date, end: date) -> DailyWeather:
    idx = [i for i, d in enumerate(weather.dates) if start <= d <= end]
    lo, hi = (idx[0], idx[-1] + 1) if idx else (0, 0)
    return weather.model_copy(
        update={
            "dates": weather.dates[lo:hi],
            "values": {v: s[lo:hi] for v, s in weather.values.items()},
        }
    )


def concat_weather(chunks: list[DailyWeather]) -> DailyWeather:
    first = chunks[0]
    return first.model_copy(
        update={
            "dates": [d for c in chunks for d in c.dates],
            "values": {v: [x for c in chunks for x in c.values[v]] for v in VARIABLES},
        }
    )


def chunk_is_complete(chunk: DailyWeather, year: int, today: date) -> bool:
    """The §7 completeness rule for a calendar-year chunk."""
    if date(year, 12, 31) >= today - timedelta(days=SETTLE_DAYS):
        return False
    if chunk.dates != _days(date(year, 1, 1), date(year, 12, 31)):
        return False
    return all(v is not None for series in chunk.values.values() for v in series)


def _runs(years: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for y in years:
        if runs and runs[-1][-1] == y - 1:
            runs[-1].append(y)
        else:
            runs.append([y])
    return runs


class OpenMeteoClient:
    def __init__(self, http: SourceHttp) -> None:
        self._http = http

    @staticmethod
    def cache_key(lat: float, lon: float, timezone: str, year: int) -> str:
        return f"openmeteo:{MODEL}:{lat:.4f}:{lon:.4f}:{timezone}:{year}"

    async def daily(
        self,
        lat: float,
        lon: float,
        timezone: str,
        start: date,
        end: date,
        *,
        today: date,
        deadline: Deadline | None = None,
    ) -> tuple[DailyWeather, SourceRef]:
        """Daily ERA5 series for start..end (inclusive) at one location, served from year chunks.

        Raises SourceError when a needed year can be neither fetched nor served from a stale chunk.
        `deadline` (the run's remaining time) bounds the requests and their retries (sources/http.py)."""
        if end < start:
            raise ValueError("end before start")
        years = list(range(start.year, end.year + 1))
        chunks: dict[int, DailyWeather] = {}
        stale_rows: dict[int, Any] = {}
        accessed: list[str] = []
        for year in years:
            key = self.cache_key(lat, lon, timezone, year)
            row = await self._http.cache_get(key)
            if row is None:
                self._http.record_cache(OPENMETEO_CACHE_SOURCE, key, CacheOutcome.MISS)
                continue
            if row["fresh_until"] is None or row["fresh_until"] > today.isoformat():
                self._http.record_cache(OPENMETEO_CACHE_SOURCE, key, CacheOutcome.HIT)
                chunks[year] = DailyWeather.model_validate_json(row["payload_json"])
                accessed.append(row["fetched_at"])
            else:
                self._http.record_cache(OPENMETEO_CACHE_SOURCE, key, CacheOutcome.EXPIRED)
                stale_rows[year] = row
        stale = False
        for run in _runs([y for y in years if y not in chunks]):
            fetch_start = date(run[0], 1, 1)
            fetch_end = min(date(run[-1], 12, 31), today - timedelta(days=1))
            if fetch_end < fetch_start:
                raise SourceError(
                    f"no ERA5 day of {run[0]} is available yet", code=SourceErrorCode.UNAVAILABLE
                )
            try:
                fresh = await self._http.dedupe(
                    f"openmeteo:{lat}:{lon}:{timezone}:{fetch_start}:{fetch_end}",
                    lambda s=fetch_start, e=fetch_end: self._fetch(lat, lon, timezone, s, e, deadline),
                )
            except SourceError:
                if not all(y in stale_rows for y in run):
                    raise
                for y in run:  # outage: serve the expired chunks, flagged stale
                    self._http.record_cache(
                        OPENMETEO_CACHE_SOURCE,
                        self.cache_key(lat, lon, timezone, y),
                        CacheOutcome.STALE_SERVED,
                    )
                    chunks[y] = DailyWeather.model_validate_json(stale_rows[y]["payload_json"])
                    accessed.append(stale_rows[y]["fetched_at"])
                stale = True
                continue
            accessed.append(store.now_iso())
            for y in run:
                chunk = slice_weather(fresh, date(y, 1, 1), date(y, 12, 31))
                chunks[y] = chunk
                complete = chunk_is_complete(chunk, y, today)
                await self._http.cache_put(
                    key=self.cache_key(lat, lon, timezone, y),
                    source=OPENMETEO_CACHE_SOURCE,
                    request_json=json.dumps(
                        {
                            "lat": lat,
                            "lon": lon,
                            "timezone": timezone,
                            "model": MODEL,
                            "year": y,
                            "variables": [v.value for v in VARIABLES],
                        }
                    ),
                    payload_json=chunk.model_dump_json(),
                    dataset_version=MODEL.upper(),
                    fresh_until=None if complete else (today + timedelta(days=1)).isoformat(),
                )
        weather = slice_weather(concat_weather([chunks[y] for y in years]), start, end)
        source = SourceRef(
            name=OPENMETEO_SOURCE_NAME,
            dataset_version=MODEL.upper(),
            url=OPENMETEO_DOCS_URL,
            accessed_at=datetime.fromisoformat(max(accessed)) if accessed else None,
            attribution_text=OPENMETEO_ATTRIBUTION,
            stale=stale,
        )
        return weather, source

    async def _fetch(
        self,
        lat: float,
        lon: float,
        timezone: str,
        start: date,
        end: date,
        deadline: Deadline | None = None,
    ) -> DailyWeather:
        body = await self._http.get_json(
            ARCHIVE_URL,
            request_params(lat, lon, timezone, start, end),
            deadline=deadline,
            source=OPENMETEO_CACHE_SOURCE,
        )
        return parse_response(body, start=start, end=end, timezone=timezone)

    async def check_availability(
        self, lat: float, lon: float, timezone: str, *, today: date, deadline: Deadline | None = None
    ) -> WeatherAvailability:
        """Probe ERA5 for a location (hub onboarding, M7): one uncached request for a settled 7-day window.

        `available` is True when every variable has a value on every day. Raises SourceError when the
        request fails (outage, or HTTP 400 for e.g. an invalid timezone)."""
        start = today - timedelta(days=AVAILABILITY_WINDOW[0])
        end = today - timedelta(days=AVAILABILITY_WINDOW[1])
        weather = await self._fetch(lat, lon, timezone, start, end, deadline)
        expected = len(weather.dates)
        valid = sum(1 for i in range(expected) if all(s[i] is not None for s in weather.values.values()))
        return WeatherAvailability(
            available=valid == expected and expected > 0,
            grid_lat=weather.grid_lat,
            grid_lon=weather.grid_lon,
            elevation_m=weather.elevation_m,
            timezone=weather.timezone,
            checked_start=start,
            checked_end=end,
            valid_days=valid,
            expected_days=expected,
            reason=None
            if valid == expected
            else f"{expected - valid} of {expected} days have missing values",
        )
