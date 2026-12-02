"""Open-Meteo archive client with httpx.MockTransport (no network): explicit request parameters, strict
response validation, the calendar-year chunk cache and its completeness rule (§7), stale-on-outage,
and the availability probe used by hub onboarding."""

from datetime import date, timedelta

import httpx
import pytest

from app import store
from app.contracts import GroupBy, HubSnapshot, MetricRequest, PeriodSpec, RelativePeriod, WeatherVariable
from app.hubs import load_registry
from app.periods import resolve_period
from app.sources import SourceError, SourceHttp
from app.sources.openmeteo import (
    OPENMETEO_ATTRIBUTION,
    OpenMeteoClient,
    chunk_is_complete,
)
from app.weather import WeatherTarget, time_series
from tests.openmeteo_fixture import (
    HUBS,
    openmeteo_handler,
    requested_range,
    synthetic_body,
    weather,
)

pytestmark = pytest.mark.anyio
CLOCK = date(2026, 12, 2)
Y2025 = (date(2025, 1, 1), date(2025, 12, 31))


async def _no_sleep(_: float) -> None:
    return None


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app.db"
    store.init_db(path)
    return path


def make_client(db, handler) -> OpenMeteoClient:
    http = SourceHttp(db, timeout_s=1, max_retries=2, transport=httpx.MockTransport(handler), sleep=_no_sleep)
    return OpenMeteoClient(http)


async def fetch(client: OpenMeteoClient, hub_id: str, start: date, end: date, today: date = CLOCK):
    h = HUBS[hub_id]
    return await client.daily(h.lat, h.lon, h.timezone, start, end, today=today)


def cache_row(db, hub_id: str, year: int):
    h = HUBS[hub_id]
    return store.cache_get(db, OpenMeteoClient.cache_key(h.lat, h.lon, h.timezone, year))


# --------------------------------------------------------------------------- request and response


