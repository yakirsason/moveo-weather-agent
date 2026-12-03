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
    # M2 (additive)
    COUNTY_DOLLAR_SCALE = "COUNTY_DOLLAR_SCALE"
    FREQUENCY_BASIS_DIFFERS = "FREQUENCY_BASIS_DIFFERS"
    NOT_APPLICABLE_HAZARD = "NOT_APPLICABLE_HAZARD"
    NOT_COMPARABLE_COVERAGE = "NOT_COMPARABLE_COVERAGE"  # D34
    PERIOD_CLIPPED = "PERIOD_CLIPPED"  # D33


class SourceErrorCode(StrEnum):
    """Why a source request failed (docs/architecture.md §5.6). Run-level mapping: SOURCE_DEADLINE ->
    `ErrorCode.DEADLINE`; any other source failure is row-level (`unavailable`), never a run error."""

    TIMEOUT = "SOURCE_TIMEOUT"  # every attempt timed out
    RATE_LIMITED = "SOURCE_RATE_LIMITED"  # HTTP 429 (or a Retry-After longer than the retry wait limit)
    UNAVAILABLE = "SOURCE_UNAVAILABLE"  # 5xx, connection failure, upstream server error in a 200 body
    REJECTED = "SOURCE_REJECTED"  # non-retryable 4xx (or an upstream client error in a 200 body)
    INVALID_RESPONSE = "SOURCE_INVALID_RESPONSE"  # non-JSON, wrong shape, failed validation
    DEADLINE = "SOURCE_DEADLINE"  # the run's remaining time cannot fit another attempt or wait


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
    period: PeriodRange | None = None  # effective period (after clipping)
    requested_period: PeriodRange | None = None  # D33: set when the requested period was clipped
    group_by: GroupBy | None = None
    source: str
    dataset_version: str | None = None
    decimals: int = Field(4, ge=0, le=10)


class Cell(BaseModel):
    value: float | None = None
    status: CellStatus
    coverage: Coverage | None = None
    value_date: date | None = None  # [M3] day of an extreme (e.g. maximum_wind_gust)
    # [M5b, QA-17] set on an `unavailable` cell when the source request for this hub failed (retry later),
    # as opposed to a source that answered without data for the period
    source_error: SourceErrorCode | None = None

    @model_validator(mode="after")
    def _status_matches_value(self) -> Cell:
        if self.status == CellStatus.VALUE and self.value is None:
            raise ValueError("status 'value' requires a value")
        if self.status == CellStatus.ZERO and self.value != 0:
            raise ValueError("status 'zero' requires value 0")
        if self.status in (CellStatus.NOT_APPLICABLE, CellStatus.INSUFFICIENT_DATA, CellStatus.UNAVAILABLE):
            if self.value is not None:
                raise ValueError(f"status '{self.status}' must not carry a value")
        if self.source_error is not None and self.status != CellStatus.UNAVAILABLE:
            raise ValueError("source_error is only set on an 'unavailable' cell")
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
    # D34: the hub's values (with coverage) stay visible even when it is not ranked or filtered in
    cells: dict[str, Cell] = Field(default_factory=dict)


class DominantHazard(BaseModel):
    hazard: HazardCode
    share: float = Field(ge=0, le=1)


class RankAmongHubs(BaseModel):
    """Competition rank (1, 2, 2, 4) of one hub among the hubs that have a comparable value."""

    rank: int | None = Field(None, ge=1)  # None: this hub has no comparable value
    of: int = Field(ge=0)  # number of hubs with a comparable value
    tied_with: list[str] = Field(default_factory=list)


class RankingContext(BaseModel):
    kind: Literal[MatrixKind.RANKING] = MatrixKind.RANKING
    sort_column: str
    order: Literal["desc", "asc"] = "desc"
    limit: int | None = Field(None, ge=1)
    dominant: dict[str, DominantHazard] = Field(default_factory=dict)  # hub_id -> dominant hazard
    filters: list[MetricFilter] = Field(default_factory=list)  # M2: numeric filters applied before ranking
    ranked_count: int | None = Field(None, ge=0)  # hubs that received a rank (before `limit`)


