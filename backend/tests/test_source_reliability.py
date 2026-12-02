"""[M5] Source reliability (sources/http.py): bounded retries, Retry-After, deadline, semaphore, typed
error codes, exact attempt counters and telemetry. No network: httpx.MockTransport + a fake clock."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from app import store
from app.contracts import CacheOutcome, ErrorCode, SourceErrorCode
from app.sources import Deadline, SourceError, SourceHttp, record_source_telemetry
from app.sources.fema import FemaClient
from app.sources.http import parse_retry_after
from app.sources.openmeteo import OpenMeteoClient
from tests.fema_fixture import attributes_by_fips, fema_handler
from tests.openmeteo_fixture import HUBS, openmeteo_handler, synthetic_body

pytestmark = pytest.mark.anyio
URL = "https://source.example/api"
NOW = datetime(2026, 12, 2, 12, 0, 0, tzinfo=UTC)
CLOCK = date(2026, 12, 2)
HUB_FIPS = sorted(attributes_by_fips())


class FakeClock:
    """Monotonic clock advanced only by the injected sleep (deterministic waits)."""

    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app.db"
    store.init_db(path)
    return path


def scripted(
    *steps: httpx.Response | Exception, log: list[httpx.Request] | None = None
) -> httpx.MockTransport:
    """Answers each attempt with the next step (the last step repeats)."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        step = steps[min(calls["n"], len(steps) - 1)]
        calls["n"] += 1
        if isinstance(step, Exception):
            raise step
        return step

    return httpx.MockTransport(handler)


OK = httpx.Response(200, json={"ok": True})


def make_http(db, transport, clock: FakeClock | None = None, **kw) -> tuple[SourceHttp, FakeClock]:
    clock = clock or FakeClock()
    http = SourceHttp(db, timeout_s=1, transport=transport, sleep=clock.sleep, now=lambda: NOW, **kw)
    return http, clock


# --------------------------------------------------------------------------- retry policy


async def test_429_is_retried_after_retry_after_seconds(db):
    http, clock = make_http(db, scripted(httpx.Response(429, headers={"Retry-After": "3"}), OK))
    with record_source_telemetry() as tel:
        assert await http.get_json(URL, {}, source="test") == {"ok": True}
    assert clock.sleeps == [3.0] and http.attempts == 2
    (req,) = tel.requests
    assert req.ok and req.attempts == 2 and req.status_code == 200 and req.source == "test"
    assert [(r.attempt, r.reason, r.wait_ms) for r in req.retries] == [
        (1, SourceErrorCode.RATE_LIMITED, 3000)
    ]


async def test_retry_after_http_date_is_honoured(db):
    when = format_datetime(NOW + timedelta(seconds=4), usegmt=True)
    http, clock = make_http(db, scripted(httpx.Response(503, headers={"Retry-After": when}), OK))
    await http.get_json(URL, {})
    assert clock.sleeps == [4.0] and http.attempts == 2


def test_parse_retry_after_forms():
    assert parse_retry_after("7", NOW) == 7.0
    assert parse_retry_after(format_datetime(NOW + timedelta(seconds=90), usegmt=True), NOW) == 90.0
    assert parse_retry_after(format_datetime(NOW - timedelta(seconds=30), usegmt=True), NOW) == 0.0
    for invalid in (None, "", "soon", "-3", "nan"):
        assert parse_retry_after(invalid, NOW) is None


async def test_retry_after_beyond_the_wait_limit_is_not_shortened_but_not_retried(db):
    http, clock = make_http(db, scripted(httpx.Response(429, headers={"Retry-After": "60"}), OK))
    with pytest.raises(SourceError, match="exceeds the 5 s retry wait limit") as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.RATE_LIMITED and exc.value.retryable
    assert exc.value.status_code == 429
    assert http.attempts == 1 and clock.sleeps == []


async def test_5xx_is_retried_with_exponential_backoff(db):
    http, clock = make_http(db, scripted(httpx.Response(500), httpx.Response(502), OK))
    assert await http.get_json(URL, {}) == {"ok": True}
    assert clock.sleeps == [0.5, 1.0] and http.attempts == 3


async def test_persistent_5xx_gives_up_after_two_retries(db):
    http, clock = make_http(db, scripted(httpx.Response(503)))
    with pytest.raises(SourceError, match="failed after 3 attempts") as exc:
        await http.get_json(URL, {})
    err = exc.value
    assert err.code == SourceErrorCode.UNAVAILABLE and err.retryable and err.status_code == 503
    assert http.attempts == 3 and clock.sleeps == [0.5, 1.0]
    assert err.telemetry is not None and not err.telemetry.ok and err.telemetry.attempts == 3
    assert [r.reason for r in err.telemetry.retries] == [SourceErrorCode.UNAVAILABLE] * 2
    assert err.telemetry.error_code == SourceErrorCode.UNAVAILABLE


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
async def test_4xx_other_than_429_is_not_retried(db, status):
    http, clock = make_http(db, scripted(httpx.Response(status), OK))
    with pytest.raises(SourceError, match=f"HTTP {status}") as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.REJECTED and not exc.value.retryable
    assert exc.value.status_code == status
    assert http.attempts == 1 and clock.sleeps == []


