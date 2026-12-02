"""Shared outbound HTTP for every source: timeout, bounded retries (timeouts, 429, 5xx, Retry-After),
a run deadline, a concurrency semaphore, in-flight de-duplication, source-cache access and per-request
telemetry. One instance per application.

Retry policy lives ONLY here (data sources); model retries live only in the provider SDK (A6). Source
clients never retry on their own: an upstream error reported inside HTTP 200 is retried through
`retry_on_body`, inside the same attempt budget (no duplicated retry layers).

Reliability rules (docs/architecture.md §10, D21):
- at most `max_retries` (2) retries, only on timeouts, connection failures, 429 and 500/502/503/504;
- the wait before a retry is `Retry-After` (seconds or HTTP-date) when the server sends one, else an
  exponential backoff (0.5 s, 1 s, ...); a wait longer than `max_retry_wait_s` is never shortened:
  the request fails instead of retrying earlier than the server asked;
- with a `Deadline` (the run's remaining time), no attempt or wait goes past it: the request fails fast
  with `SourceErrorCode.DEADLINE`;
- the semaphore bounds requests in flight (5); it is held only while a request is in flight, never
  during a backoff wait.

Telemetry: every logical request produces one `SourceRequestTelemetry` (attempts, retries with reasons,
duration, outcome). Inside `record_source_telemetry()` the requests, cache outcomes reported by the
clients and de-duplicated requests are collected into a `SourceTelemetry` (one per run, M5b trace).
"""

from __future__ import annotations

import asyncio
import email.utils
import math
import sqlite3
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

import anyio
import httpx

from app import store
from app.contracts import (
    CacheOutcome,
    ErrorCode,
    SourceCacheEvent,
    SourceErrorCode,
    SourceRequestTelemetry,
    SourceRetry,
    SourceTelemetry,
)

T = TypeVar("T")
Transport = httpx.AsyncBaseTransport  # injectable (tests use httpx.MockTransport)
_RETRY_STATUS = {429, 500, 502, 503, 504}
_RETRYABLE_CODES = {
    SourceErrorCode.TIMEOUT,
    SourceErrorCode.RATE_LIMITED,
    SourceErrorCode.UNAVAILABLE,
    SourceErrorCode.DEADLINE,
}
BACKOFF_BASE_S = 0.5  # waits 0.5 s, 1 s, 2 s, ... before retries without a Retry-After

_telemetry: ContextVar[SourceTelemetry | None] = ContextVar("source_telemetry", default=None)