class HubListContext(BaseModel):
    kind: Literal[MatrixKind.HUB_LIST] = MatrixKind.HUB_LIST
    region: Region | None = None


class ComparisonContext(BaseModel):
    kind: Literal[MatrixKind.COMPARISON] = MatrixKind.COMPARISON
    filters: list[MetricFilter] = Field(default_factory=list)
    # column key -> hub ids with the highest value in that column (several on an exact tie)
    highest: dict[str, list[str]] = Field(default_factory=dict)
    # aggregate column key -> hub_id -> dominant hazard of that hub's aggregate
    dominant: dict[str, dict[str, DominantHazard]] = Field(default_factory=dict)
    # D34: column key -> hubs whose value is shown but not comparable (coverage); never in `highest`
    not_comparable: dict[str, list[str]] = Field(default_factory=dict)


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
    filters: list[MetricFilter] = Field(default_factory=list)  # [M2] numeric filters applied first


class HubBreakdownContext(BaseModel):
    """Rows are the 10 hazards of one hub. Ranks are computed among `peer_hub_ids` (all active hubs)."""

    kind: Literal[MatrixKind.HUB_BREAKDOWN] = MatrixKind.HUB_BREAKDOWN
    hub_id: HubId
    index: Cell | None = None  # aggregate building-loss index of the hub, $ per $1M/yr (D79; %/yr before)
    index_rank: RankAmongHubs | None = None
    dominant: DominantHazard | None = None
    shares: dict[HazardCode, float] = Field(default_factory=dict)  # share of the index (0..1); N/A -> 0
    category_totals: dict[Category, Cell] = Field(default_factory=dict)  # category building-loss index
    hazard_ranks: dict[HazardCode, RankAmongHubs] = Field(default_factory=dict)  # building_loss_rate rank
    peer_hub_ids: list[str] = Field(default_factory=list)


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
    LAST_N_YEARS_TO_DATE = (
        "last_n_years_to_date"  # D31: n calendar years ending with the current year to date
    )


class PeriodSpec(BaseModel):
    """[M3] A weather period: explicit inclusive ISO dates OR a relative token (never both)."""

    start: date | None = Field(None, description="Inclusive start date (with 'end'), e.g. 2024-01-01")
    end: date | None = Field(None, description="Inclusive end date (with 'start'), e.g. 2024-12-31")
    relative: RelativePeriod | None = Field(
        None, description="Relative period resolved by the server instead of explicit dates"
    )
    n: int | None = Field(
        None, ge=1, description="Required for last_n_years / last_n_days / last_n_years_to_date"
    )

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
        needs_n = self.relative in (
            RelativePeriod.LAST_N_YEARS,
            RelativePeriod.LAST_N_DAYS,
            RelativePeriod.LAST_N_YEARS_TO_DATE,
        )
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


class MetricFilter(BaseModel):
    """Keep only hubs whose value of `metric` satisfies `op value`; the others are listed as excluded."""

    metric: MetricRequest
    op: Literal["gt", "gte", "lt", "lte"] = Field(description="gt >, gte >=, lt <, lte <=")
    value: float = Field(allow_inf_nan=False, description="Threshold, in the metric's unit")


class HubSelector(BaseModel):
    hub_ids: list[HubId] | None = Field(None, description="Specific hubs; omit for all active hubs")
    region: Region | None = Field(None, description="US Census region filter")
    filters: list[MetricFilter] | None = Field(
        None, max_length=4, description="Optional numeric thresholds; every filter must hold"
    )


# --------------------------------------------------------------------------- final response (LLM -> app)


class SortSpec(BaseModel):
    column: str
    order: Literal["desc", "asc"] = "desc"


ComponentType = Literal["table", "bar_chart", "line_chart", "metric_cards", "breakdown"]