async def test_501_is_not_a_transient_failure(db):
    http, _ = make_http(db, scripted(httpx.Response(501), OK))
    with pytest.raises(SourceError) as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.UNAVAILABLE and http.attempts == 1


async def test_timeouts_are_retried(db):
    http, clock = make_http(db, scripted(httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), OK))
    with record_source_telemetry() as tel:
        assert await http.get_json(URL, {}) == {"ok": True}
    assert http.attempts == 3 and clock.sleeps == [0.5, 1.0]
    assert [r.reason for r in tel.requests[0].retries] == [SourceErrorCode.TIMEOUT] * 2


async def test_persistent_timeout_and_connection_failure_codes(db):
    http, _ = make_http(db, scripted(httpx.ReadTimeout("slow")))
    with pytest.raises(SourceError) as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.TIMEOUT and http.attempts == 3
    http, _ = make_http(db, scripted(httpx.ConnectError("refused")))
    with pytest.raises(SourceError) as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.UNAVAILABLE and http.attempts == 3


async def test_unusable_payloads_are_invalid_response_without_retry(db):
    http, _ = make_http(db, scripted(httpx.Response(200, text="<html>"), OK))
    with pytest.raises(SourceError, match="non-JSON") as exc:
        await http.get_json(URL, {})
    assert exc.value.code == SourceErrorCode.INVALID_RESPONSE and not exc.value.retryable
    assert http.attempts == 1


# --------------------------------------------------------------------------- deadline


async def test_expired_deadline_fails_fast_without_a_request(db):
    log: list[httpx.Request] = []
    http, clock = make_http(db, scripted(OK, log=log))
    with pytest.raises(SourceError, match="no time left") as exc:
        await http.get_json(URL, {}, deadline=Deadline.after(0, clock=clock))
    assert exc.value.code == SourceErrorCode.DEADLINE and exc.value.run_error_code == ErrorCode.DEADLINE
    assert http.attempts == 0 and log == []
    assert exc.value.telemetry is not None and exc.value.telemetry.attempts == 0


async def test_deadline_prevents_a_retry_after_wait_past_it(db):
    http, clock = make_http(db, scripted(httpx.Response(429, headers={"Retry-After": "3"}), OK))
    with pytest.raises(SourceError, match="does not fit the run's remaining") as exc:
        await http.get_json(URL, {}, deadline=Deadline.after(2, clock=clock))
    assert exc.value.code == SourceErrorCode.DEADLINE and "HTTP 429" in str(exc.value)
    assert http.attempts == 1 and clock.sleeps == []  # failed fast: no pointless wait


async def test_deadline_cuts_the_backoff_sequence(db):
    http, clock = make_http(db, scripted(httpx.Response(503)))
    with pytest.raises(SourceError) as exc:  # 0.5 s backoff fits 0.75 s; the next 1 s backoff does not
        await http.get_json(URL, {}, deadline=Deadline.after(0.75, clock=clock))
    assert exc.value.code == SourceErrorCode.DEADLINE
    assert http.attempts == 2 and clock.sleeps == [0.5]


async def test_retries_within_the_deadline_still_succeed(db):
    http, clock = make_http(db, scripted(httpx.Response(503), httpx.Response(503), OK))
    assert await http.get_json(URL, {}, deadline=Deadline.after(10, clock=clock)) == {"ok": True}
    assert http.attempts == 3 and clock.sleeps == [0.5, 1.0]


async def test_deadline_bounds_a_hanging_request(db):
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return OK

    http = SourceHttp(db, timeout_s=10, transport=httpx.MockTransport(hang))
    start = time.perf_counter()
    with pytest.raises(SourceError) as exc:
        await http.get_json(URL, {}, deadline=Deadline.after(0.2))
    assert exc.value.code == SourceErrorCode.DEADLINE
    assert time.perf_counter() - start < 5 and http.attempts == 1


def test_deadline_from_remaining_time():
    clock = FakeClock()
    assert Deadline.from_remaining(None, clock=clock) is None
    d = Deadline.from_remaining(12.5, clock=clock)
    assert d is not None and d.remaining() == 12.5
    clock.t += 20
    assert d.remaining() == 0.0


# --------------------------------------------------------------------------- concurrency


