"""Application settings, read from the process environment and `backend/.env`.

The API key is held as a `SecretStr` and never appears in reprs, logs, traces or API responses.
Process environment variables override values from the `.env` file.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"

ThinkingLevel = Literal["MINIMAL", "LOW", "MEDIUM", "HIGH"]
AccessMode = Literal["open", "token_required", "token_not_configured"]  # contracts.HealthResponse.access


class Settings(BaseModel):
    """All runtime configuration. Every limit is configurable (D21, A6)."""

    model_id: str = "google:gemini-3.6-flash"  # D71 (was D66 3.8-flash MEDIUM): owner default
    google_api_key: SecretStr | None = None
    # D67: evaluation-only second provider; never printed or traced (see redacted())
    anthropic_api_key: SecretStr | None = None
    thinking_level: ThinkingLevel | None = "LOW"  # D71 (None = model default)
    model_max_retries: int = Field(2, ge=0)
    request_limit: int = Field(10, ge=1)
    tool_calls_limit: int = Field(24, ge=1)
    run_deadline_s: float = Field(90, gt=0)
    source_timeout_s: float = Field(10, gt=0)
    source_max_retries: int = Field(2, ge=0)
    source_concurrency: int = Field(5, ge=1)
    source_max_retry_wait_s: float = Field(5, gt=0)  # [M5] longest Retry-After / backoff wait honoured
    # Matrix size bounds. Never derived from the initial hub count: users add hubs (P3).
    max_matrix_hubs: int = Field(50, ge=1)
    max_metric_columns: int = Field(8, ge=1)
    model_rows_cap: int = Field(20, ge=1)  # rows sent to the model per result (full matrix is stored)
    max_weather_years: int = Field(30, ge=1)  # [M3] longest weather period per request
    max_group_months: int = Field(60, ge=1)  # [M3] longest period for group_by=month
    db_path: Path = BACKEND_DIR / "data" / "app.db"
    today_override: date | None = None
    alerts_file: Path = BACKEND_DIR / "alerts.json"  # [D70] alert rules (bonus A1)
    # ----- single-container deployment (M9a, docs/deploy.md); every default keeps local development unchanged
    # Built frontend (frontend/dist) served at `/` with SPA fallback; None = API only (dev uses Vite).
    static_dir: Path | None = None
    # Optional access gate: when set, every route except /api/health needs HTTP Basic auth with this value as
    # the password (any user name). Off by default; recommended before any public URL (paid model calls).
    access_token: SecretStr | None = None
    # [M9, D72] Fail closed: when true and ACCESS_TOKEN is unset or empty, every route except /api/health
    # returns 503 (a deployment never opens up because a secret is missing). Off by default (local dev).
    require_access_token: bool = False
    api_docs: bool = True  # /docs, /redoc and /openapi.json (the container turns them off)
    max_request_bytes: int = Field(64 * 1024, ge=1024)  # larger request bodies get 413

    @property
    def provider(self) -> str:
        """The provider prefix of `model_id` ('google', 'anthropic', 'function')."""
        return self.model_id.split(":", 1)[0]

    @property
    def api_key_configured(self) -> bool:
        """Whether the key of the configured model's provider is set (D67: Anthropic for evaluation runs)."""
        key = self.anthropic_api_key if self.provider == "anthropic" else self.google_api_key
        return key is not None and bool(key.get_secret_value())

    @property
    def access_mode(self) -> AccessMode:
        """The access gate as /api/health reports it (never the token): open, token_required, or
        token_not_configured (REQUIRE_ACCESS_TOKEN without a token: every other route returns 503)."""
        if self.access_token is not None and self.access_token.get_secret_value():
            return "token_required"
        return "token_not_configured" if self.require_access_token else "open"

    def redacted(self) -> dict:
        """Safe-to-print view: keys are reported only as configured / not configured."""
        secrets = ("google_api_key", "anthropic_api_key", "access_token")
        data = self.model_dump(mode="json", exclude=set(secrets))
        for name in secrets:
            key = getattr(self, name)
            data[name] = "***configured***" if key is not None and key.get_secret_value() else None
        return data


class ModelPrice(BaseModel):
    """Standard-tier token prices of one model, USD per million tokens."""

    model_config = ConfigDict(frozen=True)
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cache_read_per_mtok: Decimal | None = None  # None: cached input is billed at the input price
    cache_write_per_mtok: Decimal | None = None  # None: cache writes are billed at the input price (Gemini)