class TableComponent(BaseModel):
    """Show an evidence result as a component. References and view options only - never numbers.

    One shape for every component type (docs/architecture.md §5.4); the class name is kept from M1 so the
    schema stays additive. Compatibility (line_chart needs a time_series result, breakdown a hub_breakdown
    result) is checked by the output validator via `presentation.component_problem`."""

    type: ComponentType = Field(
        "table",
        description=(
            "table: any result; bar_chart: compare hubs or periods; line_chart: time_series results only; "
            "metric_cards: a few headline values; breakdown: hub_breakdown results only (hazard shares)"
        ),
    )
    evidence_id: str = Field(description="Evidence id returned by a tool, e.g. 'E1'")
    columns: list[str] | None = Field(None, description="Subset of column keys to show")
    top_n: int | None = Field(None, ge=1, description="Show only the first N rows")
    sort: SortSpec | None = None
    hub_ids: list[HubId] | None = Field(None, description="Show only these hubs")
    title: str | None = None


# M6: one component shape whose `type` selects table, bar_chart, line_chart, metric_cards or breakdown.
Component = TableComponent


class AgentAnswer(BaseModel):
    """Final structured answer. Numbers shown to users come from the referenced evidence only."""

    answer: str = Field(min_length=1, description="Markdown explanation for the user")
    evidence_ids: list[str] = Field(description="Every evidence id the answer relies on")
    components: list[Component] = Field(default_factory=list, max_length=4)
    caveats: list[str] = Field(default_factory=list, max_length=5)
    premise_check: str | None = Field(None, description="Set when the user's assumption is not supported")
    suggestions: list[str] = Field(
        default_factory=list, max_length=3, description="0-3 short follow-up questions the user may ask next"
    )


# --------------------------------------------------------------------------- [M5] source reliability
# Typed outcome and telemetry of outbound source requests (sources/http.py). [M5b] Exposed in the Analysis
# Trace (`TraceEvent.source_requests`, `TraceEvent.cache`; QA-09/QA-13).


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
    # [M5b, QA-11] a tool that stored evidence although its source failed for some hubs (partial) or for
    # every hub (failed: the evidence holds no retrieved values); never reused for a later identical request
    PARTIAL = "partial"
    FAILED = "failed"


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
    dimension: Dimension | None = None  # M6
    period: PeriodRange | None = None  # M6
    # M6 (QA-07): display rule for the shared UI formatter. When set, values are shown with this many
    # significant digits (small hazard-loss rates keep their differences); otherwise with `decimals`.
    significant_digits: int | None = None
    # [D79] With `significant_digits`: never fewer decimals than this (whichever rounding keeps more digits):
    # whole dollars for the $ per $1M loss (1,893; 2.69), one decimal for FEMA frequencies (14.6; 0.27).
    min_decimals: int | None = None
    # [D79] A positive value below this reads "<display_floor" (e.g. "<0.01"); the CSV keeps the full value.
    display_floor: float | None = None
    # [D79] One plain sentence on what the metric means, for a tooltip or help line (Metric Registry).
    help: str | None = None


class ResolvedRow(BaseModel):
    hub_id: str
    hub_name: str
    rank: int | None = None
    tied_with: list[str] = Field(default_factory=list)
    dominant_hazard: HazardCode | None = None
    dominant_share: float | None = None
    hazard: HazardCode | None = None  # M6: hub_breakdown rows
    period_label: str | None = None  # M6: time_series rows
    cells: dict[str, Cell]


class ChartPoint(BaseModel):
    """One plotted value: an evidence cell placed at a category (hub, period or hazard). Copied, never
    recomputed."""

    label: str
    cell: Cell


class ChartSeries(BaseModel):
    key: str
    label: str
    column_key: str
    hub_id: str | None = None  # set when one series per hub (time_series)
    points: list[ChartPoint]


class MetricCard(BaseModel):
    hub_id: str
    hub_name: str
    column_key: str
    label: str
    unit: str
    decimals: int
    hazard: HazardCode | None = None
    period_label: str | None = None
    cell: Cell


class HazardStanding(BaseModel):
    """[D50] One hazard of a hub breakdown, copied from `HubBreakdownContext` (never recomputed)."""

    share: float | None = None  # share of the hub's building-loss index (0..1); Not Applicable -> 0
    rank: RankAmongHubs | None = None  # building-loss-rate rank among the active hubs


