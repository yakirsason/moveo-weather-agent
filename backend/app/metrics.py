"""Metric Registry: the single source of truth for metric definitions, validation, limitations and
calculation functions (D16, A3). Pure: no I/O, no store/agent imports.

Values are expressed in % of county building value per year (FEMA ALRB fraction x 100).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.contracts import (
    Category,
    Cell,
    CellStatus,
    Dimension,
    FemaCountyRecord,
    HazardCode,
    LimitationCode,
    MetricRequest,
)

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
        "This is a building-loss prioritization index (FEMA-modelled expected annual building damage as % "
        "of county building value). It is not a probability of logistics disruption, a shutdown "
        "probability or a forecast of the company's losses."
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
        "Hazards FEMA marks 'Not Applicable' for a county contribute 0 to the aggregate and are flagged."
    ),
    LimitationCode.IFLD_DOMINANT: (
        "Inland flooding is the dominant contributor for most hubs, so the aggregate ranking largely "
        "reflects inland-flood exposure; check per-hazard values for other drivers."
    ),
    LimitationCode.INCOMPLETE_DATA: (
        "Some values are unavailable or marked 'Insufficient Data' by FEMA; affected hubs are not ranked "
        "on incomplete data."
    ),
    LimitationCode.DESCRIPTIVE_NOT_TREND: (
        "Period-to-period changes are descriptive only, not statistically established trends."
    ),
    LimitationCode.MODELLED_WEATHER: (
        "Weather values are modelled ERA5 reanalysis for the hub's grid cell, not station measurements."
    ),
}

FEMA_LIMITATIONS = (
    LimitationCode.BUILDING_INDEX_NOT_DISRUPTION,
    LimitationCode.RELEASE_BASED_ESTIMATE,
    LimitationCode.COUNTY_LEVEL_PROXY,
)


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


REGISTRY: dict[str, MetricDefinition] = {
    "building_loss_rate": MetricDefinition(
        metric_id="building_loss_rate",
        label="Building loss rate",
        description="FEMA expected annual building loss for one hazard as % of total county building value.",
        dimension=Dimension.PHYSICAL_ASSET_RISK,
        unit="%/yr",
        source="FEMA NRI",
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
        source="FEMA NRI",
        requires_hazard=False,
        allows_category=True,
        release_based=True,
        decimals=4,
        limitation_codes=(*FEMA_LIMITATIONS, LimitationCode.POTENTIAL_HAZARD_OVERLAP),
    ),
}


class MetricValidationError(ValueError):
    """Invalid metric request; the message is written to be returned to the model as a correction."""


def validate(request: MetricRequest) -> MetricDefinition:
    definition = REGISTRY.get(request.metric_id)
    if definition is None:
        raise MetricValidationError(
            f"Unknown metric_id {request.metric_id!r}. Available: {', '.join(sorted(REGISTRY))}."
        )
    if definition.requires_hazard and request.hazard is None:
        raise MetricValidationError(f"{definition.metric_id} requires a 'hazard' (one of {_hazard_list()}).")
    if not definition.requires_hazard and request.hazard is not None:
        raise MetricValidationError(
            f"{definition.metric_id} does not take a 'hazard'; use 'category' instead."
        )
    if request.category is not None and not definition.allows_category:
        raise MetricValidationError(f"{definition.metric_id} does not take a 'category'.")
    return definition


def column_key(request: MetricRequest) -> str:
    parts = [request.metric_id]
    if request.hazard:
        parts.append(request.hazard.value)
    if request.category:
        parts.append(request.category.value.replace(" ", "_").lower())
    return ":".join(parts)


def column_label(request: MetricRequest) -> str:
    definition = REGISTRY[request.metric_id]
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
        params = (
            "hazard (required)"
            if d.requires_hazard
            else ("category (optional)" if d.allows_category else "-")
        )
        lines.append(f"- {d.metric_id} [{d.dimension.value}, {d.unit}, params: {params}]: {d.description}")
    lines.append(f"  Hazards: {_hazard_list()}.")
    lines.append(f"  Categories: {', '.join(c.value for c in Category)}.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- calculations


def building_loss_rate(record: FemaCountyRecord, hazard: HazardCode) -> Cell:
    values = record.hazards[hazard]
    if values.status in (CellStatus.VALUE, CellStatus.ZERO):
        pct = (values.alrb or 0.0) * 100
        return Cell(value=pct, status=CellStatus.ZERO if pct == 0 else CellStatus.VALUE)
    return Cell(value=None, status=values.status)


@dataclass(frozen=True)
class AggregateResult:
    cell: Cell
    contributions: dict[HazardCode, float]  # %/yr per hazard (Not Applicable -> 0)
    not_applicable: tuple[HazardCode, ...]


def aggregate_building_loss_rate(
    record: FemaCountyRecord, category: Category | None = None
) -> AggregateResult:
    """Sum of hazard ALRBs. Not Applicable counts as 0 (flagged); Insufficient Data or Unavailable
    makes the aggregate incomplete (never silently 0, D10)."""
    hazards = CATEGORY_HAZARDS[category] if category else tuple(HazardCode)
    contributions: dict[HazardCode, float] = {}
    not_applicable: list[HazardCode] = []
    incomplete_status: CellStatus | None = None
    for hazard in hazards:
        values = record.hazards[hazard]
        if values.status == CellStatus.NOT_APPLICABLE:
            contributions[hazard] = 0.0
            not_applicable.append(hazard)
        elif values.status in (CellStatus.VALUE, CellStatus.ZERO):
            contributions[hazard] = (values.alrb or 0.0) * 100
        else:
            incomplete_status = incomplete_status or values.status
    if incomplete_status is not None:
        return AggregateResult(
            Cell(value=None, status=incomplete_status), contributions, tuple(not_applicable)
        )
    total = sum(contributions.values())
    status = CellStatus.ZERO if total == 0 else CellStatus.VALUE
    return AggregateResult(Cell(value=total, status=status), contributions, tuple(not_applicable))