# [M5] Price table for estimated cost (QA-09), keyed by model name without the provider prefix. Single
# source of truth: the values are the `genai-prices` data (0.2.5, installed with pydantic-ai-slim 2.77.0)
# that Pydantic AI used for `usage.cost` in the M0 compat report (backend/reports/compat-*.json);
# tests/test_usage.py fails if the two diverge. Unknown models (scripted/test) have no estimate.
MODEL_PRICES: Mapping[str, ModelPrice] = {
    "gemini-4-hydrogen": ModelPrice(
        input_per_mtok=Decimal("1.5"), output_per_mtok=Decimal("7.5"), cache_read_per_mtok=Decimal("0.075")
    ),
    # D65: the previous default model (comparison runs)
    "gemini-3.5-flash-lite": ModelPrice(
        input_per_mtok=Decimal("0.3"), output_per_mtok=Decimal("2.5"), cache_read_per_mtok=Decimal("0.03")
    ),
    # D66: the application default model. Official Gemini API pricing (aistudio.google.com/docs/pricing),
    # valid through 2026-12-31; it doubles from 2027-01-01 ($1.50 in / $7.50 out / $0.15 cache). Output
    # includes thinking tokens.
    "gemini-3.8-flash": ModelPrice(
        input_per_mtok=Decimal("0.75"), output_per_mtok=Decimal("3.75"), cache_read_per_mtok=Decimal("0.075")
    ),
    # Model comparison runs (owner, 2026-12-02); not defaults. Prices from genai-prices (drift-tested).
    "gemini-3.6-flash": ModelPrice(
        input_per_mtok=Decimal("0.75"), output_per_mtok=Decimal("3.75"), cache_read_per_mtok=Decimal("0.075")
    ),
    "gemini-3.1-flash-lite": ModelPrice(
        input_per_mtok=Decimal("0.25"), output_per_mtok=Decimal("1.5"), cache_read_per_mtok=Decimal("0.025")
    ),
    # D67: Anthropic models for evaluation runs only (Gemini stays the application default). Standard-tier
    # first-party prices for prompts up to 100K tokens (every request here is far below that; Haiku 5.5 costs
    # more above it), from the Claude API reference and genai-prices (drift-tested at a 10K-token prompt).
    # Cache writes (5-minute) are 1.25x input; cache reads 0.1x.
    "claude-haiku-5-5": ModelPrice(
        input_per_mtok=Decimal("0.10"),
        output_per_mtok=Decimal("0.50"),
        cache_read_per_mtok=Decimal("0.01"),
        cache_write_per_mtok=Decimal("0.125"),
    ),
    "claude-sonnet-5-5": ModelPrice(
        input_per_mtok=Decimal("2"),
        output_per_mtok=Decimal("10"),
        cache_read_per_mtok=Decimal("0.10"),
        cache_write_per_mtok=Decimal("2.5"),
    ),
    "claude-opus-5-5": ModelPrice(
        input_per_mtok=Decimal("4"),
        output_per_mtok=Decimal("20"),
        cache_read_per_mtok=Decimal("0.20"),
        cache_write_per_mtok=Decimal("5"),
    ),
}


# environment variable -> Settings field
_ENV_FIELDS = {
    "MODEL_ID": "model_id",
    "GOOGLE_API_KEY": "google_api_key",
    "ANTHROPIC_API_KEY": "anthropic_api_key",
    "THINKING_LEVEL": "thinking_level",
    "MODEL_MAX_RETRIES": "model_max_retries",
    "REQUEST_LIMIT": "request_limit",
    "TOOL_CALLS_LIMIT": "tool_calls_limit",
    "RUN_DEADLINE_S": "run_deadline_s",
    "SOURCE_TIMEOUT_S": "source_timeout_s",
    "SOURCE_MAX_RETRIES": "source_max_retries",
    "SOURCE_CONCURRENCY": "source_concurrency",
    "SOURCE_MAX_RETRY_WAIT_S": "source_max_retry_wait_s",
    "MAX_MATRIX_HUBS": "max_matrix_hubs",
    "MAX_METRIC_COLUMNS": "max_metric_columns",
    "MODEL_ROWS_CAP": "model_rows_cap",
    "MAX_WEATHER_YEARS": "max_weather_years",
    "MAX_GROUP_MONTHS": "max_group_months",
    "DB_PATH": "db_path",
    "TODAY_OVERRIDE": "today_override",
    "ALERTS_FILE": "alerts_file",
    "STATIC_DIR": "static_dir",
    "ACCESS_TOKEN": "access_token",
    "REQUIRE_ACCESS_TOKEN": "require_access_token",
    "API_DOCS": "api_docs",
    "MAX_REQUEST_BYTES": "max_request_bytes",
}


def read_env_file(path: Path) -> dict[str, str]:
    """Minimal `.env` parser: KEY=VALUE lines, `#` comments, optional `export`, optional quotes."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def load_settings(environ: Mapping[str, str] | None = None, env_file: Path = ENV_FILE) -> Settings:
    merged = {**read_env_file(env_file), **dict(os.environ if environ is None else environ)}
    # Pydantic AI's Google provider also accepts the legacy GEMINI_API_KEY name.
    if not merged.get("GOOGLE_API_KEY") and merged.get("GEMINI_API_KEY"):
        merged["GOOGLE_API_KEY"] = merged["GEMINI_API_KEY"]
    data: dict[str, str] = {}
    for env_name, field in _ENV_FIELDS.items():
        value = merged.get(env_name, "").strip()
        if value:  # empty values mean "not set"
            data[field] = value.upper() if env_name == "THINKING_LEVEL" else value
    return Settings(**data)