class ResolvedBreakdown(BaseModel):
    """[D50, QA-16] The breakdown context shown with a `hub_breakdown` component, so every rank and share the
    answer may cite is visible and verifiable. Copied exactly from `HubBreakdownContext`."""

    hub_id: str
    index: Cell | None = None  # the hub's building-loss index, $ per $1M/yr (D79; %/yr before)
    index_rank: RankAmongHubs | None = None
    dominant: DominantHazard | None = None
    hazards: dict[HazardCode, HazardStanding] = Field(default_factory=dict)
    category_totals: dict[Category, Cell] = Field(default_factory=dict)


class ResolvedTable(BaseModel):
    """One resolved component of any type (docs/architecture.md §5.5). `columns`/`rows` always hold the
    resolved view (they are what the table and the CSV export show); charts add `series`, metric cards add
    `cards`. The class name is kept from M1 so the schema stays additive."""

    type: ComponentType = "table"
    title: str
    evidence_id: str
    columns: list[ResolvedColumn]
    rows: list[ResolvedRow]
    excluded: list[Exclusion] = Field(default_factory=list)
    hub_names: dict[str, str] = Field(default_factory=dict)  # M6: hub_id -> name (incl. excluded hubs)
    matrix_kind: MatrixKind | None = None  # M6
    subtitle: str | None = None  # M6: units, period and dataset version
    axis_label: str | None = None  # M6: what the chart categories are (Hub, Period, Hazard)
    series: list[ChartSeries] = Field(default_factory=list)  # M6: bar_chart, line_chart, breakdown
    cards: list[MetricCard] = Field(default_factory=list)  # M6: metric_cards
    notes: list[str] = Field(default_factory=list)  # M6: e.g. columns left out of a chart
    csv_url: str | None = None  # M6: same view as CSV (§5.7)
    breakdown: ResolvedBreakdown | None = None  # [D50] set for components of a hub_breakdown result


class LimitationView(BaseModel):
    code: LimitationCode
    text: str


class MetricInfo(BaseModel):
    """One Metric Registry entry as described to the model (get_metrics) and the API."""

    metric_id: str
    label: str
    description: str
    dimension: Dimension
    unit: str
    source: str
    hazard: Literal["required", "optional", "none"]
    category_allowed: bool
    release_based: bool  # True: no period and no grouping (FEMA NRI release)
    # Units and record periods that differ by hazard (hazard_frequency): hazard -> "unit, record period"
    hazard_units: dict[HazardCode, str] = Field(default_factory=dict)
    limitations: list[LimitationView] = Field(default_factory=list)


class TraceCache(BaseModel):
    """[M5b, QA-13] How a tool's source data was obtained: cache lookups by outcome, plus requests that joined
    an identical in-flight request."""

    hits: int = 0
    misses: int = 0
    expired: int = 0
    stale_served: int = 0
    deduplicated: int = 0


class TraceEvent(BaseModel):
    seq: int
    kind: EventKind
    name: str | None = None
    status: EventStatus
    started_at: datetime | None = None
    duration_ms: int | None = None
    detail: str | None = None  # error or rejection text; for tools, the readable warnings
    evidence_id: str | None = None
    # [M5b, QA-09] (additive)
    arguments: str | None = None  # tool calls: the actual arguments, compact JSON text
    input_tokens: int | None = None  # model requests
    output_tokens: int | None = None
    source_requests: list[SourceRequestTelemetry] = Field(default_factory=list)  # tools: outbound requests
    cache: TraceCache | None = None  # tools that read a source
    warnings: list[str] = Field(default_factory=list)  # tools: per-hub source failures, clipping, stale data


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
    message: str  # [M5b] user-readable; the raw error text is in the trace (run_error / model_request event)
    retryable: bool


class SourceIssue(BaseModel):
    """[M5b, QA-17] A source that failed for some hubs of the evidence shown: those cells are `unavailable`
    with `Cell.source_error`. Derived from the stored evidence, so it also holds for reused evidence."""

    source: str  # readable source name, e.g. "Open-Meteo"
    code: SourceErrorCode
    hubs: list[str]  # hub display names
    evidence_ids: list[str]
    retryable: bool
    message: str  # readable, e.g. "Open-Meteo did not respond in time for Denver. Try again later."


