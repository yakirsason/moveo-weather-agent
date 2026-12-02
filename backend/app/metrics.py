"""Metric Registry: the single source of truth for metric definitions, validation, limitations and
calculation functions (D16, A3). Pure: no I/O, no store/agent imports.

FEMA NRI v1.20 metrics (M2), all release-based (no period, no grouping):
- `building_loss_rate` / `aggregate_building_loss_rate`: % of county building value per year (ALRB x 100);
- `building_expected_annual_loss`: USD/yr (EALB), per hazard or summed over a category / all 10 hazards;
- `building_exposure`: USD (EXPB), per hazard only (hazard exposures overlap);
- `hazard_frequency`: AFREQ, per hazard only, in the hazard's own v1.20 unit and record period. Frequencies
  are never summed across hazards (D8, research findings §4).
D10: Not Applicable counts as 0 in aggregates only (flagged); Insufficient Data is never 0.
Forbidden FEMA fields (never fetched, never computed): _ALR_NPCTL, _RISKS, _RISKR, _EALR ratings, ALR_VALB.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Dimension,
    FemaCountyRecord,
    FemaHazardValues,
    HazardCode,
    LimitationCode,
    LimitationView,
    MetricInfo,
    MetricRequest,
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

LIMITATION_TEXT: dict[LimitationCode, str] = {
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION: (
        "Building loss rates (per hazard, or summed as the building-loss prioritization index) are "
        "FEMA-modelled expected annual building damage as % of the county's own building value. They are "
        "normalised rates, not a probability of logistics disruption or shutdown, and not the company's "
        "operational or financial exposure."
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
        "N/A means FEMA marks the hazard 'Not Applicable' for that county (it is not modelled there). It is "
        "shown as N/A, never as 0 and never as missing data."
    ),
    LimitationCode.DESCRIPTIVE_NOT_TREND: (
        "Period-to-period changes are descriptive only, not statistically established trends."
    ),
    LimitationCode.MODELLED_WEATHER: (
        "Weather values are modelled ERA5 reanalysis for the hub's grid cell, not station measurements."
    ),
    LimitationCode.COUNTY_DOLLAR_SCALE: (
        "Dollar amounts (expected annual loss, exposure) scale with the total building value of the county, "
        "so large counties show large amounts; compare hubs with the loss rate (% of building value per "
        "year)."
    ),
    LimitationCode.FREQUENCY_BASIS_DIFFERS: (
        "FEMA annualized frequencies use hazard-specific units (events/yr or event-days/yr) and record "
        "periods (NRI v1.20 Technical Documentation, Table 5). Compare them only within one hazard; they are "
        "never summed or compared across hazards."
    ),
}

FEMA_LIMITATIONS = (
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION,
    LimitationCode.RELEASE_BASED_ESTIMATE,
    LimitationCode.COUNTY_LEVEL_PROXY,
)

# FEMA NRI v1.20 annualized frequency (AFREQ): unit and period of record per hazard (research findings §4).
HAZARD_FREQUENCY_BASIS: dict[HazardCode, tuple[str, str]] = {
    HazardCode.WNTW: ("event-days/yr", "2005-2024"),
    HazardCode.CWAV: ("event-days/yr", "2005-2024"),
    HazardCode.ISTM: ("event-days/yr", "1946-2014"),
    HazardCode.IFLD: ("event-days/yr", "1996-2023"),
    HazardCode.CFLD: ("modelled events/yr", "modelled floodplain + high-tide flooding"),
    HazardCode.HRCN: ("events/yr", "Atlantic 1851-2024"),
    HazardCode.TRND: ("events/yr", "1986-2023"),
    HazardCode.HAIL: ("events/yr", "1986-2023"),
    HazardCode.SWND: ("events/yr", "1986-2023"),
    HazardCode.HWAV: ("event-days/yr", "2005-2024"),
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

    @property
    def hazard_param(self) -> Literal["required", "optional", "none"]:
        if self.requires_hazard:
            return "required"
        return "optional" if self.allows_hazard else "none"


REGISTRY: dict[str, MetricDefinition] = {
    # ----------------------------------------------------------------------- FEMA NRI (M1, M2)
    "building_loss_rate": MetricDefinition(
        metric_id="building_loss_rate",
        label="Building loss rate",
        description="FEMA expected annual building loss for one hazard as % of total county building value.",
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit="%/yr",
        source=FEMA_SOURCE,
        requires_hazard=True,
        allows_category=False,
        release_based=True,
        decimals=6,
        limitation_codes=FEMA_LIMITATIONS,
    ),
    "aggregate_building_loss_rate": MetricDefinition(
        metric_id="aggregate_building_loss_rate",
        label="Building-loss index",
        description=(
            "Sum of the building loss rates of the 10 selected hazards (or of one category), as % of county "
            "building value per year. Prioritization index, not a disruption probability."
        ),
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit="%/yr",
        source=FEMA_SOURCE,
        requires_hazard=False,
        allows_category=True,
        release_based=True,
        decimals=4,
        limitation_codes=(*FEMA_LIMITATIONS, LimitationCode.POTENTIAL_HAZARD_OVERLAP),
    ),
    "building_expected_annual_loss": MetricDefinition(
        metric_id="building_expected_annual_loss",
        label="Building expected annual loss",
        description=(
            "FEMA expected annual building loss in USD per year, for one hazard, or summed over a category "
            "or all 10 hazards. Scales with county size; use loss rates to compare hubs."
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
    ),
    "hazard_frequency": MetricDefinition(
        metric_id="hazard_frequency",
        label="Annualized frequency",
        description=(
            "FEMA annualized frequency of one hazard in the county, in that hazard's own unit (events/yr or "
            "event-days/yr) and record period. Disruption-exposure context; never summed across hazards."
        ),
        dimension=Dimension.DISRUPTION_EXPOSURE,
        unit="per hazard (events/yr or event-days/yr)",
        source=FEMA_SOURCE,
        requires_hazard=True,
        allows_category=False,
        release_based=True,
        decimals=4,
        limitation_codes=(
            LimitationCode.RELEASE_BASED_ESTIMATE,
            LimitationCode.COUNTY_LEVEL_PROXY,
            LimitationCode.FREQUENCY_BASIS_DIFFERS,
        ),
        hazard_basis=HAZARD_FREQUENCY_BASIS,
    ),
    # ----------------------------------------------------------------------- weather (M3)
}


class MetricValidationError(ValueError):
    """Invalid metric request; the message is written to be returned to the model as a correction."""


def validate(request: MetricRequest) -> MetricDefinition:
    definition = REGISTRY.get(request.metric_id)
    if definition is None:
        raise MetricValidationError(
            f"Unknown metric_id {request.metric_id!r}. Available: {', '.join(sorted(REGISTRY))}."
        )
    if request.category is not None and not definition.allows_category:
        if definition.metric_id == "hazard_frequency":
            raise MetricValidationError(
                "hazard_frequency is reported per hazard only: each hazard has its own unit (events/yr or "
                "event-days/yr) and record period, so frequencies are never summed across hazards or "
                "categories. Request each hazard as a separate metric (e.g. WNTW, CWAV and ISTM for winter)."
            )
        raise MetricValidationError(
            f"{definition.metric_id} does not take a 'category'; request one hazard at a time."
        )
    if definition.requires_hazard and request.hazard is None:
        raise MetricValidationError(f"{definition.metric_id} requires a 'hazard' (one of {_hazard_list()}).")
    if definition.hazard_param == "none" and request.hazard is not None:
        raise MetricValidationError(
            f"{definition.metric_id} does not take a 'hazard'; use 'category' instead, or use "
            "building_loss_rate for a single hazard."
        )
    if request.hazard is not None and request.category is not None:
        raise MetricValidationError(f"{definition.metric_id}: give either 'hazard' or 'category', not both.")
    # `MetricRequest.period` arrives with M3 (PeriodSpec); FEMA NRI metrics are release-based: never a period.
    if definition.release_based and getattr(request, "period", None) is not None:
        raise MetricValidationError(
            f"{definition.metric_id} is a FEMA NRI v1.20 release-based long-term estimate, not a statistic "
            "for a particular year: remove the 'period'. Use a weather metric for a specific period."
        )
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
        timing = "release-based, no period" if d.release_based else "takes a period"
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
    """ALRB x 100: % of county building value per year."""
    values = record.hazards[hazard]
    return _amount_cell(values, values.alrb, 100)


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
    """Building-loss index: sum of hazard loss rates (%/yr) over a category or all 10 hazards."""
    return _aggregate(record, category, building_loss_rate)


def aggregate_building_expected_annual_loss(
    record: FemaCountyRecord, category: Category | None = None
) -> AggregateResult:
    """Sum of hazard expected annual losses (USD/yr), same D10 rules as the index."""
    return _aggregate(record, category, building_expected_annual_loss)
