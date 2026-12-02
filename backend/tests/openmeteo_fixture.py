"""Shared Open-Meteo test data and MockTransport helpers.

Fixtures in `fixtures/openmeteo/` are recorded archive responses (models=era5, hub timezone, 7 variables):
- `era5_<hub>_2025.json`: copies of the Phase 1 research evidence (all 8 hubs, 2025);
- `era5_{houston,miami,st_louis}_2021_2024.json`, `era5_denver_2024.json`: recorded once for M3.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import httpx

from app.contracts import DailyWeather, Hub
from app.hubs import load_registry
from app.sources.openmeteo import ARCHIVE_URL, parse_response

FIXTURES = Path(__file__).parent / "fixtures" / "openmeteo"
HUBS: dict[str, Hub] = {h.hub_id: h for h in load_registry().list_active()}
# (hub_id, start, end) -> fixture file
RECORDED: dict[tuple[str, date, date], str] = {
    **{
        (h, date(2025, 1, 1), date(2025, 12, 31)): f"era5_{h}_2025.json"
        for h in ("chicago", "dallas", "denver", "detroit", "houston", "miami", "minneapolis", "st_louis")
    },
    **{
        (h, date(2021, 1, 1), date(2024, 12, 31)): f"era5_{h}_2021_2024.json"
        for h in ("houston", "miami", "st_louis")
    },
    ("denver", date(2024, 1, 1), date(2024, 12, 31)): "era5_denver_2024.json",
}


def body(hub_id: str, start: date, end: date) -> dict:
    return json.loads((FIXTURES / RECORDED[(hub_id, start, end)]).read_text(encoding="utf-8"))


def weather(hub_id: str, start: date, end: date) -> DailyWeather:
    return parse_response(body(hub_id, start, end), start=start, end=end, timezone=HUBS[hub_id].timezone)


def hub_for(request: httpx.Request) -> str:
    lat, lon = float(request.url.params["latitude"]), float(request.url.params["longitude"])
    return next(h.hub_id for h in HUBS.values() if (h.lat, h.lon) == (lat, lon))


def requested_range(request: httpx.Request) -> tuple[date, date]:
    p = request.url.params
    return date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"])


def synthetic_body(request: httpx.Request, null_from: date | None = None) -> dict:
    """A well-formed response for any range: snowfall 1.0 cm on the 1st of each month, Tmin -1 C on
    Mondays, otherwise 0/5 C; values on or after `null_from` are null (ERA5 delay)."""
    start, end = requested_range(request)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]

    def val(d: date, v: float) -> float | None:
        return None if null_from is not None and d >= null_from else v

    return {
        "latitude": 39.75,
        "longitude": -105.0,
        "elevation": 1599.0,
        "timezone": request.url.params["timezone"],
        "daily_units": {
            "time": "iso8601",
            "snowfall_sum": "cm",
            "temperature_2m_min": "°C",
            "temperature_2m_max": "°C",
            "precipitation_sum": "mm",
            "rain_sum": "mm",
            "wind_speed_10m_max": "km/h",
            "wind_gusts_10m_max": "km/h",
        },
        "daily": {
            "time": [d.isoformat() for d in days],
            "snowfall_sum": [val(d, 1.0 if d.day == 1 else 0.0) for d in days],
            "temperature_2m_min": [val(d, -1.0 if d.weekday() == 0 else 5.0) for d in days],
            "temperature_2m_max": [val(d, 10.0) for d in days],
            "precipitation_sum": [val(d, 2.0) for d in days],
            "rain_sum": [val(d, 1.0) for d in days],
            "wind_speed_10m_max": [val(d, 20.0) for d in days],
            "wind_gusts_10m_max": [val(d, 40.0 + d.month) for d in days],
        },
    }


def openmeteo_handler(
    log: list[httpx.Request] | None = None,
    *,
    fallback: Callable[[httpx.Request], dict] | None = None,
    fail_hubs: set[str] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Serves recorded fixtures by (hub, start, end); unrecorded ranges use `fallback` (else HTTP 400)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        hub_id = hub_for(request)
        if fail_hubs and hub_id in fail_hubs:
            return httpx.Response(503)
        start, end = requested_range(request)
        if (hub_id, start, end) in RECORDED:
            return httpx.Response(200, json=body(hub_id, start, end))
        if fallback is not None:
            return httpx.Response(200, json=fallback(request))
        return httpx.Response(400, json={"error": True, "reason": f"no fixture for {hub_id} {start}..{end}"})

    return handler


def is_openmeteo(request: httpx.Request) -> bool:
    return str(request.url).startswith(ARCHIVE_URL)
