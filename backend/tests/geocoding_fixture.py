"""Recorded hub-onboarding responses (recorded live once on 2026-12-02; see docs/progress-log.md, M7) and a
MockTransport that serves them together with the FEMA fixtures and M3's synthetic Open-Meteo archive body
(for the availability probe). Unknown requests fail loudly."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx

from tests.fema_fixture import attributes_by_fips, requested_fips
from tests.openmeteo_fixture import synthetic_body

GEO_DIR = Path(__file__).parent / "fixtures" / "geocoding"
MEMPHIS = (35.14953, -90.04898)  # Open-Meteo / GeoNames 4641239
MEMPHIS_CITY_HALL = (35.148562911373, -90.05155413782)  # Census match for "125 N Main St, Memphis, TN 38103"
TORONTO = (43.70011, -79.4163)
# [M12] Nashville, TN by coordinates (recorded live 2026-12-03): the Census place at the point is the
# consolidated "Nashville-Davidson metropolitan government (balance)", unknown to GeoNames by that name.
NASHVILLE = (36.1627, -86.7816)


def load(name: str) -> dict:
    return json.loads((GEO_DIR / f"{name}.json").read_text(encoding="utf-8"))


def fema_attributes() -> dict[str, dict]:
    """The 8 seed hubs (Phase 1 fixture) plus Shelby County, TN (47157, recorded for M7) and Davidson County,
    TN (47037, recorded for M12)."""
    attrs = attributes_by_fips()
    for name in ("fema_47157", "fema_47037"):
        for feature in load(name)["features"]:
            attrs[feature["attributes"]["STCOFIPS"]] = feature["attributes"]
    return attrs


def _county_fixture(lat: float, lon: float) -> dict:
    if 34.9 < lat < 35.4 and -90.4 < lon < -89.6:
        return load("census_coordinates_memphis")
    if 43.0 < lat < 44.5 and -80.0 < lon < -79.0:
        return load("census_coordinates_toronto")
    if 36.0 < lat < 36.4 and -87.0 < lon < -86.5:
        return load("census_coordinates_nashville")
    raise AssertionError(f"no recorded Census response for {lat}, {lon}")


def toronto_canada() -> dict:
    """[M12e] Toronto, Ontario as a place candidate (from the worldwide M7 recording). The US-only search no
    longer offers it, but a client can still post a foreign candidate: the server must reject it."""
    from app.hubs import _place_candidate
    from app.sources.geocoding import parse_places

    place = next(p for p in parse_places(load("openmeteo_search_toronto")) if p.country_code == "CA")
    return _place_candidate(place).model_dump(mode="json")


def place_search(name: str, country_code: str | None) -> dict:
    """[M12e] An Open-Meteo Geocoding search body. With `countryCode=US`: the US-only response recorded live
    on 2026-12-03 (`openmeteo_search_us_<name>.json`, same count as the resolver asks for); otherwise the
    worldwide recording (M7/M12). No recording: an empty result, as the service answers."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    stem = f"openmeteo_search_us_{slug}" if country_code == "US" else f"openmeteo_search_{name.lower()}"
    fixture = GEO_DIR / f"{stem}.json"
    if not fixture.exists():
        return {"generationtime_ms": 0.1}
    return load(stem)


def handler(
    log: list[httpx.Request] | None = None,
    *,
    fema_drop: set[str] | None = None,
    fail_hosts: set[str] | None = None,
    weather_nulls: bool = False,
) -> Callable[[httpx.Request], httpx.Response]:
    """`weather_nulls`: the Open-Meteo archive probe returns null values (ERA5 data unavailable)."""
    attrs = fema_attributes()

    def handle(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        host, path, params = request.url.host, request.url.path, request.url.params
        if fail_hosts and host in fail_hosts:
            return httpx.Response(503)
        if host == "geocoding-api.open-meteo.com" and path == "/v1/search":
            return httpx.Response(200, json=place_search(params["name"], params.get("countryCode")))
        if host == "geocoding.geo.census.gov" and path.endswith("/geographies/coordinates"):
            return httpx.Response(200, json=_county_fixture(float(params["y"]), float(params["x"])))
        if host == "geocoding.geo.census.gov" and path.endswith("/locations/onelineaddress"):
            if params["address"].lower().startswith("125 n main st, memphis"):
                return httpx.Response(200, json=load("census_address_memphis_city_hall"))
            empty = copy.deepcopy(load("census_address_memphis_city_hall"))
            empty["result"]["addressMatches"] = []
            return httpx.Response(200, json=empty)
        if host == "archive-api.open-meteo.com" and path == "/v1/archive":
            start = request.url.params["start_date"]
            null_from = date.fromisoformat(start) if weather_nulls else None
            return httpx.Response(200, json=synthetic_body(request, null_from))
        if host == "services.arcgis.com":
            wanted = [f for f in requested_fips(request) if f in attrs and f not in (fema_drop or set())]
            return httpx.Response(
                200, json={"features": [{"attributes": copy.deepcopy(attrs[f])} for f in wanted]}
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    return handle


def transport(
    log: list[httpx.Request] | None = None,
    *,
    fema_drop: set[str] | None = None,
    fail_hosts: set[str] | None = None,
    weather_nulls: bool = False,
) -> httpx.MockTransport:
    return httpx.MockTransport(
        handler(log, fema_drop=fema_drop, fail_hosts=fail_hosts, weather_nulls=weather_nulls)
    )
