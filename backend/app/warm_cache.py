"""`python -m app.cli warm-cache`: pre-fetch source data into the source cache (implementation-plan §M8/§M9).

Fetches the FEMA NRI records of every active hub and the Open-Meteo calendar-year chunks the evaluation
cases need (plus an optional year range) through the normal source clients, so the cache rules
(docs/architecture.md §7) apply unchanged. Idempotent: data already cached and fresh is not requested
again; the result says what was fetched and what was already cached.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from app import store
from app.config import BACKEND_DIR, Settings
from app.contracts import Hub
from app.sources import SourceError, SourceHttp, Transport
from app.sources.fema import FemaClient
from app.sources.openmeteo import OpenMeteoClient

EVAL_CASES = BACKEND_DIR / "evals" / "product_cases.json"
_PERIOD = re.compile(r"^(\d{4})-\d{2}-\d{2}\.\.(\d{4})-\d{2}-\d{2}$")
Status = Literal["cached", "fetched", "failed"]


@dataclass(frozen=True)
class WarmItem:
    source: Literal["fema", "openmeteo"]
    hub_id: str
    year: int | None  # None for FEMA (release-based)
    status: Status
    detail: str = ""


@dataclass
class WarmReport:
    years: list[int]
    items: list[WarmItem] = field(default_factory=list)
    requests: int = 0  # HTTP attempts made (0 on a fully warm cache)

    def count(self, source: str, status: Status) -> int:
        return sum(1 for i in self.items if i.source == source and i.status == status)

    @property
    def failed(self) -> list[WarmItem]:
        return [i for i in self.items if i.status == "failed"]


def eval_years(path: Path = EVAL_CASES) -> set[int]:
    """Calendar years of every period string in the evaluation cases (e.g. '2021-01-01..2025-12-31')."""
    if not path.is_file():
        return set()
    years: set[int] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "period" and isinstance(value, str) and (m := _PERIOD.match(value)):
                    years.update(range(int(m.group(1)), int(m.group(2)) + 1))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(json.loads(path.read_text(encoding="utf-8")))
    return years


def _runs(years: Iterable[int]) -> list[tuple[int, int]]:
    runs: list[list[int]] = []
    for y in sorted(years):
        if runs and runs[-1][-1] == y - 1:
            runs[-1].append(y)
        else:
            runs.append([y])
    return [(r[0], r[-1]) for r in runs]


async def _warm_fema(http: SourceHttp, hubs: list[Hub], report: WarmReport) -> None:
    client = FemaClient(http)
    cached = {h.hub_id for h in hubs if await http.cache_get(client.cache_key(h.county_fips)) is not None}
    missing = [h for h in hubs if h.hub_id not in cached]
    error = ""
    if missing:
        try:
            await client.counties(h.county_fips for h in missing)
        except SourceError as exc:
            error = str(exc)
    for hub in hubs:
        if hub.hub_id in cached:
            report.items.append(WarmItem("fema", hub.hub_id, None, "cached"))
        elif await http.cache_get(client.cache_key(hub.county_fips)) is not None:
            report.items.append(WarmItem("fema", hub.hub_id, None, "fetched"))
        else:
            report.items.append(WarmItem("fema", hub.hub_id, None, "failed", error or "no record returned"))


async def _warm_weather(
    http: SourceHttp, hub: Hub, years: list[int], today: date, report: WarmReport
) -> None:
    client = OpenMeteoClient(http)
    missing = []
    for year in years:
        row = await http.cache_get(client.cache_key(hub.lat, hub.lon, hub.timezone, year))
        if row is not None and (row["fresh_until"] is None or row["fresh_until"] > today.isoformat()):
            report.items.append(WarmItem("openmeteo", hub.hub_id, year, "cached"))
        else:
            missing.append(year)
    for first, last in _runs(missing):
        start, end = date(first, 1, 1), min(date(last, 12, 31), today - timedelta(days=1))
        if end < start:
            report.items.append(
                WarmItem("openmeteo", hub.hub_id, first, "failed", "no ERA5 day available yet")
            )
            continue
        try:
            await client.daily(hub.lat, hub.lon, hub.timezone, start, end, today=today)
        except SourceError as exc:
            report.items += [
                WarmItem("openmeteo", hub.hub_id, y, "failed", str(exc)) for y in range(first, last + 1)
            ]
            continue
        report.items += [WarmItem("openmeteo", hub.hub_id, y, "fetched") for y in range(first, last + 1)]


async def warm_cache(
    settings: Settings,
    hubs: list[Hub],
    years: Iterable[int],
    *,
    transport: Transport | None = None,
    today: date | None = None,
) -> WarmReport:
    """Fill the source cache of `settings.db_path` for `hubs` (FEMA) and `years` (Open-Meteo)."""
    store.init_db(settings.db_path)
    http = SourceHttp(
        settings.db_path,
        timeout_s=settings.source_timeout_s,
        max_retries=settings.source_max_retries,
        concurrency=settings.source_concurrency,
        transport=transport,
    )
    clock = today or settings.today_override or date.today()
    report = WarmReport(years=sorted(set(years)))
    await _warm_fema(http, hubs, report)
    await asyncio.gather(*(_warm_weather(http, h, report.years, clock, report) for h in hubs))
    report.items.sort(key=lambda i: (i.source, i.hub_id, i.year or 0))
    report.requests = http.attempts
    return report


def format_report(report: WarmReport) -> list[str]:
    lines = []
    for source, label in (("fema", "FEMA NRI county records"), ("openmeteo", "Open-Meteo year chunks")):
        lines.append(
            f"{label}: {report.count(source, 'fetched')} fetched, {report.count(source, 'cached')} already "
            f"cached, {report.count(source, 'failed')} failed"
        )
    by_hub: dict[str, dict[str, list[str]]] = {}
    for item in report.items:
        if item.source == "openmeteo":
            by_hub.setdefault(item.hub_id, {}).setdefault(item.status, []).append(str(item.year))
    for hub_id, groups in sorted(by_hub.items()):
        parts = [f"{status} {','.join(years)}" for status, years in sorted(groups.items())]
        lines.append(f"  {hub_id:<12} {'; '.join(parts)}")
    for item in report.failed:
        lines.append(f"  FAILED {item.source} {item.hub_id} {item.year or ''}: {item.detail}")
    lines.append(f"HTTP requests made: {report.requests}")
    return lines