async def test_semaphore_caps_requests_in_flight_at_five(db):
    state = {"now": 0, "max": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        state["now"] += 1
        state["max"] = max(state["max"], state["now"])
        await asyncio.sleep(0.02)
        state["now"] -= 1
        return OK

    http = SourceHttp(db, concurrency=5, transport=httpx.MockTransport(handler))
    results = await asyncio.gather(*(http.get_json(f"{URL}/{i}", {}) for i in range(12)))
    assert len(results) == 12 and state["max"] == 5 and http.attempts == 12


async def test_semaphore_is_not_held_during_a_backoff_wait(db):
    order: list[str] = []
    calls = {"a": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        order.append(name)
        if name == "a":
            calls["a"] += 1
            return httpx.Response(503) if calls["a"] == 1 else OK
        return OK

    async def short_sleep(_: float) -> None:
        await asyncio.sleep(0.05)

    http = SourceHttp(db, concurrency=1, transport=httpx.MockTransport(handler), sleep=short_sleep)

    async def b_later():
        await asyncio.sleep(0.01)  # starts while "a" waits for its retry
        return await http.get_json(f"{URL}/b", {})

    await asyncio.gather(http.get_json(f"{URL}/a", {}), b_later())
    assert order == ["a", "b", "a"]


# --------------------------------------------------------------------------- no duplicated retry layers


async def test_fema_outage_costs_exactly_three_attempts(db):
    http, _ = make_http(db, scripted(httpx.Response(503)))
    with pytest.raises(SourceError) as exc:
        await FemaClient(http).counties(HUB_FIPS)
    assert exc.value.code == SourceErrorCode.UNAVAILABLE and http.attempts == 3


async def test_arcgis_error_in_200_shares_the_http_retry_budget(db):
    body = httpx.Response(200, json={"error": {"code": 503, "message": "busy"}})
    http, clock = make_http(db, scripted(body))
    with record_source_telemetry() as tel, pytest.raises(SourceError, match="3 attempts") as exc:
        await FemaClient(http).counties(HUB_FIPS)
    assert exc.value.code == SourceErrorCode.UNAVAILABLE
    assert http.attempts == 3 and clock.sleeps == [0.5, 1.0]  # not 3 x 3
    assert tel.requests[0].source == "fema_nri" and tel.requests[0].status_code == 200


async def test_arcgis_client_error_is_rejected_without_retry(db):
    body = httpx.Response(200, json={"error": {"code": 400, "message": "bad where"}})
    http, _ = make_http(db, scripted(body))
    with pytest.raises(SourceError, match="ArcGIS error 400") as exc:
        await FemaClient(http).counties(HUB_FIPS)
    assert exc.value.code == SourceErrorCode.REJECTED and http.attempts == 1


async def _two_concurrent_callers(db) -> None:
    """Two callers ask for the same counties at the same time. Ordering is controlled explicitly: the first
    request is held in flight until the second caller has reached `dedupe` (each caller first reads the cache
    in worker threads, so under machine load the second could otherwise arrive after the first caller's
    whole retry sequence had finished; such calls are not concurrent and are rightly not de-duplicated)."""
    joined = asyncio.Event()

    async def held_503(request: httpx.Request) -> httpx.Response:
        await asyncio.wait_for(joined.wait(), timeout=10)
        return httpx.Response(503)

    http, _ = make_http(db, httpx.MockTransport(held_503))
    dedupe, arrivals = http.dedupe, []

    async def observed(key, factory):
        arrivals.append(key)
        if len(arrivals) == 2:
            joined.set()  # the second caller joins before the held first request can answer
        return await dedupe(key, factory)

    http.dedupe = observed  # type: ignore[method-assign]
    fema = FemaClient(http)
    with record_source_telemetry() as tel:
        results = await asyncio.gather(
            fema.counties(HUB_FIPS), fema.counties(HUB_FIPS), return_exceptions=True
        )
    assert all(isinstance(r, SourceError) for r in results)
    assert http.attempts == 3 and tel.deduplicated == 1 and len(tel.requests) == 1


async def test_deduplicated_callers_share_one_retry_sequence(db):
    await _two_concurrent_callers(db)


async def test_deduplicated_callers_stress(db):
    """The same scenario 50 times: de-duplication is deterministic (a failed fetch caches nothing, so every
    round starts from the same empty cache)."""
    for _ in range(50):
        await _two_concurrent_callers(db)


async def test_openmeteo_outage_costs_exactly_three_attempts(db):
    http, _ = make_http(db, httpx.MockTransport(openmeteo_handler(fail_hubs={"denver"})))
    h = HUBS["denver"]
    with pytest.raises(SourceError) as exc:
        await OpenMeteoClient(http).daily(
            h.lat, h.lon, h.timezone, date(2025, 1, 1), date(2025, 12, 31), today=CLOCK
        )
    assert exc.value.code == SourceErrorCode.UNAVAILABLE and http.attempts == 3


# --------------------------------------------------------------------------- deadline threading


async def test_clients_pass_the_deadline_to_the_http_layer(db):
    log: list[httpx.Request] = []
    http, clock = make_http(db, httpx.MockTransport(fema_handler(log)))
    expired = Deadline.after(0, clock=clock)
    with pytest.raises(SourceError) as exc:
        await FemaClient(http).counties(HUB_FIPS, deadline=expired)
    assert exc.value.code == SourceErrorCode.DEADLINE
    weather = OpenMeteoClient(http)
    h = HUBS["denver"]
    with pytest.raises(SourceError) as exc:
        await weather.daily(
            h.lat, h.lon, h.timezone, date(2025, 1, 1), date(2025, 12, 31), today=CLOCK, deadline=expired
        )
    assert exc.value.code == SourceErrorCode.DEADLINE
    with pytest.raises(SourceError) as exc:
        await weather.check_availability(h.lat, h.lon, h.timezone, today=CLOCK, deadline=expired)
    assert exc.value.code == SourceErrorCode.DEADLINE
    assert log == [] and http.attempts == 0


async def test_default_calls_without_a_deadline_are_unchanged(db):
    http, _ = make_http(db, httpx.MockTransport(fema_handler()))
    records, _ = await FemaClient(http).counties(HUB_FIPS)
    assert set(records) == set(HUB_FIPS) and http.attempts == 1


# --------------------------------------------------------------------------- telemetry


async def test_telemetry_records_requests_cache_hits_and_misses(db):
    http, _ = make_http(db, httpx.MockTransport(fema_handler()))
    fema = FemaClient(http)
    with record_source_telemetry() as first:
        await fema.counties(HUB_FIPS)
    assert first.cache_count(CacheOutcome.MISS) == len(HUB_FIPS) and first.cache_count(CacheOutcome.HIT) == 0
    assert len(first.requests) == 1 and first.attempts == 1 and first.retries == 0 and first.failures == 0
    req = first.requests[0]
    assert (
        req.method == "POST" and req.url.endswith("/query") and req.duration_ms >= 0 and req.started_at == NOW
    )
    with record_source_telemetry() as second:
        await fema.counties(HUB_FIPS)
    assert second.cache_count(CacheOutcome.HIT) == len(HUB_FIPS) and second.requests == []


async def test_openmeteo_reports_expired_and_stale_served_chunks(db):
    h = HUBS["denver"]
    ok = OpenMeteoClient(make_http(db, httpx.MockTransport(openmeteo_handler()))[0])
    with record_source_telemetry() as tel:
        await ok.daily(h.lat, h.lon, h.timezone, date(2025, 1, 1), date(2025, 12, 31), today=CLOCK)
        await ok.daily(h.lat, h.lon, h.timezone, date(2025, 1, 1), date(2025, 12, 31), today=CLOCK)
    assert [c.outcome for c in tel.cache] == [CacheOutcome.MISS, CacheOutcome.HIT]
    assert all(c.source == "openmeteo_archive" for c in tel.cache)
    # the current-year chunk is short-lived: two days later it is expired; an outage serves it stale
    jan_nov = (date(2026, 1, 1), date(2026, 11, 30))
    live = OpenMeteoClient(make_http(db, httpx.MockTransport(openmeteo_handler(fallback=synthetic_body)))[0])
    await live.daily(h.lat, h.lon, h.timezone, *jan_nov, today=CLOCK)
    down = OpenMeteoClient(make_http(db, httpx.MockTransport(openmeteo_handler(fail_hubs={"denver"})))[0])
    with record_source_telemetry() as tel:
        _, source = await down.daily(h.lat, h.lon, h.timezone, *jan_nov, today=CLOCK + timedelta(days=2))
    assert source.stale
    assert [c.outcome for c in tel.cache] == [CacheOutcome.EXPIRED, CacheOutcome.STALE_SERVED]
    assert tel.failures == 1 and tel.attempts == 3


async def test_telemetry_is_scoped_to_the_recording_context(db):
    http, _ = make_http(db, scripted(OK))
    await http.get_json(URL, {})  # outside any recording: nothing collected, nothing breaks
    with record_source_telemetry() as outer:
        await http.get_json(URL, {})
        with record_source_telemetry() as inner:
            await asyncio.gather(http.get_json(URL, {}), http.get_json(URL, {}))
    assert len(outer.requests) == 1 and len(inner.requests) == 2 and http.attempts == 4


def test_source_error_defaults_are_backward_compatible():
    err = SourceError("bad payload")
    assert err.code == SourceErrorCode.INVALID_RESPONSE and not err.retryable
    assert err.run_error_code == ErrorCode.INTERNAL and err.telemetry is None