class RunView(BaseModel):
    run_id: str
    conversation_id: str
    seq: int
    user_text: str
    status: RunStatus
    answer_markdown: str | None = None
    premise_check: str | None = None
    caveats: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)  # M6
    components: list[ResolvedTable] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    limitations: list[LimitationView] = Field(default_factory=list)
    trace: TraceView = Field(default_factory=TraceView)
    error: RunError | None = None
    source_issues: list[SourceIssue] = Field(default_factory=list)  # [M5b, QA-17]


class ProgressStep(BaseModel):
    """[M12, D74 U21] One step the running run has recorded so far (a run_events row). What happened, never
    a result: no model text, no values, no error or repair text."""

    seq: int
    kind: EventKind
    status: EventStatus
    name: str | None = None  # tools: the tool name (model requests: none)
    arguments: str | None = None  # tool calls: the arguments as compact JSON, as in TraceEvent.arguments
    sources: list[str] = Field(default_factory=list)  # tool calls: sources of the requested metrics
    tool_calls: list[str] = Field(default_factory=list)  # model requests: the tools the model asked for
    wrote_answer: bool = False  # model requests: the response was the final answer (then validated)
    duration_ms: int | None = None


class ProgressView(BaseModel):
    """[M12, D74 U21] `GET /api/conversations/{id}/progress`: the conversation's running run so far, for the
    UI to poll while `POST …/messages` is pending. `running` false (and no steps) when nothing runs."""

    running: bool
    run_id: str | None = None
    elapsed_ms: int | None = None
    steps: list[ProgressStep] = Field(default_factory=list)
    hub_names: dict[str, str] = Field(default_factory=dict)  # hubs named in the steps' arguments
    metric_labels: dict[str, str] = Field(default_factory=dict)  # metrics named in the steps' arguments


# --------------------------------------------------------------------------- API


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    model_id: str
    api_key_configured: bool
    # [M9, D72] additive: the access gate (never the token). token_not_configured: REQUIRE_ACCESS_TOKEN is
    # set without ACCESS_TOKEN, so every route except /api/health returns 503.
    access: Literal["open", "token_required", "token_not_configured"] = "open"


class Conversation(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


# [M4] Conversation management: sidebar list, resume (detail), rename. Additive.


class ConversationSummary(Conversation):
    """One sidebar entry. `last_activity_at` is the start of the latest run (or `created_at` if none);
    the list is ordered by it, newest first. Renaming updates `updated_at` but not the order."""

    last_activity_at: datetime
    run_count: int = Field(ge=0)
    last_question: str | None = Field(None, description="Preview of the latest question (truncated)")


class ConversationDetail(Conversation):
    """A conversation with every run as a `RunView`, ordered by `seq` (resume after reload)."""

    runs: list[RunView] = Field(default_factory=list)


class RenameConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)


class CreateConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(None, max_length=200)


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


# --------------------------------------------------------------------------- hub management (M7, D26)


class CandidateKind(StrEnum):
    PLACE = "place"  # Open-Meteo Geocoding (GeoNames)
    ADDRESS = "address"  # US Census Geocoder onelineaddress
    COORDINATES = "coordinates"  # typed by the user as "lat, lon"


class HubCandidate(BaseModel):
    """A location the user can select when adding or relocating a hub. Never auto-selected when several
    match; the server re-validates every field it relies on (county, region, timezone) after selection."""

    kind: CandidateKind
    label: str = Field(min_length=1, max_length=300, description="Full description shown in the list")
    name: str = Field(min_length=1, max_length=80, description="Suggested hub display name")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    country_code: str | None = Field(None, max_length=2)
    admin1: str | None = Field(None, max_length=100, description="State or province")
    admin2: str | None = Field(None, max_length=100, description="County (as named by the source)")
    timezone: str | None = Field(None, max_length=64)
    population: int | None = Field(None, ge=0)
    source: str = Field(max_length=100)
    source_id: str | None = Field(None, max_length=64)
    eligible: bool = True
    ineligible_reason: str | None = None


class ResolveHubRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=200, description="Place name, street address or 'lat, lon'")


