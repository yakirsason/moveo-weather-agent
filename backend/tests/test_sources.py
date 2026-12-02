"""Source client behaviour with httpx.MockTransport (no network): retries, errors-in-200, cache policy."""

import asyncio

import httpx
import pytest

from app import store
from app.contracts import CellStatus, HazardCode
from app.sources import SourceError, SourceHttp
from app.sources.fema import FEMA_ATTRIBUTION, FemaClient
from tests.fema_fixture import attributes_by_fips, fema_handler, fema_transport

pytestmark = pytest.mark.anyio
HUB_FIPS = sorted(attributes_by_fips())


async def _no_sleep(_: float) -> None:
    return None


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app.db"
    store.init_db(path)
    return path


def client(db, transport, sleeps=None):
    async def sleep(s: float) -> None:
        if sleeps is not None:
            sleeps.append(s)

    http = SourceHttp(db, timeout_s=1, max_retries=2, concurrency=5, transport=transport, sleep=sleep)
    return http, FemaClient(http)


async def test_fetch_normalise_and_cache(db):
    log: list[httpx.Request] = []
    http, fema = client(db, fema_transport(log))
    records, source = await fema.counties(HUB_FIPS)
    assert set(records) == set(HUB_FIPS) and len(log) == 1  # one consolidated query
    assert log[0].method == "POST"
    assert records["48201"].hazards[HazardCode.HRCN].status == CellStatus.VALUE
    assert source.dataset_version == "December 2025" and source.attribution_text == FEMA_ATTRIBUTION
    await fema.counties(HUB_FIPS)
    assert len(log) == 1  # served from the cache (county x NRI version)


async def test_partial_response_is_returned_but_not_cached(db):
    log: list[httpx.Request] = []
    http, fema = client(db, fema_transport(log, drop={"12086"}))
    records, _ = await fema.counties(HUB_FIPS)
    assert "12086" not in records and len(records) == 7
    assert store.cache_get(db, FemaClient.cache_key("48201")) is None  # nothing from a partial response
    # Next time the source is healthy: every county is fetched again (the missing one is retried).
    http2, fema2 = client(db, fema_transport(log))
    records, _ = await fema2.counties(HUB_FIPS)
    assert len(records) == 8 and len(log) == 2
    assert store.cache_get(db, FemaClient.cache_key("12086")) is not None


async def test_response_without_version_is_not_cached(db):
    def handler(request: httpx.Request) -> httpx.Response:
        resp = fema_handler()(request)
        body = resp.json()
        for f in body["features"]:
            f["attributes"]["NRI_VER"] = None
        return httpx.Response(200, json=body)

    _, fema = client(db, httpx.MockTransport(handler))
    await fema.counties(["48201"])
    assert store.cache_get(db, FemaClient.cache_key("48201")) is None


async def test_retries_5xx_and_honours_retry_after(db):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, headers={"Retry-After": "2"})
        if calls["n"] == 2:
            raise httpx.ReadTimeout("slow", request=request)
        return fema_handler()(request)

    sleeps: list[float] = []
    http, fema = client(db, httpx.MockTransport(handler), sleeps)
    records, _ = await fema.counties(["48201"])
    assert "48201" in records and http.attempts == 3
    assert sleeps == [2.0, 1.0]


async def test_gives_up_after_bounded_retries(db):
    http, fema = client(db, httpx.MockTransport(lambda r: httpx.Response(429)))
    with pytest.raises(SourceError, match="3 attempts"):
        await fema.counties(["48201"])
    assert http.attempts == 3  # 1 + max_retries, no duplicated retry layers


async def test_arcgis_server_error_in_200_is_retried(db):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"error": {"code": 500, "message": "busy"}})
        return fema_handler()(request)

    http, fema = client(db, httpx.MockTransport(handler))
    records, _ = await fema.counties(["48201"])
    assert "48201" in records and http.attempts == 2


async def test_arcgis_client_error_in_200_is_not_retried(db):
    http, fema = client(
        db,
        httpx.MockTransport(
            lambda r: httpx.Response(200, json={"error": {"code": 400, "message": "Invalid query"}})
        ),
    )
    with pytest.raises(SourceError, match="ArcGIS error 400"):
        await fema.counties(["48201"])
    assert http.attempts == 1


async def test_missing_features_and_non_json(db):
    _, fema = client(db, httpx.MockTransport(lambda r: httpx.Response(200, json={"foo": 1})))
    with pytest.raises(SourceError, match="features"):
        await fema.counties(["48201"])
    _, fema = client(db, httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")))
    with pytest.raises(SourceError, match="non-JSON"):
        await fema.counties(["48201"])
    _, fema = client(db, httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(SourceError, match="HTTP 404"):
        await fema.counties(["48201"])


async def test_concurrent_identical_requests_are_deduplicated(db):
    log: list[httpx.Request] = []
    gate = asyncio.Event()
    inner = fema_handler(log)

    async def handler(request: httpx.Request) -> httpx.Response:
        await gate.wait()
        return inner(request)

    http, fema = client(db, httpx.MockTransport(handler))
    tasks = [asyncio.create_task(fema.counties(["48201", "12086"])) for _ in range(3)]
    for _ in range(200):  # wait until all three have passed the cache lookup and share one in-flight call
        await asyncio.sleep(0.01)
        if http._inflight and all(not t.done() for t in tasks) and _ > 20:
            break
    gate.set()
    results = await asyncio.gather(*tasks)
    assert len(log) == 1 and all(len(r[0]) == 2 for r in results)