async def test_request_is_explicit_and_complete_year_is_cached_permanently(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(db, openmeteo_handler(log))
    w, source = await fetch(client, "denver", *Y2025)
    assert len(log) == 1
    params = log[0].url.params
    assert params["models"] == "era5" and params["timezone"] == "America/Denver"
    assert params["daily"].split(",") == [v.value for v in WeatherVariable]
    assert (params["start_date"], params["end_date"]) == ("2025-01-01", "2025-12-31")
    assert params["temperature_unit"] == "celsius" and params["wind_speed_unit"] == "kmh"
    assert params["precipitation_unit"] == "mm"
    assert len(w.dates) == 365 and (w.grid_lat, w.grid_lon) == (39.75, -105.0)
    assert source.dataset_version == "ERA5" and source.attribution_text == OPENMETEO_ATTRIBUTION
    assert not source.stale and source.accessed_at is not None
    row = cache_row(db, "denver", 2025)
    assert row is not None and row["fresh_until"] is None  # complete and settled -> permanent
    await fetch(client, "denver", *Y2025)
    assert len(log) == 1  # served from the year chunk


async def test_sub_year_period_fetches_and_caches_the_whole_year(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(db, openmeteo_handler(log))
    w, _ = await fetch(client, "denver", date(2025, 3, 1), date(2025, 5, 31))
    assert len(w.dates) == 92 and w.dates[0] == date(2025, 3, 1)
    assert requested_range(log[0]) == Y2025
    await fetch(client, "denver", date(2025, 11, 1), date(2025, 11, 30))
    assert len(log) == 1


async def test_five_year_series_for_three_hubs_reuses_the_cached_2025_chunk(db) -> None:
    """M3 acceptance: 2025 first (E03-style), then 2021-2025 (E16): only 2021-2024 is requested."""
    log: list[httpx.Request] = []
    client = make_client(db, openmeteo_handler(log))
    hubs = ["houston", "miami", "st_louis"]
    for h in hubs:
        await fetch(client, h, *Y2025)
    assert len(log) == 3
    log.clear()

    period = resolve_period(_last_n_years(5), CLOCK)
    targets = [WeatherTarget(_snapshot(h), HUBS[h].timezone) for h in hubs]
    matrix, warnings = await time_series(
        client,
        requests=[_req("total_snowfall"), _req("snowfall_days")],
        period=period,
        group_by=GroupBy.YEAR,
        targets=targets,
        today=CLOCK,
    )
    assert len(log) == 3  # one request per hub for the missing contiguous range
    assert {requested_range(r) for r in log} == {(date(2021, 1, 1), date(2024, 12, 31))}
    assert all(cache_row(db, h, y)["fresh_until"] is None for h in hubs for y in range(2021, 2026))
    assert len(matrix.rows) == 15 and matrix.context.period_labels == ["2021", "2022", "2023", "2024", "2025"]
    assert warnings == []
    st_louis_2025 = next(r for r in matrix.rows if r.hub_id == "st_louis" and r.period_label == "2025")
    assert st_louis_2025.cells["snowfall_days:2021-2025"].value == 19  # research golden
    log.clear()
    await time_series(
        client,
        requests=[_req("total_snowfall")],
        period=period,
        group_by=GroupBy.YEAR,
        targets=targets,
        today=CLOCK,
    )
    assert log == []  # fully cached now


# --------------------------------------------------------------------------- completeness rule


async def test_chunk_with_a_null_day_is_not_permanent_and_is_refetched_next_day(db) -> None:
    log: list[httpx.Request] = []
    nulls = {"on": True}

    def body(req: httpx.Request) -> dict:
        b = synthetic_body(req)
        if nulls["on"]:
            b["daily"]["rain_sum"][100] = None  # one null value in one variable
        return b

    client = make_client(db, openmeteo_handler(log, fallback=body))
    span = (date(2019, 1, 1), date(2019, 12, 31))
    w, _ = await fetch(client, "denver", *span)
    assert w.values[WeatherVariable.RAIN_SUM][100] is None  # preserved as missing, never 0
    assert cache_row(db, "denver", 2019)["fresh_until"] == "2026-12-03"  # next day only
    await fetch(client, "denver", *span)
    assert len(log) == 1  # still fresh today
    nulls["on"] = False
    await fetch(client, "denver", *span, today=CLOCK + timedelta(days=1))
    assert len(log) == 2  # expired -> re-fetched; never promoted to permanent by age alone
    assert cache_row(db, "denver", 2019)["fresh_until"] is None  # now complete -> permanent


async def test_current_year_chunk_with_era5_delay_nulls_is_short_lived(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(
        db, openmeteo_handler(log, fallback=lambda r: synthetic_body(r, null_from=date(2026, 11, 27)))
    )
    w, _ = await fetch(client, "denver", date(2026, 1, 1), date(2026, 12, 1))
    assert requested_range(log[0]) == (date(2026, 1, 1), date(2026, 12, 1))  # never beyond yesterday
    assert w.values[WeatherVariable.SNOWFALL_SUM][-1] is None
    assert cache_row(db, "denver", 2026)["fresh_until"] == "2026-12-03"


def test_completeness_rule_requires_settled_days_and_no_nulls() -> None:
    full = weather("denver", *Y2025)
    assert chunk_is_complete(full, 2025, CLOCK)
    assert not chunk_is_complete(full, 2025, date(2026, 1, 7))  # 2025-12-31 is within today - 7 days
    assert chunk_is_complete(full, 2025, date(2026, 1, 8))
    values = dict(full.values)
    values[WeatherVariable.WIND_GUSTS_10M_MAX] = [None] + values[WeatherVariable.WIND_GUSTS_10M_MAX][1:]
    assert not chunk_is_complete(full.model_copy(update={"values": values}), 2025, CLOCK)
    partial = full.model_copy(
        update={"dates": full.dates[:-1], "values": {k: v[:-1] for k, v in full.values.items()}}
    )
    assert not chunk_is_complete(partial, 2025, CLOCK)


async def test_expired_chunk_is_served_stale_on_outage(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(
        db, openmeteo_handler(log, fallback=lambda r: synthetic_body(r, null_from=date(2026, 11, 27)))
    )
    await fetch(client, "denver", date(2026, 1, 1), date(2026, 11, 30))
    down = make_client(db, openmeteo_handler(log, fail_hubs={"denver"}))
    w, source = await fetch(
        down, "denver", date(2026, 1, 1), date(2026, 11, 30), today=CLOCK + timedelta(days=2)
    )
    assert source.stale and len(w.dates) == 334
    with pytest.raises(SourceError):  # nothing cached for 2024 -> the outage is reported
        await fetch(down, "denver", date(2024, 1, 1), date(2024, 12, 31))


# --------------------------------------------------------------------------- invalid responses


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda b: b["daily_units"].update(snowfall_sum="inch"), "unit"),
        (lambda b: b.update(timezone="GMT"), "timezone"),
        (lambda b: b["daily"]["time"].pop(), "dates"),
        (lambda b: b["daily"]["snowfall_sum"].pop(), "aligned"),
        (lambda b: b["daily"]["snowfall_sum"].__setitem__(3, "x"), "non-numeric"),
    ],
)
async def test_invalid_payloads_are_rejected_and_not_cached(db, mutate, match) -> None:
    def body(req: httpx.Request) -> dict:
        b = synthetic_body(req)
        mutate(b)
        return b

    client = make_client(db, openmeteo_handler(fallback=body))
    with pytest.raises(SourceError, match=match):
        await fetch(client, "denver", date(2019, 1, 1), date(2019, 12, 31))
    assert cache_row(db, "denver", 2019) is None


async def test_http_400_is_a_source_error_without_retries(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(db, openmeteo_handler(log))  # no fixture and no fallback -> 400
    with pytest.raises(SourceError, match="HTTP 400"):
        await fetch(client, "denver", date(2019, 1, 1), date(2019, 12, 31))
    assert len(log) == 1


# --------------------------------------------------------------------------- availability (M7)


async def test_check_availability(db) -> None:
    log: list[httpx.Request] = []
    client = make_client(db, openmeteo_handler(log, fallback=synthetic_body))
    h = HUBS["denver"]
    result = await client.check_availability(h.lat, h.lon, h.timezone, today=CLOCK)
    assert result.available and result.timezone == "America/Denver"
    assert (result.checked_start, result.checked_end) == (date(2026, 11, 18), date(2026, 11, 24))
    assert (result.valid_days, result.expected_days) == (7, 7)
    assert store.cache_get(db, OpenMeteoClient.cache_key(h.lat, h.lon, h.timezone, 2026)) is None

    gaps = make_client(
        db, openmeteo_handler(fallback=lambda r: synthetic_body(r, null_from=date(2026, 11, 23)))
    )
    result = await gaps.check_availability(h.lat, h.lon, h.timezone, today=CLOCK)
    assert not result.available and result.valid_days == 5 and "missing" in result.reason


# --------------------------------------------------------------------------- helpers


def _last_n_years(n: int) -> PeriodSpec:
    return PeriodSpec(relative=RelativePeriod.LAST_N_YEARS, n=n)


def _req(metric_id: str) -> MetricRequest:
    return MetricRequest(metric_id=metric_id, period=_last_n_years(5))


def _snapshot(hub_id: str) -> HubSnapshot:
    return load_registry().snapshot(hub_id)