class ResolveHubResponse(BaseModel):
    query: str
    kind: CandidateKind
    candidates: list[HubCandidate]
    selection_required: bool = Field(description="More than one eligible candidate: the user must choose")
    attribution: list[SourceRef] = Field(default_factory=list)


class HubLocation(BaseModel):
    """The validated location fields of a hub (what a create or relocate would store)."""

    name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    county_fips: FipsCode
    county_name: str
    state: str = Field(pattern=r"^[A-Z]{2}$")
    census_region: Region
    census_division: str
    timezone: str


class ValidationCheckName(StrEnum):
    COUNTRY = "country"
    COUNTY = "county"
    REGION = "region"
    TIMEZONE = "timezone"
    FEMA_RECORD = "fema_record"
    WEATHER_AVAILABILITY = "weather_availability"
    DUPLICATE = "duplicate"


class ValidationStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"  # does not block activation
    SKIPPED = "skipped"  # not run because an earlier check failed


class ValidationCheck(BaseModel):
    check: ValidationCheckName
    status: ValidationStatus
    detail: str


class HubValidation(BaseModel):
    ok: bool
    checks: list[ValidationCheck]
    proposed: HubLocation | None = None
    attribution: list[SourceRef] = Field(default_factory=list)


class ValidateHubRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate: HubCandidate
    hub_id: HubId | None = Field(None, description="Set when validating a relocation of this hub")


class CreateHubRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate: HubCandidate
    name: str | None = Field(None, min_length=1, max_length=80, description="Display name override")


class UpdateHubRequest(BaseModel):
    """Rename (name only) or relocate (candidate, re-validated). Each change creates a new revision."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, min_length=1, max_length=80)
    candidate: HubCandidate | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> UpdateHubRequest:
        if self.name is None and self.candidate is None:
            raise ValueError("provide a new name, a new location candidate, or both")
        return self


# --------------------------------------------------------------------------- alerts (D70, bonus A1)
# Deterministic alert rules: one metric over a set of hubs (never a merged score, D8), recomputed by the
# engine with no LLM and compared with the last good snapshot by displayed value and rank. Additive.


class AlertCondition(StrEnum):
    """What a rule alerts on. `rank` also reports hubs joining or leaving the rule's hub set (they shift the
    ranks); a weather value or rank whose coverage changed is reported as `coverage` (D34), never as risk."""

    VALUE = "value"  # the displayed value changed (the shared formatter: float noise never alerts)
    RANK = "rank"  # the rank among the rule's hubs changed
    STATUS = "status"  # the cell status changed (e.g. value -> insufficient_data)
    REVISION = "revision"  # the hub's revision changed (rename, relocation, restore)


class AlertChange(StrEnum):
    VALUE = "value"
    RANK = "rank"
    STATUS = "status"
    REVISION = "revision"
    COVERAGE = "coverage"  # weather: observed days or ranking eligibility changed (D34)
    JOINED = "joined"  # the hub entered the rule's hub set (added, restored, listed)
    LEFT = "left"  # the hub left the rule's hub set (archived)


class AlertRankCause(StrEnum):
    """[M12f, D78] Why a hub's rank moved while its own value and status did not (set on `rank` alerts only).
    Derived from the two snapshots; the detection of the change itself is unchanged."""

    # [M12j, D82] counted in the direction the rank moved (competition ranks: only hubs strictly above count)
    HUB_SET = "hub_set"  # only hubs joining above it (a drop) or leaving from above it (a rise) explain it
    OTHER_HUBS = "other_hubs"  # only hubs ranked in both snapshots that crossed it (values or statuses)
    MIXED = "mixed"  # both


class AlertCheckStatus(StrEnum):
    BASELINE = "baseline"  # first good check (or the rule's definition changed): snapshot stored, no alert
    OK = "ok"  # compared with the last good snapshot
    INCOMPLETE = "incomplete"  # a source failed: no alert, the last good snapshot is kept
    ERROR = "error"  # the rule could not be evaluated (e.g. an unsupported period)


class AlertRule(BaseModel):
    """One rule from `backend/alerts.json`, validated against the Metric Registry at startup."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9_]+$", max_length=40)
    label: str = Field(min_length=1, max_length=120)
    # [M12f, D78] One plain sentence for the Alerts view: what the rule watches and why it matters
    description: str | None = Field(None, max_length=240)
    metric: MetricRequest  # exactly one metric; weather metrics need a period (e.g. last_n_days n=90)
    hub_ids: list[HubId] | None = Field(None, description="Hubs to watch; omit for every active hub")
    order: Literal["desc", "asc"] = "desc"  # rank 1 = highest value (desc) or lowest (asc)
    conditions: list[AlertCondition] = Field(default_factory=lambda: list(AlertCondition), min_length=1)


