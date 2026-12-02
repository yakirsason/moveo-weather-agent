"""All API, tool and agent contracts: the single schema source for the LLM, OpenAPI and TypeScript.

Design: docs/architecture.md §5. `Matrix` is the one strongly typed analytical result shape (D24).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# --------------------------------------------------------------------------- enums


class HazardCode(StrEnum):
    WNTW = "WNTW"  # Winter Weather
    CWAV = "CWAV"  # Cold Wave
    ISTM = "ISTM"  # Ice Storm
    IFLD = "IFLD"  # Inland Flooding
    CFLD = "CFLD"  # Coastal Flooding
    HRCN = "HRCN"  # Hurricane
    TRND = "TRND"  # Tornado
    HAIL = "HAIL"  # Hail
    SWND = "SWND"  # Strong Wind
    HWAV = "HWAV"  # Heat Wave


class Category(StrEnum):
    WINTER = "Winter"
    FLOOD = "Flood"
    HURRICANE = "Hurricane"
    SEVERE_STORM = "Severe Storm"
    HEAT = "Heat"


class Dimension(StrEnum):
    PHYSICAL_ASSET_RISK = "physical_asset_risk"
    DISRUPTION_EXPOSURE = "disruption_exposure"


class CellStatus(StrEnum):
    VALUE = "value"
    ZERO = "zero"  # FEMA "No Expected Annual Losses" or a reported 0: a real zero
    NOT_APPLICABLE = "not_applicable"  # FEMA "Not Applicable" (D10)
    INSUFFICIENT_DATA = "insufficient_data"  # FEMA "Insufficient Data": never 0 (D10)
    UNAVAILABLE = "unavailable"  # source failure or inconsistent source record


class MatrixKind(StrEnum):
    RANKING = "ranking"
    COMPARISON = "comparison"
    TIME_SERIES = "time_series"
    HUB_BREAKDOWN = "hub_breakdown"
    HUB_LIST = "hub_list"


class GroupBy(StrEnum):
    YEAR = "year"
    MONTH = "month"


class LimitationCode(StrEnum):
    """Texts live in the Metric Registry (metrics.LIMITATION_TEXT)."""

    BUILDING_INDEX_NOT_DISRUPTION = "BUILDING_INDEX_NOT_DISRUPTION"
    RELEASE_BASED_ESTIMATE = "RELEASE_BASED_ESTIMATE"
    COUNTY_LEVEL_PROXY = "COUNTY_LEVEL_PROXY"
    POTENTIAL_HAZARD_OVERLAP = "POTENTIAL_HAZARD_OVERLAP"
    NOT_APPLICABLE_COUNTED_AS_ZERO = "NOT_APPLICABLE_COUNTED_AS_ZERO"
    IFLD_DOMINANT = "IFLD_DOMINANT"
    INCOMPLETE_DATA = "INCOMPLETE_DATA"
    DESCRIPTIVE_NOT_TREND = "DESCRIPTIVE_NOT_TREND"
    MODELLED_WEATHER = "MODELLED_WEATHER"
    PARTIAL_COVERAGE = "PARTIAL_COVERAGE"  # [M3] some days of a weather period have no value yet


Region = Literal["Northeast", "Midwest", "South", "West"]
FipsCode = Annotated[str, Field(pattern=r"^\d{5}$")]
HubId = Annotated[str, Field(pattern=r"^[a-z0-9_]+$", max_length=40)]

# --------------------------------------------------------------------------- hubs


class Hub(BaseModel):
    """A distribution hub in the Hub Registry."""

    hub_id: HubId
    name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    county_fips: FipsCode
    county_name: str
    state: str = Field(pattern=r"^[A-Z]{2}$")
    census_region: Region
    census_division: str
    timezone: str
    status: Literal["active", "archived"] = "active"
    revision: int = Field(1, ge=1)


class HubSnapshot(BaseModel):
    """Immutable copy of a hub stored inside evidence, so later hub edits never change history."""

    hub_id: HubId
    revision: int
    name: str
    lat: float
    lon: float
    county_fips: FipsCode
    county_name: str
    state: str
    census_region: Region


# --------------------------------------------------------------------------- source data (normalised)


class FemaHazardValues(BaseModel):
    """One hazard of one county, normalised from FEMA NRI with the D10 status mapping."""

    status: CellStatus
    alrb: float | None = None  # building expected annual loss rate, fraction per year
    ealb: float | None = None  # building expected annual loss, USD per year
    expb: float | None = None  # building exposure, USD
    afreq: float | None = None  # annualized frequency (unit depends on the hazard)
    ealr_label: str | None = None


class FemaCountyRecord(BaseModel):
    stcofips: FipsCode
    county: str
    state: str
    nri_version: str
    building_value: float
    hazards: dict[HazardCode, FemaHazardValues]


class WeatherVariable(StrEnum):
    """[M3] The 7 Open-Meteo archive daily variables, always requested together (one request per hub)."""

    SNOWFALL_SUM = "snowfall_sum"  # cm
    TEMPERATURE_2M_MIN = "temperature_2m_min"  # deg C
    TEMPERATURE_2M_MAX = "temperature_2m_max"  # deg C
    PRECIPITATION_SUM = "precipitation_sum"  # mm
    RAIN_SUM = "rain_sum"  # mm
    WIND_SPEED_10M_MAX = "wind_speed_10m_max"  # km/h
    WIND_GUSTS_10M_MAX = "wind_gusts_10m_max"  # km/h


class DailyWeather(BaseModel):
    """[M3] Normalised Open-Meteo ERA5 daily series for one location (hub timezone). `None` = no value
    (e.g. the ~5-day ERA5 delay): it reduces coverage and is never treated as 0 (D10)."""

    grid_lat: float
    grid_lon: float
    elevation_m: float | None = None
    timezone: str
    model: str = "era5"
    dates: list[date]
    values: dict[WeatherVariable, list[float | None]]

    @model_validator(mode="after")
    def _aligned(self) -> DailyWeather:
        if set(self.values) != set(WeatherVariable):
            raise ValueError("every weather variable must be present")
        if any(len(v) != len(self.dates) for v in self.values.values()):
            raise ValueError("weather arrays are not aligned with dates")
        if any(b <= a for a, b in zip(self.dates, self.dates[1:], strict=False)):
            raise ValueError("weather dates must be strictly increasing")
        return self


class WeatherAvailability(BaseModel):
    """[M3] Result of `OpenMeteoClient.check_availability` (reused by hub onboarding, M7)."""

    available: bool
    grid_lat: float | None = None
    grid_lon: float | None = None
    elevation_m: float | None = None
    timezone: str | None = None
    checked_start: date
    checked_end: date
    valid_days: int = Field(0, ge=0)
    expected_days: int = Field(0, ge=0)
    reason: str | None = None


# --------------------------------------------------------------------------- Matrix (D24)


class PeriodRange(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> PeriodRange:
        if self.end < self.start:
            raise ValueError("period end is before start")
        return self


class Coverage(BaseModel):
    valid_days: int = Field(ge=0)
    expected_days: int = Field(ge=0)


class SourceRef(BaseModel):
    name: str
    dataset_version: str | None = None
    url: str
    accessed_at: datetime | None = None
    attribution_text: str
    stale: bool = False


class Column(BaseModel):
    key: str
    metric_id: str
    label: str
    unit: str
    dimension: Dimension
    hazard: HazardCode | None = None
    category: Category | None = None
    period: PeriodRange | None = None
    group_by: GroupBy | None = None
    source: str
    dataset_version: str | None = None
    decimals: int = Field(4, ge=0, le=10)


class Cell(BaseModel):
    value: float | None = None
    status: CellStatus
    coverage: Coverage | None = None
    value_date: date | None = None  # [M3] day of an extreme (e.g. maximum_wind_gust)

    @model_validator(mode="after")
    def _status_matches_value(self) -> Cell:
        if self.status == CellStatus.VALUE and self.value is None:
            raise ValueError("status 'value' requires a value")
        if self.status == CellStatus.ZERO and self.value != 0:
            raise ValueError("status 'zero' requires value 0")
        if self.status in (CellStatus.NOT_APPLICABLE, CellStatus.INSUFFICIENT_DATA, CellStatus.UNAVAILABLE):
            if self.value is not None:
                raise ValueError(f"status '{self.status}' must not carry a value")
        return self


class Row(BaseModel):
    hub_id: HubId
    hub_name: str
    hazard: HazardCode | None = None
    period_label: str | None = None
    rank: int | None = Field(None, ge=1)
    tied_with: list[str] = Field(default_factory=list)
    cells: dict[str, Cell]


class Exclusion(BaseModel):
    hub_id: HubId
    reason: str = Field(min_length=1)


class DominantHazard(BaseModel):
    hazard: HazardCode
    share: float = Field(ge=0, le=1)


class RankingContext(BaseModel):
    kind: Literal[MatrixKind.RANKING] = MatrixKind.RANKING
    sort_column: str
    order: Literal["desc", "asc"] = "desc"
    limit: int | None = Field(None, ge=1)
    dominant: dict[str, DominantHazard] = Field(default_factory=dict)  # hub_id -> dominant hazard


class HubListContext(BaseModel):
    kind: Literal[MatrixKind.HUB_LIST] = MatrixKind.HUB_LIST
    region: Region | None = None


class ComparisonContext(BaseModel):  # completed in M2
    kind: Literal[MatrixKind.COMPARISON] = MatrixKind.COMPARISON


class SeriesStats(BaseModel):
    """[M3] Descriptive statistics of one hub x column series. Descriptive only, never a trend
    (limitation DESCRIPTIVE_NOT_TREND). Buckets without a value are skipped."""

    hub_id: HubId
    column: str
    periods_with_value: int = Field(ge=0)
    first_label: str | None = None
    first: float | None = None
    last_label: str | None = None
    last: float | None = None
    change: float | None = None  # last - first
    min: float | None = None
    min_label: str | None = None
    max: float | None = None
    max_label: str | None = None


class TimeSeriesContext(BaseModel):  # completed in M3
    kind: Literal[MatrixKind.TIME_SERIES] = MatrixKind.TIME_SERIES
    group_by: GroupBy
    period_labels: list[str] = Field(default_factory=list)  # [M3] bucket labels in order
    period_stats: list[SeriesStats] = Field(default_factory=list)  # [M3] one per hub x column


class HubBreakdownContext(BaseModel):  # completed in M2
    kind: Literal[MatrixKind.HUB_BREAKDOWN] = MatrixKind.HUB_BREAKDOWN
    hub_id: HubId


MatrixContext = Annotated[
    RankingContext | HubListContext | ComparisonContext | TimeSeriesContext | HubBreakdownContext,
    Field(discriminator="kind"),
]


class Matrix(BaseModel):
    """The single typed analytical result (D24). `evidence_id` is assigned when stored."""

    evidence_id: str | None = None
    kind: MatrixKind
    columns: list[Column]
    rows: list[Row]
    context: MatrixContext
    excluded: list[Exclusion] = Field(default_factory=list)
    limitation_codes: list[LimitationCode] = Field(default_factory=list)
    hub_snapshots: list[HubSnapshot] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    generated_at: datetime

    @model_validator(mode="after")
    def _invariants(self) -> Matrix:
        if self.context.kind != self.kind:
            raise ValueError("context kind does not match matrix kind")
        keys = {c.key for c in self.columns}
        if len(keys) != len(self.columns):
            raise ValueError("duplicate column keys")
        for row in self.rows:
            unknown = set(row.cells) - keys
            if unknown:
                raise ValueError(f"row {row.hub_id} has cells for unknown columns {sorted(unknown)}")
            if row.rank is not None and self.kind != MatrixKind.RANKING:
                raise ValueError("rank is only allowed in ranking matrices")
            if row.period_label is not None and self.kind != MatrixKind.TIME_SERIES:
                raise ValueError("period_label is only allowed in time_series matrices")
        return self


# --------------------------------------------------------------------------- tool requests (LLM -> app)


class RelativePeriod(StrEnum):
    """[M3] Relative period tokens, resolved on the server against the clock (A7)."""

    LAST_CALENDAR_YEAR = "last_calendar_year"
    YEAR_TO_DATE = "year_to_date"
    LAST_N_YEARS = "last_n_years"  # the last n COMPLETE calendar years
    LAST_N_DAYS = "last_n_days"  # the n days ending yesterday


class PeriodSpec(BaseModel):
    """[M3] A weather period: explicit inclusive ISO dates OR a relative token (never both)."""

    start: date | None = Field(None, description="Inclusive start date (with 'end'), e.g. 2024-01-01")
    end: date | None = Field(None, description="Inclusive end date (with 'start'), e.g. 2024-12-31")
    relative: RelativePeriod | None = Field(
        None, description="Relative period resolved by the server instead of explicit dates"
    )
    n: int | None = Field(None, ge=1, description="Required for last_n_years / last_n_days")

    @model_validator(mode="after")
    def _one_form(self) -> PeriodSpec:
        explicit = self.start is not None or self.end is not None
        if explicit and self.relative is not None:
            raise ValueError("give either start/end dates or a relative period, not both")
        if explicit:
            if self.start is None or self.end is None:
                raise ValueError("explicit periods need both 'start' and 'end'")
            if self.end < self.start:
                raise ValueError("period 'end' is before 'start'")
            if self.n is not None:
                raise ValueError("'n' is only used with last_n_years / last_n_days")
            return self
        if self.relative is None:
            raise ValueError("a period needs start/end dates or a relative token")
        needs_n = self.relative in (RelativePeriod.LAST_N_YEARS, RelativePeriod.LAST_N_DAYS)
        if needs_n and self.n is None:
            raise ValueError(f"'{self.relative.value}' needs 'n'")
        if not needs_n and self.n is not None:
            raise ValueError(f"'{self.relative.value}' does not take 'n'")
        return self


class MetricRequest(BaseModel):
    metric_id: str = Field(description="Metric id from the catalog, e.g. 'aggregate_building_loss_rate'")
    hazard: HazardCode | None = Field(None, description="Required for per-hazard metrics")
    category: Category | None = Field(None, description="Optional hazard category for aggregate metrics")
    period: PeriodSpec | None = Field(
        None, description="Required for weather metrics; not allowed for FEMA (release-based) metrics"
    )


class HubSelector(BaseModel):
    hub_ids: list[HubId] | None = Field(None, description="Specific hubs; omit for all active hubs")
    region: Region | None = Field(None, description="US Census region filter")


# --------------------------------------------------------------------------- final response (LLM -> app)


class SortSpec(BaseModel):
    column: str
    order: Literal["desc", "asc"] = "desc"


class TableComponent(BaseModel):
    """Render an evidence result as a table. References only - never numbers."""

    type: Literal["table"] = "table"
    evidence_id: str = Field(description="Evidence id returned by a tool, e.g. 'E1'")
    columns: list[str] | None = Field(None, description="Subset of column keys to show")
    top_n: int | None = Field(None, ge=1, description="Show only the first N rows")
    sort: SortSpec | None = None
    hub_ids: list[HubId] | None = Field(None, description="Show only these hubs")
    title: str | None = None


# Extension point: M4/M6 add bar_chart, line_chart, metric_cards and breakdown as a discriminated
# union on `type`. In M1 the only component is the table.
Component = TableComponent


class AgentAnswer(BaseModel):
    """Final structured answer. Numbers shown to users come from the referenced evidence only."""

    answer: str = Field(min_length=1, description="Markdown explanation for the user")
    evidence_ids: list[str] = Field(description="Every evidence id the answer relies on")
    components: list[Component] = Field(default_factory=list, max_length=4)
    caveats: list[str] = Field(default_factory=list, max_length=5)
    premise_check: str | None = Field(None, description="Set when the user's assumption is not supported")


# --------------------------------------------------------------------------- run view (app -> UI)


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class EventKind(StrEnum):
    MODEL_REQUEST = "model_request"
    TOOL_CALL = "tool_call"
    TOOL_VALIDATION = "tool_validation"
    OUTPUT_REPAIR = "output_repair"
    FALLBACK = "fallback"
    RUN_ERROR = "run_error"


class EventStatus(StrEnum):
    OK = "ok"
    REJECTED = "rejected"
    ERROR = "error"
    REUSED = "reused"


class ErrorCode(StrEnum):
    DEADLINE = "DEADLINE"
    LIMIT = "LIMIT"
    PROVIDER = "PROVIDER"
    OUTPUT_INVALID = "OUTPUT_INVALID"
    INTERNAL = "INTERNAL"


class ResolvedColumn(BaseModel):
    key: str
    label: str
    unit: str
    decimals: int


class ResolvedRow(BaseModel):
    hub_id: str
    hub_name: str
    rank: int | None = None
    tied_with: list[str] = Field(default_factory=list)
    dominant_hazard: HazardCode | None = None
    dominant_share: float | None = None
    cells: dict[str, Cell]


class ResolvedTable(BaseModel):
    type: Literal["table"] = "table"
    title: str
    evidence_id: str
    columns: list[ResolvedColumn]
    rows: list[ResolvedRow]
    excluded: list[Exclusion] = Field(default_factory=list)


class LimitationView(BaseModel):
    code: LimitationCode
    text: str


class TraceEvent(BaseModel):
    seq: int
    kind: EventKind
    name: str | None = None
    status: EventStatus
    started_at: datetime | None = None
    duration_ms: int | None = None
    detail: str | None = None
    evidence_id: str | None = None


class UsageView(BaseModel):
    model_id: str | None = None
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


class TraceView(BaseModel):
    events: list[TraceEvent] = Field(default_factory=list)
    usage: UsageView | None = None
    duration_ms: int | None = None


class RunError(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool


class RunView(BaseModel):
    run_id: str
    conversation_id: str
    seq: int
    user_text: str
    status: RunStatus
    answer_markdown: str | None = None
    premise_check: str | None = None
    caveats: list[str] = Field(default_factory=list)
    components: list[ResolvedTable] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    limitations: list[LimitationView] = Field(default_factory=list)
    trace: TraceView = Field(default_factory=TraceView)
    error: RunError | None = None


# --------------------------------------------------------------------------- API


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    model_id: str
    api_key_configured: bool


class Conversation(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(None, max_length=200)


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


# --------------------------------------------------------------------------- [M5] source reliability
# Typed outcome and telemetry of outbound source requests (sources/http.py). Not part of the HTTP API
# yet; M5b turns them into Analysis Trace events (QA-09).


class SourceErrorCode(StrEnum):
    """Why a source request failed (docs/architecture.md §5.6). Run-level mapping: SOURCE_DEADLINE ->
    `ErrorCode.DEADLINE`; any other source failure is row-level (`unavailable`), never a run error."""

    TIMEOUT = "SOURCE_TIMEOUT"  # every attempt timed out
    RATE_LIMITED = "SOURCE_RATE_LIMITED"  # HTTP 429 (or a Retry-After longer than the retry wait limit)
    UNAVAILABLE = "SOURCE_UNAVAILABLE"  # 5xx, connection failure, upstream server error in a 200 body
    REJECTED = "SOURCE_REJECTED"  # non-retryable 4xx (or an upstream client error in a 200 body)
    INVALID_RESPONSE = "SOURCE_INVALID_RESPONSE"  # non-JSON, wrong shape, failed validation
    DEADLINE = "SOURCE_DEADLINE"  # the run's remaining time cannot fit another attempt or wait


class CacheOutcome(StrEnum):
    HIT = "hit"  # fresh cached entry used, no request
    MISS = "miss"  # nothing cached, fetched
    EXPIRED = "expired"  # cached entry past `fresh_until`, re-fetched
    STALE_SERVED = "stale_served"  # re-fetch failed, the expired entry was served (flagged stale)


class SourceRetry(BaseModel):
    attempt: int  # 1-based attempt that failed and was retried
    reason: SourceErrorCode
    detail: str
    wait_ms: int  # backoff or Retry-After wait before the next attempt


class SourceRequestTelemetry(BaseModel):
    """One logical source request (all of its attempts)."""

    source: str | None = None  # e.g. "fema_nri", "openmeteo_archive"
    method: str
    url: str  # without the query string
    started_at: datetime
    duration_ms: int
    attempts: int  # HTTP attempts actually sent (0 when the deadline left no time)
    retries: list[SourceRetry] = Field(default_factory=list)
    status_code: int | None = None  # of the last response, if any
    ok: bool
    error_code: SourceErrorCode | None = None
    error: str | None = None


class SourceCacheEvent(BaseModel):
    source: str
    key: str
    outcome: CacheOutcome


class SourceTelemetry(BaseModel):
    """Everything source-related recorded within one `record_source_telemetry()` scope (one run)."""

    requests: list[SourceRequestTelemetry] = Field(default_factory=list)
    cache: list[SourceCacheEvent] = Field(default_factory=list)
    deduplicated: int = 0  # requests that joined another caller's identical in-flight request

    @property
    def attempts(self) -> int:
        return sum(r.attempts for r in self.requests)

    @property
    def retries(self) -> int:
        return sum(len(r.retries) for r in self.requests)

    @property
    def failures(self) -> int:
        return sum(1 for r in self.requests if not r.ok)

    def cache_count(self, outcome: CacheOutcome) -> int:
        return sum(1 for c in self.cache if c.outcome == outcome)
