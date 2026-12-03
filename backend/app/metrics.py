"""Metric Registry: the single source of truth for metric definitions, validation, limitations and
calculation functions (D16, A3). Pure: no I/O, no store/agent imports.

FEMA NRI v1.20 metrics (M2), all release-based (no period, no grouping):
- `building_loss_rate` / `aggregate_building_loss_rate`: [D79] expected annual building loss in USD per $1M of
  county building value per year (FEMA ALRB, a fraction of building value per year, x 1,000,000; the same as
  the earlier % of building value per year x 10,000). Not the company's own loss and not a probability;
  evidence stored before D79 keeps its own unit (%/yr) and is displayed as stored;
- `building_expected_annual_loss`: USD/yr (EALB), per hazard or summed over a category / all 10 hazards;
- `building_exposure`: USD (EXPB), per hazard only (hazard exposures overlap);
- `hazard_frequency`: AFREQ, per hazard only, in the hazard's own v1.20 unit (days/yr = FEMA event-days per
  year, or events/yr) and record period. Frequencies
  are never summed across hazards (D8, research findings §4).
D10: Not Applicable counts as 0 in aggregates only (flagged); Insufficient Data is never 0.
Forbidden FEMA fields (never fetched, never computed): _ALR_NPCTL, _RISKS, _RISKR, _EALR ratings, ALR_VALB.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Coverage,
    DailyWeather,
    Dimension,
    FemaCountyRecord,
    FemaHazardValues,
    HazardCode,
    LimitationCode,
    LimitationView,
    MetricInfo,
    MetricRequest,
    SourceErrorCode,
    WeatherVariable,
)

FEMA_SOURCE = "FEMA NRI"

HAZARD_LABELS: dict[HazardCode, str] = {
    HazardCode.WNTW: "Winter Weather",
    HazardCode.CWAV: "Cold Wave",
    HazardCode.ISTM: "Ice Storm",
    HazardCode.IFLD: "Inland Flooding",
    HazardCode.CFLD: "Coastal Flooding",
    HazardCode.HRCN: "Hurricane",
    HazardCode.TRND: "Tornado",
    HazardCode.HAIL: "Hail",
    HazardCode.SWND: "Strong Wind",
    HazardCode.HWAV: "Heat Wave",
}

CATEGORY_HAZARDS: dict[Category, tuple[HazardCode, ...]] = {
    Category.WINTER: (HazardCode.WNTW, HazardCode.CWAV, HazardCode.ISTM),
    Category.FLOOD: (HazardCode.IFLD, HazardCode.CFLD),
    Category.HURRICANE: (HazardCode.HRCN,),
    Category.SEVERE_STORM: (HazardCode.TRND, HazardCode.HAIL, HazardCode.SWND),
    Category.HEAT: (HazardCode.HWAV,),
}

# [D79] Expected annual building loss per $1M of building value: FEMA ALRB (a fraction of the county's
# building value per year) x 1,000,000 = dollars per $1,000,000 of building value per year (= the earlier
# %/yr x 10,000).
LOSS_PER_MILLION_UNIT = "$ per $1M/yr"
LOSS_PER_MILLION_SCALE = 1_000_000.0
# [D79] Unit changes between evidence or snapshots written before and after D79: (old, new unit) -> factor.
# Used only to compare an alert snapshot stored in the old unit with a new check (app.alerts).
UNIT_CONVERSIONS: dict[tuple[str, str], float] = {
    ("%/yr", LOSS_PER_MILLION_UNIT): 10_000.0,
    ("event-days/yr", "days/yr"): 1.0,
}
# [D79] Part of every evidence reuse key (agent._request_key): evidence in an older unit is never reused
# for a new identical request, so one conversation never mixes %/yr and $ per $1M for the same request.
EVIDENCE_UNITS_VERSION = "D79"

LIMITATION_TEXT: dict[LimitationCode, str] = {
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION: (
        "Building loss per $1M (per hazard, or summed over hazards as the building-loss index) is FEMA's "
        "modelled expected annual building damage per $1 million of the county's own building value. It is a "
        "normalised rate for comparing hubs, not a probability of logistics disruption or shutdown, and not "
        "the company's own loss or operational or financial exposure."
    ),
    LimitationCode.RELEASE_BASED_ESTIMATE: (
        "FEMA National Risk Index values are long-term release-based estimates (v1.20, December 2025), "
        "not statistics for a particular year."
    ),
    LimitationCode.COUNTY_LEVEL_PROXY: (
        "Values describe the whole county containing the hub location, not a specific facility."
    ),
    LimitationCode.POTENTIAL_HAZARD_OVERLAP: (
        "Summing hazards follows FEMA's composite method, but losses from one storm (e.g. hurricane wind, "
        "storm surge and rain flooding) may be partly represented in more than one hazard model."
    ),
    LimitationCode.NOT_APPLICABLE_COUNTED_AS_ZERO: (
        "Hazards FEMA marks 'Not Applicable' for a county (the hazard is not modelled there; this is not "
        "missing data) contribute 0 to the aggregate only and stay flagged."
    ),
    LimitationCode.IFLD_DOMINANT: (
        "Inland flooding is the dominant contributor for most hubs, so the aggregate ranking largely "
        "reflects inland-flood exposure; check per-hazard values for other drivers."
    ),
    LimitationCode.INCOMPLETE_DATA: (
        "Some values are missing: unavailable from the source or marked 'Insufficient Data' by FEMA. They "
        "are never treated as 0, and affected hubs are not ranked on incomplete data."
    ),
    LimitationCode.NOT_APPLICABLE_HAZARD: (
        "'Not applicable' means FEMA marks the hazard 'Not Applicable' for that county (it is not modelled "
        "there). It is shown as 'Not applicable', never as 0 and never as missing data."
    ),
    LimitationCode.NOT_COMPARABLE_COVERAGE: (
        "Some hubs have weather values for fewer days of the period than others. Their values are shown with "
        "their coverage but are not ranked, filtered or compared against better-covered hubs; nothing is "
        "extrapolated or imputed."
    ),
    LimitationCode.PERIOD_CLIPPED: (
        "The requested period extends beyond the latest available day; results cover the effective period "
        "shown, not the full requested period."
    ),
    LimitationCode.DESCRIPTIVE_NOT_TREND: (
        "Period-to-period changes are descriptive only, not statistically established trends."
    ),
    LimitationCode.MODELLED_WEATHER: (
        "Weather values are modelled ERA5 reanalysis for the hub's grid cell, not station measurements."
    ),
    LimitationCode.COUNTY_DOLLAR_SCALE: (
        "Dollar amounts (expected annual loss, exposure) scale with the total building value of the county, "
        "so large counties show large amounts; compare hubs with the building loss per $1M of building value."
    ),
    LimitationCode.FREQUENCY_BASIS_DIFFERS: (
        "FEMA annualized frequencies are long-run averages over each hazard's own record period, in "
        "hazard-specific units (events/yr, or days/yr for event-days; NRI v1.20 Technical Documentation, "
        "Table 5). "
        "They are not counts for any particular year and not ERA5 weather history for the period analysed. "
        "Compare them only within one hazard; they are never summed or compared across hazards."
    ),
    LimitationCode.PARTIAL_COVERAGE: (
        "Some days of the period have no ERA5 value (the archive lags about 5 days, or data is missing). "
        "Counts and totals cover only the valid days shown in coverage; missing days are never counted as "
        "zero."
    ),
}

FEMA_LIMITATIONS = (
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION,
    LimitationCode.RELEASE_BASED_ESTIMATE,
    LimitationCode.COUNTY_LEVEL_PROXY,
)

# FEMA NRI v1.20 annualized frequency (AFREQ): unit and period of record per hazard (research findings §4).
# [D79] "days/yr" (was "event-days/yr"): FEMA counts event-days, i.e. days with at least one event.
HAZARD_FREQUENCY_BASIS: dict[HazardCode, tuple[str, str]] = {
    HazardCode.WNTW: ("days/yr", "2005-2024"),
    HazardCode.CWAV: ("days/yr", "2005-2024"),
    HazardCode.ISTM: ("days/yr", "1946-2014"),
    HazardCode.IFLD: ("days/yr", "1996-2023"),
    HazardCode.CFLD: ("modelled events/yr", "modelled floodplain + high-tide flooding"),
    HazardCode.HRCN: ("events/yr", "Atlantic 1851-2024"),
    HazardCode.TRND: ("events/yr", "1986-2023"),
    HazardCode.HAIL: ("events/yr", "1986-2023"),
    HazardCode.SWND: ("events/yr", "1986-2023"),
    HazardCode.HWAV: ("days/yr", "2005-2024"),
}


@dataclass(frozen=True)
class MetricDefinition:
    metric_id: str
    label: str
    description: str
    dimension: Dimension
    unit: str
    source: str
    requires_hazard: bool
    allows_category: bool
    release_based: bool
    decimals: int
    limitation_codes: tuple[LimitationCode, ...] = field(default=())
    allows_hazard: bool = False  # hazard optional: without one, the metric sums a category or all hazards
    hazard_basis: dict[HazardCode, tuple[str, str]] | None = None  # per-hazard (unit, record period)
    # D34 comparability rule for ranking, filtering and "highest" (never imputation):
    # "always" (release-based FEMA values); "equal_coverage" (counts, totals, extremes: only hubs with the
    # same number of observed days as the best-covered hub); "min_coverage" (normalised values: each hub
    # needs at least `min_coverage` of the period's days observed, or, D61, every compared hub has identical
    # observed days; see `engine.comparability`).
    comparability: Literal["always", "equal_coverage", "min_coverage"] = "always"
    min_coverage: float | None = None
    # [D79] Plain wording for the UI: `short_label` names the measure in a column header when one table mixes
    # measures ("Frequency · Cold Wave"); `title` names it once in the component subtitle; `help` is one plain
    # sentence the UI shows as a tooltip. Empty: the label is used.
    short_label: str = ""
    title: str = ""
    help: str = ""

    @property
    def hazard_param(self) -> Literal["required", "optional", "none"]:
        if self.requires_hazard:
            return "required"
        return "optional" if self.allows_hazard else "none"


REGISTRY: dict[str, MetricDefinition] = {
    # ----------------------------------------------------------------------- FEMA NRI (M1, M2)
    "building_loss_rate": MetricDefinition(
        metric_id="building_loss_rate",
        label="Building loss per $1M",
        description=(
            "FEMA NRI long-term expected annual building loss for one hazard, in USD per $1M of the county's "
            "building value per year (normalised: compares hubs; not the company's own loss, not a "
            "probability; a release-based estimate, not a value for a particular year)."
        ),
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit=LOSS_PER_MILLION_UNIT,
        source=FEMA_SOURCE,
        requires_hazard=True,
        allows_category=False,
        release_based=True,
        decimals=2,
        limitation_codes=FEMA_LIMITATIONS,
        short_label="Loss per $1M",
        title="Expected annual building loss per $1M of building value",
        help=(
            "What FEMA expects buildings in the county to lose to this hazard in an average year, per $1 "
            "million of building value; not the company's own loss and not a probability."
        ),
    ),
    "aggregate_building_loss_rate": MetricDefinition(
        metric_id="aggregate_building_loss_rate",
        label="Building-loss index",
        description=(
            "Sum of the FEMA NRI long-term expected annual building losses per $1M of building value of the "
            "10 selected hazards (or of one category), in USD per $1M of county building value per year. "
            "Prioritization index for comparing hubs; not the company's own loss, not a disruption "
            "probability and not a value for a particular year."
        ),
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit=LOSS_PER_MILLION_UNIT,
        source=FEMA_SOURCE,
        requires_hazard=False,
        allows_category=True,
        release_based=True,
        decimals=2,
        limitation_codes=(*FEMA_LIMITATIONS, LimitationCode.POTENTIAL_HAZARD_OVERLAP),
        short_label="Loss per $1M",
        title=(
            "Building-loss index: expected annual building loss per $1M of building value, summed over "
            "hazards"
        ),
        help=(
            "The hazards' expected annual building losses per $1 million of building value added together, "
            "for comparing hubs; not the company's own loss and not a probability."
        ),
    ),
    "building_expected_annual_loss": MetricDefinition(
        metric_id="building_expected_annual_loss",
        label="Building expected annual loss",
        description=(
            "FEMA expected annual building loss in USD per year, for one hazard, or summed over a category "
            "or all 10 hazards. A county total that scales with county size (only for scale); compare hubs "
            "with the building loss per $1M of building value."
        ),
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit="USD/yr",
        source=FEMA_SOURCE,
        requires_hazard=False,
        allows_hazard=True,
        allows_category=True,
        release_based=True,
        decimals=0,
        limitation_codes=(
            LimitationCode.RELEASE_BASED_ESTIMATE,
            LimitationCode.COUNTY_LEVEL_PROXY,
            LimitationCode.COUNTY_DOLLAR_SCALE,
        ),
        short_label="Expected annual loss",
        title="Expected annual building loss, county total in USD (scales with county size)",
        help=(
            "FEMA's expected building loss for the whole county in an average year, in USD; it grows with "
            "county size, so compare hubs with the loss per $1M instead."
        ),
    ),
    "building_exposure": MetricDefinition(
        metric_id="building_exposure",
        label="Building exposure",
        description=(
            "FEMA building value exposed to one hazard in the county, USD (e.g. coastal flooding covers only "
            "the coastal zone). Per hazard only."
        ),
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit="USD",
        source=FEMA_SOURCE,
        requires_hazard=True,
        allows_category=False,
        release_based=True,
        decimals=0,
        limitation_codes=(
            LimitationCode.RELEASE_BASED_ESTIMATE,
            LimitationCode.COUNTY_LEVEL_PROXY,
            LimitationCode.COUNTY_DOLLAR_SCALE,
        ),
        short_label="Exposure",
        title="Building exposure, county total in USD (scales with county size)",
        help="Building value in the county exposed to the hazard, in USD; it grows with county size.",
    ),
    "hazard_frequency": MetricDefinition(
        metric_id="hazard_frequency",
        label="FEMA annualized frequency",
        description=(
            "FEMA NRI long-run annualized frequency of one hazard in the county: the average number of "
            "events (or event-days) per year over that hazard's own record period (e.g. 1986-2023; "
            "modelled for coastal flooding), in the hazard's own unit. A release-based estimate, not a "
            "count for a particular year and not ERA5 weather history for a period (use a weather metric "
            "for that). "
            "Disruption-exposure context; never summed or compared across hazards."
        ),
        dimension=Dimension.DISRUPTION_EXPOSURE,
        unit="per hazard (events/yr, or days/yr for event-days)",
        source=FEMA_SOURCE,
        requires_hazard=True,
        allows_category=False,
        release_based=True,
        decimals=1,
        limitation_codes=(
            LimitationCode.RELEASE_BASED_ESTIMATE,
            LimitationCode.COUNTY_LEVEL_PROXY,
            LimitationCode.FREQUENCY_BASIS_DIFFERS,
        ),
        hazard_basis=HAZARD_FREQUENCY_BASIS,
        short_label="Frequency",
        title="FEMA annualized frequency",
        help=(
            "FEMA's long-run average number of events (or days with an event) per year over the hazard's own "
            "record period; not a count for a specific year."
        ),
    ),
}


# ======================================================================= display precision (D38, D49, D79)


@dataclass(frozen=True)
class DisplayRule:
    """How values of one unit are displayed (the UI's shared formatter follows the same rule through
    `ResolvedColumn.significant_digits` / `min_decimals` / `display_floor`):
    - `significant_digits`: round to this many significant digits;
    - `min_decimals` (D79): but never to fewer decimals than this (whichever keeps more digits), so whole
      dollars stay whole (1,893, not 1,890) and frequencies keep one decimal (14.6) while small values keep
      their significant digits (2.69, 0.27);
    - `floor` (D79): a positive value below it reads "<floor" (e.g. "<0.01"); the stored value and the CSV
      keep full precision, and missing data keeps its status (D10)."""

    significant_digits: int
    min_decimals: int | None = None
    floor: float | None = None


DISPLAY_RULES: dict[str, DisplayRule] = {
    "%/yr": DisplayRule(3),  # D38: loss rates in evidence stored before D79
    LOSS_PER_MILLION_UNIT: DisplayRule(3, min_decimals=0, floor=0.01),  # D79: $1,893 / $245 / $2.69 / <0.01
    "days/yr": DisplayRule(2, min_decimals=1),  # D79: FEMA frequencies 14.6 / 0.27
    "events/yr": DisplayRule(2, min_decimals=1),
    "modelled events/yr": DisplayRule(2, min_decimals=1),
}


def _significant_places(value: float, digits: int) -> int:
    if value == 0:
        return digits - 1
    magnitude = math.floor(math.log10(abs(value)))
    places = max(0, digits - 1 - magnitude)
    rounded = round(value, places)
    if rounded != 0 and math.floor(math.log10(abs(rounded))) > magnitude:  # 0.0999 -> 0.100
        places = max(0, places - 1)
    return places


def format_display(value: float, unit: str, decimals: int) -> str:
    """A number as the UI shows it (en-US grouping): the unit's `DisplayRule`, else the metric's decimals."""
    rule = DISPLAY_RULES.get(unit)
    if rule is None:
        return f"{value:,.{decimals}f}"
    if rule.floor is not None and 0 < abs(value) < rule.floor:
        return f"<{rule.floor:g}"
    places = _significant_places(value, rule.significant_digits)
    if rule.min_decimals is not None:
        places = max(places, rule.min_decimals)
    return f"{value:,.{places}f}"


def display_rule_text(unit: str, decimals: int) -> str:
    """The display rule in words, for the CSV '# Column' lines."""
    rule = DISPLAY_RULES.get(unit)
    if rule is None:
        return f"{decimals} decimals"
    text = f"{rule.significant_digits} significant digits"
    if rule.min_decimals == 0:
        text += f", whole numbers from {10**rule.significant_digits // 10:,}"
    elif rule.min_decimals is not None:
        text += f", at least {rule.min_decimals} decimal{'s' if rule.min_decimals > 1 else ''}"
    if rule.floor is not None:
        text += f", values below {rule.floor:g} as <{rule.floor:g}"
    return text


class MetricValidationError(ValueError):
    """Invalid metric request; the message is written to be returned to the model as a correction."""


def _per_hazard_request(metric_id: str, category: Category) -> str:
    """[D69, I1] How to ask for a category per hazard, from the registry (e.g. Flood = IFLD + CFLD)."""
    hazards = CATEGORY_HAZARDS[category]
    if len(hazards) == 1:
        only = hazards[0].value
        return f"{category.value} is the single hazard {only}: request {metric_id} with hazard {only}."
    each = ", ".join(f"hazard {h.value}" for h in hazards)
    return (
        f"{category.value} = {' + '.join(h.value for h in hazards)}: request {metric_id} once per hazard as "
        f"separate metrics ({each}) and compare the hubs hazard by hazard."
    )


def validate(request: MetricRequest) -> MetricDefinition:
    definition = REGISTRY.get(request.metric_id)
    if definition is None:
        raise MetricValidationError(
            f"Unknown metric_id {request.metric_id!r}. Available: {', '.join(sorted(REGISTRY))}."
        )
    if is_weather(definition.metric_id):
        return _validate_weather(definition, request)
    if request.period is not None:  # FEMA NRI metrics are release-based: never a period
        raise MetricValidationError(
            f"{definition.metric_id} is a FEMA NRI v1.20 release-based long-term estimate (not a statistic "
            "for a particular year) and takes no 'period': remove it. Use a weather metric for a period."
        )
    if request.category is not None and not definition.allows_category:
        per_hazard = _per_hazard_request(definition.metric_id, request.category)
        if definition.metric_id == "hazard_frequency":
            raise MetricValidationError(
                "hazard_frequency is reported per hazard only: each hazard has its own unit (events/yr or "
                "days/yr) and record period, so frequencies are never summed across hazards or "
                f"categories. {per_hazard}"
            )
        category_total = (
            " For the category total use aggregate_building_loss_rate with the category, and still report "
            "the per-hazard values."
            if definition.metric_id == "building_loss_rate"
            else ""
        )
        raise MetricValidationError(
            f"{definition.metric_id} does not take a 'category'; request one hazard at a time. "
            f"{per_hazard}{category_total}"
        )
    if definition.requires_hazard and request.hazard is None:
        raise MetricValidationError(f"{definition.metric_id} requires a 'hazard' (one of {_hazard_list()}).")
    if definition.hazard_param == "none" and request.hazard is not None:
        raise MetricValidationError(
            f"{definition.metric_id} does not take a 'hazard'; use 'category' instead, or for the single "
            f"hazard {request.hazard.value} use building_loss_rate with hazard {request.hazard.value}."
        )
    if request.hazard is not None and request.category is not None:
        raise MetricValidationError(f"{definition.metric_id}: give either 'hazard' or 'category', not both.")
    return definition


def unit_for(request: MetricRequest) -> str:
    """Unit of one requested column (hazard_frequency's unit depends on the hazard)."""
    definition = REGISTRY[request.metric_id]
    if definition.hazard_basis and request.hazard is not None:
        return definition.hazard_basis[request.hazard][0]
    return definition.unit


def column_key(request: MetricRequest) -> str:
    parts = [request.metric_id]
    if request.hazard:
        parts.append(request.hazard.value)
    if request.category:
        parts.append(request.category.value.replace(" ", "_").lower())
    return ":".join(parts)


def column_label(request: MetricRequest) -> str:
    definition = REGISTRY[request.metric_id]
    if request.hazard and definition.hazard_basis:
        record = definition.hazard_basis[request.hazard][1]
        return f"{definition.label} - {HAZARD_LABELS[request.hazard]} ({record})"
    if request.hazard:
        return f"{definition.label} - {HAZARD_LABELS[request.hazard]}"
    if request.category:
        return f"{definition.label} - {request.category.value}"
    return definition.label


def _hazard_list() -> str:
    return ", ".join(f"{h.value} ({label})" for h, label in HAZARD_LABELS.items())


def catalog_text() -> str:
    """Concise catalog for the agent's dynamic instructions."""
    lines = []
    for d in REGISTRY.values():
        params = [f"hazard ({d.hazard_param})"] if d.hazard_param != "none" else []
        if d.allows_category:
            params.append("category (optional)")
        if is_weather(d.metric_id):
            params.append("period (required)")
        timing = "release-based, no period" if d.release_based else "over a period"
        lines.append(
            f"- {d.metric_id} [{d.dimension.value}, {d.unit}; params: {', '.join(params) or '-'}; {timing}]: "
            f"{d.description}"
        )
        if d.hazard_basis:
            units = "; ".join(f"{h.value} {u} ({p})" for h, (u, p) in d.hazard_basis.items())
            lines.append(f"  {d.metric_id} units: {units}.")
    lines.append(f"  Hazards: {_hazard_list()}.")
    categories = "; ".join(f"{c.value} = {'+'.join(h.value for h in CATEGORY_HAZARDS[c])}" for c in Category)
    lines.append(f"  Categories: {categories}.")
    lines.append(f"  {PERIOD_HELP}")
    return "\n".join(lines)


def describe(metric_id: str) -> MetricInfo:
    """Registry entry for get_metrics: definition, parameters and limitations (no data)."""
    d = REGISTRY[metric_id]
    return MetricInfo(
        metric_id=d.metric_id,
        label=d.label,
        description=d.description,
        dimension=d.dimension,
        unit=d.unit,
        source=d.source,
        hazard=d.hazard_param,
        category_allowed=d.allows_category,
        release_based=d.release_based,
        hazard_units={h: f"{u}, {p}" for h, (u, p) in (d.hazard_basis or {}).items()},
        limitations=[LimitationView(code=c, text=LIMITATION_TEXT[c]) for c in d.limitation_codes],
    )


# =========================================================================== FEMA calculations (M1, M2)


def _amount_cell(values: FemaHazardValues, amount: float | None, scale: float = 1.0) -> Cell:
    """One FEMA hazard field as a cell. D10: Not Applicable / Insufficient Data keep their status (never 0);
    a usable status without the number is inconsistent and becomes unavailable."""
    if values.status not in (CellStatus.VALUE, CellStatus.ZERO):
        return Cell(value=None, status=values.status)
    if amount is None:
        return Cell(value=None, status=CellStatus.UNAVAILABLE)
    v = amount * scale
    return Cell(value=v, status=CellStatus.ZERO if v == 0 else CellStatus.VALUE)


def building_loss_rate(record: FemaCountyRecord, hazard: HazardCode) -> Cell:
    """[D79] ALRB x 1,000,000: expected annual building loss in USD per $1M of county building value (FEMA's
    ALRB is a fraction of building value per year; x 100 was the earlier %/yr)."""
    values = record.hazards[hazard]
    return _amount_cell(values, values.alrb, LOSS_PER_MILLION_SCALE)


def building_expected_annual_loss(record: FemaCountyRecord, hazard: HazardCode) -> Cell:
    """EALB: USD per year."""
    values = record.hazards[hazard]
    return _amount_cell(values, values.ealb)


def building_exposure(record: FemaCountyRecord, hazard: HazardCode) -> Cell:
    """EXPB: USD of building value exposed to the hazard."""
    values = record.hazards[hazard]
    return _amount_cell(values, values.expb)


def hazard_frequency(record: FemaCountyRecord, hazard: HazardCode) -> Cell:
    """AFREQ in the hazard's own unit (HAZARD_FREQUENCY_BASIS). "No Expected Annual Losses" means zero loss,
    not zero frequency, so the reported AFREQ is used as is."""
    values = record.hazards[hazard]
    return _amount_cell(values, values.afreq)


@dataclass(frozen=True)
class AggregateResult:
    cell: Cell
    contributions: dict[HazardCode, float]  # per hazard, in the metric's unit (Not Applicable -> 0)
    not_applicable: tuple[HazardCode, ...]


PerHazard = Callable[[FemaCountyRecord, HazardCode], Cell]


def _aggregate(record: FemaCountyRecord, category: Category | None, per_hazard: PerHazard) -> AggregateResult:
    """Sum of per-hazard cells. Not Applicable counts as 0 (flagged); Insufficient Data or Unavailable makes
    the aggregate incomplete (never silently 0, D10)."""
    hazards = CATEGORY_HAZARDS[category] if category else tuple(HazardCode)
    contributions: dict[HazardCode, float] = {}
    not_applicable: list[HazardCode] = []
    incomplete_status: CellStatus | None = None
    for hazard in hazards:
        cell = per_hazard(record, hazard)
        if cell.status == CellStatus.NOT_APPLICABLE:
            contributions[hazard] = 0.0
            not_applicable.append(hazard)
        elif cell.status in (CellStatus.VALUE, CellStatus.ZERO):
            contributions[hazard] = cell.value or 0.0
        else:
            incomplete_status = incomplete_status or cell.status
    if incomplete_status is not None:
        return AggregateResult(
            Cell(value=None, status=incomplete_status), contributions, tuple(not_applicable)
        )
    total = sum(contributions.values())
    status = CellStatus.ZERO if total == 0 else CellStatus.VALUE
    return AggregateResult(Cell(value=total, status=status), contributions, tuple(not_applicable))


def aggregate_building_loss_rate(
    record: FemaCountyRecord, category: Category | None = None
) -> AggregateResult:
    """Building-loss index: sum of hazard losses per $1M of building value ($ per $1M/yr) over a category or
    all 10 hazards."""
    return _aggregate(record, category, building_loss_rate)


def aggregate_building_expected_annual_loss(
    record: FemaCountyRecord, category: Category | None = None
) -> AggregateResult:
    """Sum of hazard expected annual losses (USD/yr), same D10 rules as the index."""
    return _aggregate(record, category, building_expected_annual_loss)


# =========================================================================== weather metrics (M3)
# Open-Meteo ERA5 daily values for the hub's grid cell (hub timezone). A metric is computed over the valid
# (non-null) days of its variable only; `coverage` = valid days / days in the period. Nulls are never 0
# (D10). A "snowfall day" is a day with reported snowfall > 0 (D6); a "freezing day" has Tmin < 0 C.

WEATHER_SOURCE = "Open-Meteo ERA5"
WEATHER_LIMITATIONS = (LimitationCode.MODELLED_WEATHER,)
PERIOD_HELP = (
    "Weather metrics need 'period': either {start, end} as inclusive ISO dates, or {relative: "
    "last_calendar_year | year_to_date | last_n_years (with n: the last n complete calendar years, the "
    "default for 'the last n years') | last_n_years_to_date (with n: n calendar years including the current "
    "year so far) | last_n_days (with n: a rolling window ending yesterday)}. ERA5 data starts on "
    "1940-01-01; values are modelled, not station-measured."
)


@dataclass(frozen=True)
class WeatherMetricSpec:
    variable: WeatherVariable
    kind: str  # "count" | "share" | "sum" | "max"
    predicate: Callable[[float], bool] | None = None


WEATHER_SPECS: dict[str, WeatherMetricSpec] = {
    "snowfall_days": WeatherMetricSpec(WeatherVariable.SNOWFALL_SUM, "count", lambda v: v > 0),
    "snowfall_percentage": WeatherMetricSpec(WeatherVariable.SNOWFALL_SUM, "share", lambda v: v > 0),
    "total_snowfall": WeatherMetricSpec(WeatherVariable.SNOWFALL_SUM, "sum"),
    "freezing_days": WeatherMetricSpec(WeatherVariable.TEMPERATURE_2M_MIN, "count", lambda v: v < 0),
    "total_precipitation": WeatherMetricSpec(WeatherVariable.PRECIPITATION_SUM, "sum"),
    "maximum_wind_gust": WeatherMetricSpec(WeatherVariable.WIND_GUSTS_10M_MAX, "max"),
}


# [M12, D73] Every weather description says what kind of number it is, so ERA5 history for a period is never
# confused with FEMA's long-run frequencies (and the other way round).
WEATHER_BASIS = (
    " ERA5 reanalysis history for the requested period (modelled, not station-measured; not a FEMA long-run "
    "frequency)."
)


def _weather_definition(
    metric_id: str,
    label: str,
    unit: str,
    decimals: int,
    description: str,
    comparability: Literal["equal_coverage", "min_coverage"] = "equal_coverage",
    min_coverage: float | None = None,
    help: str = "",
) -> MetricDefinition:
    return MetricDefinition(
        metric_id=metric_id,
        label=label,
        description=description + WEATHER_BASIS,
        dimension=Dimension.DISRUPTION_EXPOSURE,
        unit=unit,
        source=WEATHER_SOURCE,
        requires_hazard=False,
        allows_category=False,
        release_based=False,
        decimals=decimals,
        limitation_codes=WEATHER_LIMITATIONS,
        comparability=comparability,
        min_coverage=min_coverage,
        help=help,
    )


REGISTRY.update(
    {
        "snowfall_days": _weather_definition(
            "snowfall_days",
            "Snow days",
            "days",
            0,
            "Days in the period with modelled daily snowfall > 0.",
            help="Days with any modelled snowfall in the period (ERA5 history, not station measurements).",
        ),
        "snowfall_percentage": _weather_definition(
            "snowfall_percentage",
            "Snow-day share",
            "%",
            2,
            "Snow days (snowfall > 0) as % of the days with a valid snowfall value in the period.",
            help="The share of the period's days with any modelled snowfall (ERA5 history).",
            # A share of observed days: comparable when nearly the whole period is observed (snow is
            # seasonal, so a share over a partial window is not representative), or, D61, when every
            # compared hub has identical observed days (e.g. the same ERA5-delayed days missing everywhere).
            comparability="min_coverage",
            min_coverage=0.95,
        ),
        "total_snowfall": _weather_definition(
            "total_snowfall",
            "Total snowfall",
            "cm",
            2,
            "Sum of modelled daily snowfall over the valid days of the period.",
            help="All modelled snowfall in the period added up, in cm (ERA5 history).",
        ),
        "freezing_days": _weather_definition(
            "freezing_days",
            "Freezing days",
            "days",
            0,
            "Days with modelled minimum temperature below 0 C.",
            help="Days in the period whose modelled minimum temperature was below 0 C (ERA5 history).",
        ),
        "total_precipitation": _weather_definition(
            "total_precipitation",
            "Total precipitation",
            "mm",
            1,
            "Sum of modelled daily precipitation (rain + snow water equivalent) over the valid days.",
            help="All modelled rain and melted snow in the period added up, in mm (ERA5 history).",
        ),
        "maximum_wind_gust": _weather_definition(
            "maximum_wind_gust",
            "Maximum wind gust",
            "km/h",
            1,
            "Highest modelled daily maximum wind gust in the period, with its date.",
            help="The strongest modelled wind gust in the period, in km/h, with its date (ERA5 history).",
        ),
    }
)


def is_weather(metric_id: str) -> bool:
    return metric_id in WEATHER_SPECS


def _validate_weather(definition: MetricDefinition, request: MetricRequest) -> MetricDefinition:
    if request.hazard is not None or request.category is not None:
        raise MetricValidationError(f"{definition.metric_id} takes no 'hazard' or 'category'.")
    if request.period is None:
        raise MetricValidationError(f"{definition.metric_id} needs a 'period'. {PERIOD_HELP}")
    return definition


def weather_cell(metric_id: str, weather: DailyWeather | None, start: date, end: date) -> Cell:
    """One weather metric for start..end (inclusive). Days outside the series or null count as missing:
    they lower `coverage` and are never treated as 0. No valid day -> `unavailable`."""
    spec = WEATHER_SPECS[metric_id]
    expected = (end - start).days + 1
    if weather is None:
        return Cell(status=CellStatus.UNAVAILABLE, coverage=Coverage(valid_days=0, expected_days=expected))
    series = weather.values[spec.variable]
    valid = [
        (d, v) for d, v in zip(weather.dates, series, strict=True) if start <= d <= end and v is not None
    ]
    coverage = Coverage(valid_days=len(valid), expected_days=expected)
    if not valid:
        return Cell(status=CellStatus.UNAVAILABLE, coverage=coverage)
    value_date: date | None = None
    if spec.kind in ("count", "share"):
        assert spec.predicate is not None
        hits = sum(1 for _, v in valid if spec.predicate(v))
        value = float(hits) if spec.kind == "count" else hits / len(valid) * 100
    elif spec.kind == "sum":
        value = sum(v for _, v in valid)
    else:  # max: the first day reaching the maximum
        value_date, value = max(valid, key=lambda dv: (dv[1], -dv[0].toordinal()))
    status = CellStatus.ZERO if value == 0 else CellStatus.VALUE
    return Cell(value=value, status=status, coverage=coverage, value_date=value_date)


# =========================================================================== source failures (M5b, QA-17)
# Readable wording for a per-hub source failure (`Cell.source_error`), shared by the engine's exclusion
# reasons, the run's source issues, the trace and the CSV. "Source failed (retry later)" must never read like
# "no data for this period".

SOURCE_NAMES: dict[str, str] = {FEMA_SOURCE: "FEMA National Risk Index", WEATHER_SOURCE: "Open-Meteo"}

SOURCE_ERROR_TEXT: dict[SourceErrorCode, str] = {
    SourceErrorCode.TIMEOUT: "did not respond in time",
    SourceErrorCode.RATE_LIMITED: "is limiting the number of requests",
    SourceErrorCode.UNAVAILABLE: "was temporarily unavailable",
    SourceErrorCode.REJECTED: "rejected the request",
    SourceErrorCode.INVALID_RESPONSE: "returned an unusable response",
    SourceErrorCode.DEADLINE: "could not be asked again within the analysis time limit",
}
RETRYABLE_SOURCE_ERRORS = frozenset(
    {
        SourceErrorCode.TIMEOUT,
        SourceErrorCode.RATE_LIMITED,
        SourceErrorCode.UNAVAILABLE,
        SourceErrorCode.DEADLINE,
    }
)


def source_failure_text(code: SourceErrorCode) -> str:
    """Short readable status of a failed source request, e.g. 'source failed (did not respond in time);
    try again later'. Used where the cell's source is already clear (a column or row of that source)."""
    retry = "; try again later" if code in RETRYABLE_SOURCE_ERRORS else ""
    return f"source failed ({SOURCE_ERROR_TEXT[code]}){retry}"


def source_failure_reason(source: str, code: SourceErrorCode) -> str:
    """Exclusion reason of a hub whose source request failed, e.g. 'unavailable: Open-Meteo did not respond in
    time; try again later' (never 'no data for the period')."""
    retry = "; try again later" if code in RETRYABLE_SOURCE_ERRORS else ""
    return f"unavailable: {SOURCE_NAMES.get(source, source)} {SOURCE_ERROR_TEXT[code]}{retry}"


def source_failure_message(source: str, code: SourceErrorCode, hub_names: list[str]) -> str:
    """One readable sentence for the answer's warning and the trace, e.g. 'Open-Meteo did not respond in time
    for Denver, CO and Miami, FL. Their values are shown as unavailable; try again later.'"""
    if len(hub_names) > 1:
        hubs = f"{', '.join(hub_names[:-1])} and {hub_names[-1]}"
        whose = "Their values are"
    else:
        hubs = hub_names[0] if hub_names else "some hubs"
        whose = "Its values are"
    retry = "; try again later" if code in RETRYABLE_SOURCE_ERRORS else ""
    return (
        f"{SOURCE_NAMES.get(source, source)} {SOURCE_ERROR_TEXT[code]} for {hubs}. "
        f"{whose} shown as unavailable{retry}."
    )


def source_of_key(key: str) -> str | None:
    """Source of a column key (`<metric_id>` or `<metric_id>:<period>`), e.g. for filter columns that are not
    matrix columns."""
    definition = REGISTRY.get(key.split(":", 1)[0])
    return definition.source if definition else None


# Readable cell statuses for CSV lines and exclusion reasons (QA-18, D51); the UI uses the same words.
CELL_STATUS_TEXT: dict[str, str] = {
    CellStatus.VALUE: "Value",
    CellStatus.ZERO: "Zero",
    CellStatus.NOT_APPLICABLE: "Not applicable",
    CellStatus.INSUFFICIENT_DATA: "Insufficient data",
    CellStatus.UNAVAILABLE: "Unavailable",
}