class SourceError(RuntimeError):
    """A source request failed after the allowed retries, or returned an unusable payload.

    `code` says why (default: an unusable payload). `telemetry` is set for failures of an HTTP request."""

    def __init__(
        self,
        message: str,
        *,
        code: SourceErrorCode = SourceErrorCode.INVALID_RESPONSE,
        status_code: int | None = None,
        telemetry: SourceRequestTelemetry | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.telemetry = telemetry

    @property
    def retryable(self) -> bool:
        """Whether asking again later may succeed (transient failure), as opposed to a bad request."""
        return self.code in _RETRYABLE_CODES

    @property
    def run_error_code(self) -> ErrorCode:
        """Run-level code if this error ends a run (§5.6). Source failures are normally row-level
        (`unavailable`); one that escapes a tool is unexpected, hence INTERNAL, except the deadline."""
        return ErrorCode.DEADLINE if self.code == SourceErrorCode.DEADLINE else ErrorCode.INTERNAL


@dataclass(frozen=True)
class Deadline:
    """An absolute point on a monotonic clock. Build it from the run's remaining time, e.g.
    `Deadline.from_remaining(ctx.remaining_time())`."""

    expires_at: float
    clock: Callable[[], float] = field(default=time.monotonic, compare=False)

    @classmethod
    def after(cls, seconds: float, *, clock: Callable[[], float] = time.monotonic) -> Deadline:
        return cls(clock() + seconds, clock)

    @classmethod
    def from_remaining(
        cls, remaining_s: float | None, *, clock: Callable[[], float] = time.monotonic
    ) -> Deadline | None:
        """None (no deadline) when the run has none."""
        return None if remaining_s is None else cls.after(remaining_s, clock=clock)

    def remaining(self) -> float:
        return max(0.0, self.expires_at - self.clock())


@contextmanager
def record_source_telemetry() -> Iterator[SourceTelemetry]:
    """Collect the telemetry of every source request made in this context (and in tasks it starts)."""
    telemetry = SourceTelemetry()
    token = _telemetry.set(telemetry)
    try:
        yield telemetry
    finally:
        _telemetry.reset(token)


def parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Seconds to wait from a `Retry-After` header (delay-seconds or HTTP-date); None if absent/invalid."""
    if not value or not value.strip():
        return None
    value = value.strip()
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when.tzinfo is None:  # HTTP-dates are GMT
            when = when.replace(tzinfo=UTC)
        return max(0.0, (when - now).total_seconds())
    return seconds if seconds >= 0 and not math.isnan(seconds) else None


@dataclass
class _Failure:
    """A retryable outcome of one attempt."""

    code: SourceErrorCode
    detail: str
    retry_after: float | None = None


class SourceHttp:
    def __init__(
        self,
        db_path: Path,
        *,
        timeout_s: float = 10,
        max_retries: int = 2,
        concurrency: int = 5,
        max_retry_wait_s: float = 5,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.db_path = db_path
        self._timeout = timeout_s
        self._max_retries = max_retries
        self._max_retry_wait = max_retry_wait_s
        self._semaphore = asyncio.Semaphore(concurrency)
        self._transport = transport
        self._sleep = sleep
        self._now = now
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self.attempts = 0  # total HTTP attempts, observable in tests (no duplicated retry layers)

    # ------------------------------------------------------------------ requests

    async def post_json(
        self,
        url: str,
        form: dict[str, str],
        *,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None = None,
        deadline: Deadline | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST", url, data=form, retry_on_body=retry_on_body, deadline=deadline, source=source
        )

    async def get_json(
        self,
        url: str,
        params: dict[str, str],
        *,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None = None,
        deadline: Deadline | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "GET", url, params=params, retry_on_body=retry_on_body, deadline=deadline, source=source
        )

    async def _request(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None,
        deadline: Deadline | None,
        source: str | None,
    ) -> dict[str, Any]:
        """JSON object of a 200 response. `retry_on_body(body)` may return a reason to retry (e.g. an
        upstream server error reported inside HTTP 200). Raises SourceError with a typed code."""
        started_at, t0 = self._now(), time.perf_counter()
        retries: list[SourceRetry] = []
        attempts = 0
        status: int | None = None

        def telemetry(error: SourceError | None) -> SourceRequestTelemetry:
            entry = SourceRequestTelemetry(
                source=source,
                method=method,
                url=url,
                started_at=started_at,
                duration_ms=round((time.perf_counter() - t0) * 1000),
                attempts=attempts,
                retries=retries,
                status_code=status,
                ok=error is None,
                error_code=error.code if error else None,
                error=str(error) if error else None,
            )
            recorder = _telemetry.get()
            if recorder is not None:
                recorder.requests.append(entry)
            return entry

        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                while True:
                    budget = None if deadline is None else deadline.remaining()
                    if budget is not None and budget <= 0:
                        last = f" (last failure: {retries[-1].detail})" if retries else ""
                        raise SourceError(
                            f"no time left in the run for a request to {url}{last}",
                            code=SourceErrorCode.DEADLINE,
                        )
                    outcome, sent, status_now = await self._attempt(
                        client, method, url, data, params, retry_on_body, budget
                    )
                    attempts += sent
                    status = status_now if status_now is not None else status
                    if not isinstance(outcome, _Failure):
                        result = outcome
                        break
                    wait = self._retry_wait(outcome, attempts, deadline, url)
                    retries.append(
                        SourceRetry(
                            attempt=attempts,
                            reason=outcome.code,
                            detail=outcome.detail,
                            wait_ms=round(wait * 1000),
                        )
                    )
                    await self._sleep(wait)
        except SourceError as exc:
            if exc.status_code is None:
                exc.status_code = status
            exc.telemetry = telemetry(exc)
            raise
        telemetry(None)
        return result

    def _retry_wait(self, failure: _Failure, attempts: int, deadline: Deadline | None, url: str) -> float:
        """Seconds to wait before the next attempt, or SourceError when no retry is allowed."""
        if attempts > self._max_retries:
            raise SourceError(
                f"request failed after {attempts} attempts ({failure.detail})", code=failure.code
            )
        if failure.retry_after is not None:
            if failure.retry_after > self._max_retry_wait:
                raise SourceError(
                    f"{failure.detail}: Retry-After {failure.retry_after:g} s exceeds the "
                    f"{self._max_retry_wait:g} s retry wait limit; not retried",
                    code=failure.code,
                )
            wait = failure.retry_after
        else:
            wait = min(BACKOFF_BASE_S * 2 ** (attempts - 1), self._max_retry_wait)
        if deadline is not None and wait >= deadline.remaining():
            raise SourceError(
                f"retry of {url} abandoned: a {wait:g} s wait does not fit the run's remaining "
                f"{deadline.remaining():.2f} s (last failure: {failure.detail})",
                code=SourceErrorCode.DEADLINE,
            )
        return wait

    async def _attempt(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        data: dict[str, str] | None,
        params: dict[str, str] | None,
        retry_on_body: Callable[[dict[str, Any]], str | None] | None,
        budget: float | None,
    ) -> tuple[dict[str, Any] | _Failure, int, int | None]:
        """One attempt: (JSON body or retryable failure, attempts sent (0/1), HTTP status).
        Raises SourceError for non-retryable outcomes. `budget` bounds the semaphore wait + request."""
        sent = 0
        try:
            async with asyncio.timeout(budget), self._semaphore:
                sent = 1
                self.attempts += 1
                response = await client.request(method, url, data=data, params=params)
        except httpx.TimeoutException as exc:
            return _Failure(SourceErrorCode.TIMEOUT, f"{type(exc).__name__}: {exc}"), sent, None
        except httpx.TransportError as exc:
            return _Failure(SourceErrorCode.UNAVAILABLE, f"{type(exc).__name__}: {exc}"), sent, None
        except TimeoutError:  # the run deadline cut the semaphore wait or the request
            return _Failure(SourceErrorCode.TIMEOUT, "cut by the run deadline"), sent, None
        status = response.status_code
        if status in _RETRY_STATUS:
            code = SourceErrorCode.RATE_LIMITED if status == 429 else SourceErrorCode.UNAVAILABLE
            retry_after = parse_retry_after(response.headers.get("Retry-After"), self._now())
            return _Failure(code, f"HTTP {status}", retry_after), sent, status
        if status != 200:
            code = SourceErrorCode.REJECTED if 400 <= status < 500 else SourceErrorCode.UNAVAILABLE
            raise SourceError(f"HTTP {status} from {url}", code=code, status_code=status)
        try:
            body = response.json()
        except ValueError:
            raise SourceError(f"non-JSON response from {url}", status_code=status) from None
        if not isinstance(body, dict):
            raise SourceError(f"unexpected JSON shape from {url}", status_code=status)
        reason = retry_on_body(body) if retry_on_body else None
        if reason is not None:
            return _Failure(SourceErrorCode.UNAVAILABLE, reason), sent, status
        return body, sent, status

    # ------------------------------------------------------------------ de-duplication

    async def dedupe(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        """Concurrent identical requests share one in-flight call."""
        existing = self._inflight.get(key)
        if existing is not None:
            recorder = _telemetry.get()
            if recorder is not None:
                recorder.deduplicated += 1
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

    @staticmethod
    def record_cache(source: str, key: str, outcome: CacheOutcome) -> None:
        """Clients report how each cache lookup was resolved (trace: cache hits and misses)."""
        recorder = _telemetry.get()
        if recorder is not None:
            recorder.cache.append(SourceCacheEvent(source=source, key=key, outcome=outcome))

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
