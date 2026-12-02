"""Shared FEMA test data: the recorded Phase 1 response for the 8 hubs, and MockTransport helpers."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs

import httpx

FIXTURE = Path(__file__).parent / "fixtures" / "fema_hubs_selected_fields.json"


def fema_body() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def attributes_by_fips() -> dict[str, dict]:
    return {f["attributes"]["STCOFIPS"]: f["attributes"] for f in fema_body()["features"]}


def requested_fips(request: httpx.Request) -> list[str]:
    where = parse_qs(request.content.decode())["where"][0]
    return [part.strip(" '") for part in where[where.index("(") + 1 : where.rindex(")")].split(",")]


def fema_handler(
    log: list[httpx.Request] | None = None, drop: set[str] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """Answers FEMA queries from the fixture; counties in `drop` are omitted (partial response)."""
    attrs = attributes_by_fips()

    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        wanted = [f for f in requested_fips(request) if f in attrs and f not in (drop or set())]
        return httpx.Response(
            200, json={"features": [{"attributes": copy.deepcopy(attrs[f])} for f in wanted]}
        )

    return handler


def fema_transport(
    log: list[httpx.Request] | None = None, drop: set[str] | None = None
) -> httpx.MockTransport:
    return httpx.MockTransport(fema_handler(log, drop))