class AlertMetricView(BaseModel):
    """The watched column as the engine built it (label, unit, display precision, effective period)."""

    metric_id: str
    label: str
    unit: str
    dimension: Dimension
    decimals: int
    significant_digits: int | None = None  # same display rule as ResolvedColumn (QA-07)
    min_decimals: int | None = None  # [D79] same display rule as ResolvedColumn
    display_floor: float | None = None  # [D79] same display rule as ResolvedColumn
    period: PeriodRange | None = None  # weather: the effective period of the check
    dataset_version: str | None = None


class AlertHubState(BaseModel):
    """One hub in a rule's snapshot. `cell` is copied from the engine's Matrix; `display` is the value as the
    UI shows it (presentation.display_text), which is what a value change is compared on."""

    hub_id: HubId
    hub_name: str
    revision: int
    cell: Cell
    display: str
    rank: int | None = Field(None, ge=1)  # None: not ranked (no value, or not comparable: D34)
    ranked_of: int = Field(0, ge=0)  # hubs that received a rank in this check
    comparable: bool = True  # False: a value that is set aside from ranking for its coverage (D34)
    period: PeriodRange | None = None  # weather: the effective period of this snapshot


class AlertEvent(BaseModel):
    id: str
    rule_id: str
    rule_label: str
    checked_at: datetime
    hub_id: HubId
    hub_name: str
    changes: list[AlertChange] = Field(min_length=1)
    previous: AlertHubState | None = None  # None: the hub joined the rule's hub set
    current: AlertHubState | None = None  # None: the hub left the rule's hub set
    metric: AlertMetricView
    message: str  # deterministic text (values through the shared display rule; no LLM)
    # [M12f, D78] A `rank` alert whose own value and status did not change: why the rank moved, and the hubs
    # that joined or left the rule in this check (names), so a network change never reads as a risk change
    rank_cause: AlertRankCause | None = None
    # [M12j, D82] only the hubs that actually moved it: for a drop, the joined hubs ranked above it now; for
    # a rise, the hubs that left and ranked above it before (events stored earlier may list every joined or
    # left hub of the check; the UI verifies those before naming them)
    hubs_joined: list[str] = Field(default_factory=list)
    hubs_left: list[str] = Field(default_factory=list)
    # [M12j, D82] hubs in both snapshots that crossed it in the direction it moved (a drop: now above it, not
    # before; a rise: above it before, not now), set with `rank_cause`; None for events stored before D82
    hubs_crossed: list[str] | None = None


class AlertRuleStatus(BaseModel):
    rule: AlertRule
    last_checked_at: datetime | None = None  # None: never checked
    last_status: AlertCheckStatus | None = None
    last_detail: str | None = None  # incomplete: which hubs' source failed and why; error: the reason
    last_good_at: datetime | None = None  # the snapshot below was taken then
    metric: AlertMetricView | None = None  # of the last good check
    hubs: list[AlertHubState] = Field(default_factory=list)  # last good snapshot, rank order


class AlertCheckResult(BaseModel):
    """`POST /api/alerts/check`: every rule's status after this check and the alerts it produced."""

    checked_at: datetime
    rules: list[AlertRuleStatus]
    events: list[AlertEvent] = Field(default_factory=list)


class AlertsView(BaseModel):
    """`GET /api/alerts`: the rules with their last check, and the most recent alerts (newest first)."""

    rules: list[AlertRuleStatus]
    events: list[AlertEvent] = Field(default_factory=list)
