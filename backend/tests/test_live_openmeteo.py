"""Live Open-Meteo archive check (free, no key; 2 requests). Run explicitly:
pytest -m live tests/test_live_openmeteo.py"""

from datetime import date

import pytest

from app import metrics, store
from app.hubs import load_registry
from app.sources import SourceHttp
from app.sources.openmeteo import OpenMeteoClient

CLOCK = date(2026, 12, 2)


@pytest.mark.live
@pytest.mark.anyio
async def test_live_denver_2025_snowfall_and_availability(tmp_path):
    db = tmp_path / "live.db"
    store.init_db(db)
    denver = load_registry().get("denver")
    http = SourceHttp(db)
    client = OpenMeteoClient(http)
    start, end = date(2025, 1, 1), date(2025, 12, 31)
    weather, source = await client.daily(denver.lat, denver.lon, denver.timezone, start, end, today=CLOCK)
    days = metrics.weather_cell("snowfall_days", weather, start, end)
    pct = metrics.weather_cell("snowfall_percentage", weather, start, end)
    assert days.value == 34 and round(pct.value, 2) == 9.32
    assert (pct.coverage.valid_days, pct.coverage.expected_days) == (365, 365)
    assert source.dataset_version == "ERA5" and not source.stale
    availability = await client.check_availability(
        denver.lat, denver.lon, denver.timezone, today=date.today()
    )
    assert availability.available and availability.timezone == "America/Denver"
    assert http.attempts == 2
