"""Deterministic core: D10 normalisation, metrics, ranking (golden values from Phase 1)."""

from datetime import UTC, datetime

import pytest

from app import engine, metrics
from app.contracts import (
    Category,
    Cell,
    CellStatus,
    HazardCode,
    HubSnapshot,
    LimitationCode,
    Matrix,
    MetricRequest,
    Row,
)
from app.engine import SourceData
from app.hubs import load_registry
from app.sources.fema import normalise
from tests.fema_fixture import attributes_by_fips

NOW = datetime(2026, 12, 2, tzinfo=UTC)
AGG = MetricRequest(metric_id="aggregate_building_loss_rate")


@pytest.fixture(scope="module")
def records():
    return {fips: normalise(a) for fips, a in attributes_by_fips().items()}


@pytest.fixture(scope="module")
def hubs():
    reg = load_registry()
    return [reg.snapshot(h.hub_id) for h in reg.list_active()]


def test_golden_aggregate_ranking(records, hubs):
    m = engine.build_ranking(
        metric=AGG,
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    key = m.columns[0].key
    assert [r.hub_id for r in m.rows] == [
        "houston",
        "miami",
        "st_louis",
        "denver",
        "dallas",
        "chicago",
        "minneapolis",
        "detroit",
    ]
    assert [r.rank for r in m.rows] == [1, 2, 3, 4, 5, 6, 7, 8]
    expected = {  # [D79] $ per $1M of building value (the earlier %/yr x 10,000)
        "houston": 1890,
        "miami": 1640,
        "st_louis": 1420,
        "denver": 1360,
        "dallas": 1230,
        "chicago": 1220,
        "minneapolis": 894,
        "detroit": 749,
    }
    for r in m.rows:
        v = r.cells[key].value
        assert v == pytest.approx(expected[r.hub_id], abs=5 if v >= 1000 else 0.5), r.hub_id
    assert m.excluded == []
    assert m.columns[0].dataset_version == "December 2025"
    for code in (LimitationCode.BUILDING_INDEX_NOT_DISRUPTION, LimitationCode.POTENTIAL_HAZARD_OVERLAP):
        assert code in m.limitation_codes


def test_aggregate_equals_sum_of_hazard_rates(records):
    for record in records.values():
        agg = metrics.aggregate_building_loss_rate(record)
        per = sum(
            metrics.building_loss_rate(record, h).value or 0.0
            for h in HazardCode
            if record.hazards[h].status in (CellStatus.VALUE, CellStatus.ZERO)
        )
        assert agg.cell.value == pytest.approx(per)


def test_dominant_hazard_and_limit(records, hubs):
    m = engine.build_ranking(
        metric=AGG,
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=3,
        generated_at=NOW,
        sources=[],
    )
    assert [r.hub_id for r in m.rows] == ["houston", "miami", "st_louis"]
    assert set(m.context.dominant) == {"houston", "miami", "st_louis"}
    for d in m.context.dominant.values():
        assert 0 < d.share <= 1


def test_category_and_per_hazard_metrics(records, hubs):
    winter = engine.build_ranking(
        metric=MetricRequest(metric_id="aggregate_building_loss_rate", category=Category.WINTER),
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert winter.columns[0].key == "aggregate_building_loss_rate:winter"
    hrcn = engine.build_ranking(
        metric=MetricRequest(metric_id="building_loss_rate", hazard=HazardCode.HRCN),
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert hrcn.columns[0].key == "building_loss_rate:HRCN"
    # Inland hubs have Hurricane "Not Applicable" or no losses: never ranked above coastal ones.
    assert hrcn.rows[0].hub_id in {"houston", "miami"}


def test_validation_messages():
    with pytest.raises(metrics.MetricValidationError, match="requires a 'hazard'"):
        metrics.validate(MetricRequest(metric_id="building_loss_rate"))
    with pytest.raises(metrics.MetricValidationError, match="Unknown metric_id"):
        metrics.validate(MetricRequest(metric_id="shutdown_probability"))


def _attrs(label: str | None, alrb: float | None) -> dict:
    a = {
        "STCOFIPS": "99999",
        "COUNTY": "X",
        "STATEABBRV": "TX",
        "NRI_VER": "December 2025",
        "BUILDVALUE": 1e9,
    }
    for h in HazardCode:
        a[f"{h.value}_EALR"] = "Very Low"
        a[f"{h.value}_ALRB"] = 1e-6
    a["HRCN_EALR"], a["HRCN_ALRB"] = label, alrb
    return a


@pytest.mark.parametrize(
    ("label", "alrb", "status"),
    [
        ("Not Applicable", None, CellStatus.NOT_APPLICABLE),
        ("Insufficient Data", None, CellStatus.INSUFFICIENT_DATA),
        ("No Expected Annual Losses", 0, CellStatus.ZERO),
        ("Relatively High", 2e-5, CellStatus.VALUE),
        ("Relatively High", None, CellStatus.UNAVAILABLE),  # inconsistent
        ("Not Applicable", 1e-5, CellStatus.UNAVAILABLE),  # inconsistent
        ("Insufficient Data", 0, CellStatus.UNAVAILABLE),  # never treated as 0
        (None, 1e-5, CellStatus.UNAVAILABLE),
    ],
)
def test_d10_status_mapping(label, alrb, status):
    assert normalise(_attrs(label, alrb)).hazards[HazardCode.HRCN].status == status


def test_not_applicable_counts_zero_but_insufficient_data_is_incomplete():
    na = metrics.aggregate_building_loss_rate(normalise(_attrs("Not Applicable", None)))
    assert na.cell.status == CellStatus.VALUE and HazardCode.HRCN in na.not_applicable
    insufficient = metrics.aggregate_building_loss_rate(normalise(_attrs("Insufficient Data", None)))
    assert insufficient.cell.value is None and insufficient.cell.status == CellStatus.INSUFFICIENT_DATA


def test_missing_record_is_excluded_not_dropped(records, hubs):
    partial = {f: r for f, r in records.items() if f != "12086"}  # Miami missing
    m = engine.build_ranking(
        metric=AGG,
        hubs=hubs,
        data=SourceData(fema=partial),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert "miami" not in [r.hub_id for r in m.rows]
    assert [e.hub_id for e in m.excluded] == ["miami"]
    assert "unavailable" in m.excluded[0].reason
    assert LimitationCode.INCOMPLETE_DATA in m.limitation_codes


def _row(hub_id: str, value: float | None) -> Row:
    status = CellStatus.VALUE if value is not None else CellStatus.UNAVAILABLE
    return Row(hub_id=hub_id, hub_name=hub_id, cells={"m": Cell(value=value, status=status)})


def test_competition_ranking_ties_and_stable_order():
    rows = [_row("b", 1.0), _row("a", 2.0), _row("c", 1.0), _row("d", None), _row("e", 0.5)]
    ranked = engine.rank(rows, "m", "desc")
    assert [(r.hub_id, r.rank) for r in ranked] == [("a", 1), ("b", 2), ("c", 2), ("e", 4), ("d", None)]
    assert ranked[1].tied_with == ["c"]
    asc = engine.rank(rows, "m", "asc")
    assert [(r.hub_id, r.rank) for r in asc][:4] == [("e", 1), ("b", 2), ("c", 2), ("a", 4)]


def test_ranking_works_for_more_than_eight_hubs(records):
    """No hard-coded hub limit: 20 synthetic hubs reusing the fixture counties."""
    base = list(records.values())
    hubs, recs = [], {}
    for i in range(20):
        rec = base[i % len(base)]
        fips = f"{90000 + i:05d}"
        recs[fips] = rec.model_copy(update={"stcofips": fips})
        hubs.append(
            HubSnapshot(
                hub_id=f"hub_{i:02d}",
                revision=1,
                name=f"Hub {i}",
                lat=30.0,
                lon=-90.0,
                county_fips=fips,
                county_name="X",
                state="TX",
                census_region="South",
            )
        )
    m = engine.build_ranking(
        metric=AGG,
        hubs=hubs,
        data=SourceData(fema=recs),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert len(m.rows) == 20
    assert m.rows[0].rank == 1 and len(m.rows[0].tied_with) >= 1  # duplicated counties tie
    Matrix.model_validate_json(m.model_dump_json())  # round-trips


def test_summary_line(records, hubs):
    m = engine.build_ranking(
        metric=AGG,
        hubs=hubs,
        data=SourceData(fema=records),
        order="desc",
        limit=None,
        generated_at=NOW,
        sources=[],
    )
    assert engine.summarize(m) == (
        "ranking | aggregate_building_loss_rate | 8 hubs | FEMA NRI December 2025"
        " | hubs houston, miami, st_louis, denver, dallas, chicago, minneapolis, detroit"
        ' | labels aggregate_building_loss_rate = "Building-loss index" ($ per $1M/yr)'
    )


# ------------------------------------------------------------------- D79: loss per $1M of building value


@pytest.mark.parametrize(
    ("alrb", "percent", "shown"),
    [
        (0.00189, "0.189", "1,890"),  # 0.189 %/yr -> $1,890 per $1M per year
        (0.00000269, "0.000269", "2.69"),  # 0.000269 %/yr -> $2.69 per $1M per year
        (0.000000003, "0.0000003", "<0.01"),  # below the $0.01 display floor; the raw value is kept
    ],
)
def test_d79_loss_rate_is_dollars_per_million_of_building_value(alrb, percent, shown):
    cell = metrics.building_loss_rate(normalise(_attrs("Relatively High", alrb)), HazardCode.HRCN)
    assert cell.status == CellStatus.VALUE
    assert cell.value == pytest.approx(alrb * 1_000_000)
    assert cell.value == pytest.approx(float(percent) * 10_000)  # value_% x 10,000
    assert (
        metrics.format_display(
            cell.value, metrics.unit_for(MetricRequest(metric_id="building_loss_rate", hazard="HRCN")), 2
        )
        == shown
    )


@pytest.mark.parametrize(
    ("label", "alrb", "status"),
    [
        ("Not Applicable", None, CellStatus.NOT_APPLICABLE),
        ("Insufficient Data", None, CellStatus.INSUFFICIENT_DATA),
        ("No Expected Annual Losses", 0, CellStatus.ZERO),
    ],
)
def test_d79_unit_change_keeps_the_d10_statuses(label, alrb, status):
    cell = metrics.building_loss_rate(normalise(_attrs(label, alrb)), HazardCode.HRCN)
    assert cell.status == status
    assert cell.value == (0.0 if status == CellStatus.ZERO else None)  # never 0 for missing data


def test_d79_registry_units_and_conversions():
    assert metrics.REGISTRY["building_loss_rate"].unit == "$ per $1M/yr"
    assert metrics.REGISTRY["aggregate_building_loss_rate"].unit == "$ per $1M/yr"
    assert metrics.UNIT_CONVERSIONS[("%/yr", "$ per $1M/yr")] == 10_000
    units = {u for u, _ in metrics.HAZARD_FREQUENCY_BASIS.values()}
    assert units == {"events/yr", "days/yr", "modelled events/yr"}
