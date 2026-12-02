"""Shared outbound HTTP for every source: timeout, bounded retries (timeouts, 429, 5xx, Retry-After),
a concurrency semaphore, in-flight de-duplication and source-cache access. One instance per application.

Retry policy lives ONLY here (data sources); model retries live only in the provider SDK (A6).
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

import anyio
import httpx

from app import store

T = TypeVar("T")
Transport = httpx.AsyncBaseTransport  # injectable (tests use httpx.MockTransport)
_RETRY_STATUS = {429, 500, 502, 503, 504}


class SourceError(RuntimeError):
    """A source request failed after the allowed retries, or returned an unusable payload."""


class SourceHttp:
    def __init__(
        self,
        db_path: Path,
        *,
        timeout_s: float = 10,
        max_retries: int = 2,
        concurrency: int = 5,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.db_path = db_path
        self._timeout = timeout_s
        self._max_retries = max_retries
        self._semaphore = asyncio.Semaphore(concurrency)
        self._transport = transport
        self._sleep = sleep
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self.attempts = 0  # total HTTP attempts, observable in tests (no duplicated retry layers)

    # ------------------------------------------------------------------ requests

    async def post_json(
        self,
        url: str,
        form: dict[str, str],
        *,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None = None,
    ) -> dict[str, Any]:
        return await self._request("POST", url, data=form, retry_on_body=retry_on_body)

    async def get_json(
        self,
        url: str,
        params: dict[str, str],
        *,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None = None,
    ) -> dict[str, Any]:
        return await self._request("GET", url, params=params, retry_on_body=retry_on_body)

    async def _request(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None,
    ) -> dict[str, Any]:
        """JSON body of a 200 response. `retry_on_body(body)` may return a reason to retry (e.g. an
        upstream error reported inside HTTP 200)."""
        last_error = "unknown error"
        async with (
            self._semaphore,
            httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client,
        ):
            for attempt in range(self._max_retries + 1):
                self.attempts += 1
                delay = 0.5 * (2**attempt)
                try:
                    response = await client.request(method, url, data=data, params=params)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                else:
                    if response.status_code in _RETRY_STATUS:
                        last_error = f"HTTP {response.status_code}"
                        retry_after = response.headers.get("Retry-After", "")
                        if retry_after.isdigit():
                            delay = min(float(retry_after), 5.0)
                    elif response.status_code != 200:
                        raise SourceError(f"HTTP {response.status_code} from {url}")
                    else:
                        try:
                            body = response.json()
                        except ValueError:
                            raise SourceError(f"non-JSON response from {url}") from None
                        if not isinstance(body, dict):
                            raise SourceError(f"unexpected JSON shape from {url}")
                        reason = retry_on_body(body) if retry_on_body else None
                        if reason is None:
                            return body
                        last_error = reason
                if attempt < self._max_retries:
                    await self._sleep(delay)
        raise SourceError(f"request failed after {self._max_retries + 1} attempts ({last_error})")

    # ------------------------------------------------------------------ de-duplication

    async def dedupe(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        """Concurrent identical requests share one in-flight call."""
        existing = self._inflight.get(key)
        if existing is not None:
            return await existing
        future: asyncio.Future[T] = asyncio.get_running_loop().create_future()
        self._inflight[key] = future
        try:
            result = await factory()
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()  # mark retrieved: callers that awaited it already received it
            raise
        else:
            future.set_result(result)
            return result
        finally:
            self._inflight.pop(key, None)

    # ------------------------------------------------------------------ cache

    async def cache_get(self, key: str) -> sqlite3.Row | None:
        return await anyio.to_thread.run_sync(store.cache_get, self.db_path, key)

    async def cache_put(
        self,
        *,
        key: str,
        source: str,
        request_json: str,
        payload_json: str,
        dataset_version: str | None,
        fresh_until: str | None,
    ) -> None:
        await anyio.to_thread.run_sync(
            lambda: store.cache_put(
                self.db_path,
                key=key,
                source=source,
                request_json=request_json,
                payload_json=payload_json,
                dataset_version=dataset_version,
                fresh_until=fresh_until,
            )
        )
