"""Presentation (M6): every component type is resolved generically from the Matrix shape, values are copied
from evidence (never recomputed), incompatible components are rejected, and the CSV export carries the same
view at full precision. Also writes/compares the CSV-parity fixture used by the frontend formatter test."""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app import metrics, presentation
from app.contracts import (
    AgentAnswer,
    Category,
    Cell,
    CellStatus,
    Column,
    ComparisonContext,
    Coverage,
    Dimension,
    DominantHazard,
    Exclusion,
    HazardCode,
    HubBreakdownContext,
    LimitationCode,
    Matrix,
    MatrixKind,
    PeriodRange,
    RankAmongHubs,
    RankingContext,
    Row,
    SourceErrorCode,
    SourceRef,
    TableComponent,
    TimeSeriesContext,
)

GENERATED = datetime(2026, 12, 2, tzinfo=UTC)
PARITY_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "test" / "fixtures"
FEMA_SOURCE = SourceRef(
    name="FEMA National Risk Index (Counties)",
    dataset_version="December 2025",
    url="https://example.invalid/fema",
    accessed_at=GENERATED,
    attribution_text="This product uses the FEMA National Risk Index ...",
)


def _col(key: str, label: str, unit: str = "$ per $1M/yr", decimals: int = 2, **kw: object) -> Column:
    """[D79] FEMA loss columns default to $ per $1M of building value (the earlier %/yr x 10,000)."""
    return Column.model_validate(
        {
            "key": key,
            "metric_id": key.split(":")[0],
            "label": label,
            "unit": unit,
            "dimension": Dimension.PHYSICAL_ASSET_RISK,
            "source": "FEMA NRI",
            "dataset_version": "December 2025",
            "decimals": decimals,
            **kw,
        }
    )


def _v(value: float | None, status: CellStatus = CellStatus.VALUE, coverage: Coverage | None = None) -> Cell:
    return Cell(value=value, status=status, coverage=coverage)


def ranking() -> Matrix:
    key = "aggregate_building_loss_rate"
    values = [
        ("houston", "Houston, TX", 1894.784115786227, 1),
        ("miami", "Miami, FL", 1637.1354366511184, 2),
        ("st_louis", "St. Louis, MO", 1418.6180460779274, 3),
        ("denver", "Denver, CO", (0.1 + 0.2) * 10_000, 4),  # 3000.0000000000005: full precision survives CSV
        ("chicago", "Chicago, IL", 1e-03, 5),  # D79: shown as <0.01, exported in full
        ("detroit", "Detroit, MI", 0.0, 6),
    ]
    rows = [
        Row(
            hub_id=h,
            hub_name=n,
            rank=r,
            cells={key: _v(v, CellStatus.ZERO if v == 0 else CellStatus.VALUE)},
        )
        for h, n, v, r in values
    ]
    return Matrix(
        evidence_id="E1",
        kind=MatrixKind.RANKING,
        columns=[_col(key, "Building-loss index")],
        rows=rows,
        context=RankingContext(
            sort_column=key, dominant={"houston": DominantHazard(hazard=HazardCode.IFLD, share=0.62)}
        ),
        excluded=[Exclusion(hub_id="dallas", reason="no comparable value (insufficient_data)")],
        limitation_codes=[LimitationCode.BUILDING_INDEX_NOT_DISRUPTION],
        sources=[FEMA_SOURCE],
        generated_at=GENERATED,
    )


def comparison() -> Matrix:
    cols = [
        _col("building_loss_rate:HRCN", "Building loss per $1M - Hurricane"),
        _col("building_loss_rate:IFLD", "Building loss per $1M - Inland Flooding"),
        _col("hazard_frequency:HRCN", "Hurricane frequency", unit="events/yr", decimals=3),
    ]
    rows = [
        Row(
            hub_id="miami",
            hub_name="Miami, FL",
            cells={
                cols[0].key: _v(806.9312333480552),
                cols[1].key: _v(123.45678901234),
                cols[2].key: _v(0.6),
            },
        ),
        Row(
            hub_id="houston",
            hub_name="Houston, TX",
            cells={
                cols[0].key: _v(510.2848699428368),
                cols[1].key: _v(1100.0),
                cols[2].key: _v(None, CellStatus.NOT_APPLICABLE),
            },
        ),
    ]
    return Matrix(
        evidence_id="E2",
        kind=MatrixKind.COMPARISON,
        columns=cols,
        rows=rows,
        context=ComparisonContext(),
        generated_at=GENERATED,
    )


def time_series() -> Matrix:
    period = PeriodRange(start=date(2021, 1, 1), end=date(2025, 12, 31))
    col = _col("total_snowfall", "Total snowfall", unit="cm", decimals=1, period=period, group_by="year")
    col = col.model_copy(
        update={
            "dimension": Dimension.DISRUPTION_EXPOSURE,
            "source": "Open-Meteo ERA5",
            "dataset_version": "ERA5",
        }
    )
    rows = []
    for hub_id, name, base in (("denver", "Denver, CO", 100.0), ("miami", "Miami, FL", 0.0)):
        for i, year in enumerate(range(2021, 2026)):
            value = base + i * 3.25 if base else 0.0
            status = CellStatus.ZERO if value == 0 else CellStatus.VALUE
            cov = Coverage(valid_days=360 if year == 2025 else 365, expected_days=365)
            rows.append(
                Row(
                    hub_id=hub_id,
                    hub_name=name,
                    period_label=str(year),
                    cells={col.key: _v(value, status, cov)},
                )
            )
    return Matrix(
        evidence_id="E3",
        kind=MatrixKind.TIME_SERIES,
        columns=[col],
        rows=rows,
        context=TimeSeriesContext(group_by="year"),
        limitation_codes=[LimitationCode.DESCRIPTIVE_NOT_TREND],
        generated_at=GENERATED,
    )


def breakdown() -> Matrix:
    col = _col("building_loss_rate", "Building loss per $1M")
    rows = [
        Row(hub_id="houston", hub_name="Houston, TX", hazard=h, cells={col.key: _v(v)})
        for h, v in ((HazardCode.IFLD, 1170.0), (HazardCode.HRCN, 510.0), (HazardCode.TRND, 40.0))
    ]
    rows.append(
        Row(
            hub_id="houston",
            hub_name="Houston, TX",
            hazard=HazardCode.CWAV,
            cells={col.key: _v(None, CellStatus.INSUFFICIENT_DATA)},
        )
    )
    return Matrix(
        evidence_id="E4",
        kind=MatrixKind.HUB_BREAKDOWN,
        columns=[col],
        rows=rows,
        context=HubBreakdownContext(
            hub_id="houston",
            index=_v(1894.784115786227),
            index_rank=RankAmongHubs(rank=1, of=8),
            dominant=DominantHazard(hazard=HazardCode.IFLD, share=0.6174),
            shares={HazardCode.IFLD: 0.6174, HazardCode.HRCN: 0.2692, HazardCode.TRND: 0.0211},
            # [M12b] category totals reach the CSV-parity fixture, so the frontend checks its display of
            # them against the export (a missing total stays a status, never 0: D10)
            category_totals={
                Category.WINTER: _v(None, CellStatus.INSUFFICIENT_DATA),
                Category.FLOOD: _v(1171.234),
                Category.HURRICANE: _v(512.345),
                Category.SEVERE_STORM: _v(43.219),
                Category.HEAT: _v(0.00123),  # D79: below the $0.01 display floor
            },
            hazard_ranks={
                HazardCode.IFLD: RankAmongHubs(rank=1, of=8),
                HazardCode.HRCN: RankAmongHubs(rank=2, of=8, tied_with=[]),
                HazardCode.TRND: RankAmongHubs(rank=5, of=8),
                HazardCode.CWAV: RankAmongHubs(rank=None, of=7),
            },
        ),
        generated_at=GENERATED,
    )


def comp(type_: str, eid: str, **kw: object) -> TableComponent:
    return TableComponent.model_validate({"type": type_, "evidence_id": eid, **kw})


# --------------------------------------------------------------------------- resolution


def test_table_view_copies_evidence_and_keeps_exclusions():
    m = ranking()
    t = presentation.resolve_component(m, comp("table", "E1", top_n=3), "c1")
    assert [r.hub_id for r in t.rows] == ["houston", "miami", "st_louis"]
    assert [r.cells["aggregate_building_loss_rate"] for r in t.rows] == [
        r.cells["aggregate_building_loss_rate"] for r in m.rows[:3]
    ]
    assert t.rows[0].dominant_hazard == HazardCode.IFLD and t.rows[0].dominant_share == 0.62
    assert t.excluded == m.excluded
    assert t.hub_names["houston"] == "Houston, TX"
    assert t.matrix_kind == MatrixKind.RANKING
    assert t.subtitle == (
        "Building-loss index: expected annual building loss per $1M of building value, summed over hazards | "
        "FEMA NRI December 2025 (long-term estimate, not a specific year)"
    )
    assert t.csv_url is not None and t.csv_url.startswith("/api/conversations/c1/evidence/E1.csv?view=")


def test_bar_chart_series_are_the_evidence_cells():
    m = ranking()
    chart = presentation.resolve_component(m, comp("bar_chart", "E1"))
    assert chart.axis_label == "Hub"
    assert len(chart.series) == 1
    points = chart.series[0].points
    assert [p.label for p in points] == [r.hub_name for r in m.rows]
    assert [p.cell for p in points] == [r.cells["aggregate_building_loss_rate"] for r in m.rows]


def test_chart_never_mixes_units_and_reports_missing_values():
    chart = presentation.resolve_component(comparison(), comp("bar_chart", "E2"))
    assert [s.column_key for s in chart.series] == ["building_loss_rate:HRCN", "building_loss_rate:IFLD"]
    assert any("Hurricane frequency" in n for n in chart.notes)  # different unit: left out, not merged
    # the table (and CSV) of the same view still has every column
    assert [c.key for c in chart.columns] == [c.key for c in comparison().columns]


def test_line_chart_one_series_per_hub_over_periods():
    m = time_series()
    chart = presentation.resolve_component(m, comp("line_chart", "E3"))
    assert chart.axis_label == "Period"
    assert [s.hub_id for s in chart.series] == ["denver", "miami"]
    assert [p.label for p in chart.series[0].points] == ["2021", "2022", "2023", "2024", "2025"]
    assert chart.series[0].points[-1].cell.coverage == Coverage(valid_days=360, expected_days=365)
    assert chart.series[1].points[0].cell.status == CellStatus.ZERO
    assert "2021-01-01 to 2025-12-31" in (chart.subtitle or "") and "by year" in (chart.subtitle or "")
    assert chart.rows[0].period_label == "2021"


def test_breakdown_points_are_hazards_and_missing_values_are_noted():
    chart = presentation.resolve_component(breakdown(), comp("breakdown", "E4"))
    assert chart.axis_label == "Hazard"
    assert [p.label for p in chart.series[0].points][:2] == ["Inland Flooding", "Hurricane"]
    assert chart.series[0].points[-1].cell.value is None  # insufficient data is never 0
    assert any("Cold Wave (insufficient data)" in n for n in chart.notes)
    assert chart.rows[0].hazard == HazardCode.IFLD


def test_metric_cards_one_card_per_value():
    cards = presentation.resolve_component(comparison(), comp("metric_cards", "E2", hub_ids=["miami"]))
    assert len(cards.cards) == 3
    assert cards.cards[0].hub_name == "Miami, FL"
    assert cards.cards[0].cell == comparison().rows[0].cells["building_loss_rate:HRCN"]


@pytest.mark.parametrize(
    ("matrix", "component", "fragment"),
    [
        (ranking, comp("line_chart", "E1"), "line_chart needs a time_series"),
        (ranking, comp("breakdown", "E1"), "breakdown needs a hub_breakdown"),
        (time_series, comp("metric_cards", "E3"), "metric_cards would show 10 values (max 6)"),
    ],
)
def test_incompatible_components_are_rejected(matrix, component, fragment, monkeypatch):
    monkeypatch.setattr(presentation, "MAX_METRIC_CARDS", 6)
    assert fragment in (presentation.component_problem(matrix(), component) or "")


@pytest.mark.parametrize(
    ("matrix", "component"),
    [
        (ranking, comp("bar_chart", "E1")),
        (ranking, comp("table", "E1")),
        (time_series, comp("line_chart", "E3")),
        (time_series, comp("bar_chart", "E3")),
        (breakdown, comp("breakdown", "E4")),
        (comparison, comp("metric_cards", "E2")),
    ],
)
def test_compatible_components_pass(matrix, component):
    assert presentation.component_problem(matrix(), component) is None


# --------------------------------------------------------------------------- CSV


def _csv_rows(text: str) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def test_csv_has_header_comments_and_full_precision_values():
    m = ranking()
    text = presentation.matrix_csv(m, comp("table", "E1"))
    comments = [line for line in text.splitlines() if line.startswith("#")]
    assert comments[0].startswith("# Evidence E1 (ranking)")
    assert any("FEMA NRI December 2025" in c for c in comments)
    assert any(c.startswith("# Attribution: This product uses the FEMA") for c in comments)
    assert any("Excluded dallas" in c for c in comments)
    rows = _csv_rows(text)
    assert [float(r["value"]) for r in rows] == [
        r.cells["aggregate_building_loss_rate"].value for r in m.rows
    ]
    assert rows[3]["value"] == "3000.0000000000005"
    assert rows[5]["status"] == "Zero"


def test_csv_rows_are_readable_plain_decimals_without_machine_keys():
    """QA-18 / D39: hub names, hazard names and readable statuses in data rows; machine keys only in the
    '#' header lines; plain decimals (no scientific notation) at full precision; no repeated source text."""
    ranking_csv = presentation.matrix_csv(ranking(), comp("table", "E1"))
    rows = _csv_rows(ranking_csv)
    assert "hub_id" not in rows[0] and rows[0]["hub_name"] == "Houston, TX"
    chicago = next(r for r in rows if r["hub_name"] == "Chicago, IL")
    assert chicago["value"] == "0.001" and float(chicago["value"]) == 1e-03  # shown <0.01, exported in full
    assert not any("e-" in r["value"] or "e+" in r["value"] for r in rows)
    assert "# Hub houston: Houston, TX" in ranking_csv.splitlines()
    breakdown_rows = _csv_rows(presentation.matrix_csv(breakdown(), comp("table", "E4")))
    assert [r["hazard"] for r in breakdown_rows][:2] == ["Inland Flooding", "Hurricane"]
    assert breakdown_rows[-1]["status"] == "Insufficient data"
    data_lines = [line for line in ranking_csv.splitlines()[1:] if not line.startswith("#")]
    assert not any("houston" in line or "aggregate_building_loss_rate" in line for line in data_lines)
    weather_csv = presentation.matrix_csv(time_series(), comp("table", "E3"))
    assert "source Open-Meteo ERA5 |" in weather_csv and "ERA5 ERA5" not in weather_csv
    assert "source FEMA NRI December 2025 |" in ranking_csv


def test_csv_status_of_a_failed_source_says_retry_later():
    failed = Cell(status=CellStatus.UNAVAILABLE, source_error=SourceErrorCode.TIMEOUT)
    m = ranking().model_copy(
        update={
            "rows": [
                Row(hub_id="denver", hub_name="Denver, CO", cells={"aggregate_building_loss_rate": failed})
            ]
        }
    )
    (row,) = _csv_rows(presentation.matrix_csv(m, comp("table", "E1")))
    assert row["value"] == ""
    assert row["status"] == "Unavailable: source failed (did not respond in time); try again later"


def test_csv_follows_the_component_view_and_keeps_status_and_coverage():
    text = presentation.matrix_csv(comparison(), comp("table", "E2", hub_ids=["houston"]))
    rows = _csv_rows(text)
    assert {r["hub_name"] for r in rows} == {"Houston, TX"}
    na = next(r for r in rows if r["metric"] == "Hurricane frequency")
    assert na["value"] == "" and na["status"] == "Not applicable"
    ts = _csv_rows(presentation.matrix_csv(time_series(), comp("line_chart", "E3")))
    assert ts[4]["period"] == "2025" and (ts[4]["valid_days"], ts[4]["expected_days"]) == ("360", "365")


def _parity_payload() -> tuple[str, str]:
    """(RunView component JSON, CSV) for the same views: the frontend test formats both with the shared
    formatter and requires identical text (CSV parity, docs/architecture.md §5.7)."""
    views = [
        (ranking(), comp("table", "E1")),
        (comparison(), comp("table", "E2")),
        (time_series(), comp("line_chart", "E3")),
        (breakdown(), comp("breakdown", "E4")),
    ]
    components = [presentation.resolve_component(m, c, "parity").model_dump(mode="json") for m, c in views]
    csvs = {c.evidence_id: presentation.matrix_csv(m, c) for m, c in views}
    return json.dumps(components, indent=2, sort_keys=True) + "\n", json.dumps(csvs, indent=2) + "\n"


def test_csv_parity_fixture_is_current():
    components, csvs = _parity_payload()
    if os.environ.get("UPDATE_PARITY_FIXTURES"):
        PARITY_DIR.mkdir(parents=True, exist_ok=True)
        (PARITY_DIR / "parity-components.json").write_text(components, encoding="utf-8")
        (PARITY_DIR / "parity-csv.json").write_text(csvs, encoding="utf-8")
    assert (PARITY_DIR / "parity-components.json").read_text(encoding="utf-8") == components, (
        "Run UPDATE_PARITY_FIXTURES=1 pytest tests/test_presentation.py"
    )
    assert (PARITY_DIR / "parity-csv.json").read_text(encoding="utf-8") == csvs


# --------------------------------------------------------------------------- QA-05, QA-07


def test_loss_rates_use_significant_digits_other_units_use_decimals():
    rate = presentation.resolve_component(ranking(), comp("table", "E1")).columns[0]
    assert rate.significant_digits == 3 and rate.decimals == 2  # registry decimals stay in the contract
    assert (rate.min_decimals, rate.display_floor) == (0, 0.01)  # [D79] whole dollars from $100; <0.01
    snow = presentation.resolve_component(time_series(), comp("table", "E3")).columns[0]
    assert snow.significant_digits is None and snow.decimals == 1
    assert "displayed with 3 significant digits" in presentation.matrix_csv(ranking(), comp("table", "E1"))


def test_d50_breakdown_context_is_copied_into_the_component_and_the_csv():
    """D50 / QA-16: index, index rank, per-hazard share and rank come from the stored context, unchanged."""
    m = breakdown()
    resolved = presentation.resolve_component(m, comp("breakdown", "E4"))
    b = resolved.breakdown
    assert b is not None and b.hub_id == "houston"
    assert b.index == m.context.index and b.index_rank == RankAmongHubs(rank=1, of=8)
    assert b.hazards[HazardCode.IFLD].share == 0.6174 and b.hazards[HazardCode.IFLD].rank.rank == 1
    assert b.hazards[HazardCode.CWAV].share is None and b.hazards[HazardCode.CWAV].rank.rank is None
    assert presentation.resolve_component(ranking(), comp("table", "E1")).breakdown is None
    text = presentation.matrix_csv(m, comp("breakdown", "E4"))
    assert (
        "# Building-loss index of Houston, TX: 1894.784115786227 $ per $1M/yr | rank 1 of 8 among active hubs"
        in text
    )
    rows = {r["hazard"]: r for r in _csv_rows(text)}
    assert (rows["Inland Flooding"]["share_of_index"], rows["Inland Flooding"]["rank_among_hubs"]) == (
        "0.6174",
        "1 of 8",
    )
    assert (rows["Cold Wave"]["share_of_index"], rows["Cold Wave"]["rank_among_hubs"]) == ("", "")


def test_caveats_that_repeat_a_shown_limitation_are_dropped():
    lims = presentation._limitations([ranking()])  # BUILDING_INDEX_NOT_DISRUPTION
    caveats = [
        "This index is not a probability of disruption.",
        "Facility elevation was not considered.",
        "Facility elevation was not considered.",
        lims[0].text,
    ]
    assert presentation.dedupe_caveats(caveats, lims) == ["Facility elevation was not considered."]
    # a caveat about a limitation that is NOT shown in this run is kept
    assert presentation.dedupe_caveats(["Trends are descriptive only."], lims) == [
        "Trends are descriptive only."
    ]


def test_caveats_restating_a_limitation_by_containment_or_wording_are_dropped():
    """QA-05 (M5b): containment and near-complete word overlap also count as restating a shown limitation;
    limitations added after M6 (clipped period, not comparable, county dollar scale) have key phrases."""
    lims = [
        presentation.LimitationView(code=c, text=metrics.LIMITATION_TEXT[c])
        for c in (
            LimitationCode.PERIOD_CLIPPED,
            LimitationCode.COUNTY_DOLLAR_SCALE,
            LimitationCode.NOT_APPLICABLE_HAZARD,
        )
    ]
    caveats = [
        "Results cover the effective period shown.",  # key phrase (PERIOD_CLIPPED)
        "results cover the effective period shown, not the full requested period",  # containment
        "Dollar amounts scale with county building value; compare loss rates instead.",  # key phrase
        "Coastal flooding is not modelled for Denver.",  # different point: kept
        "Hazards marked Not applicable are not modelled for that county.",  # NOT_APPLICABLE_HAZARD
    ]
    assert presentation.dedupe_caveats(caveats, lims) == ["Coastal flooding is not modelled for Denver."]


def test_real_m3_time_series_resolves_to_a_line_chart():
    """Against the real M3 engine output: houston/miami/st_louis total snowfall by year, 2021-2025."""
    from app import engine
    from app.contracts import GroupBy, MetricRequest, PeriodSpec, RelativePeriod, WeatherVariable
    from app.hubs import load_registry
    from tests.openmeteo_fixture import weather

    registry = load_registry()
    hubs = ["houston", "miami", "st_louis"]
    data = {}
    for h in hubs:
        early, late = (
            weather(h, date(2021, 1, 1), date(2024, 12, 31)),
            weather(h, date(2025, 1, 1), date(2025, 12, 31)),
        )
        data[h] = early.model_copy(
            update={
                "dates": early.dates + late.dates,
                "values": {v: early.values[v] + late.values[v] for v in WeatherVariable},
            }
        )
    request = MetricRequest(
        metric_id="total_snowfall", period=PeriodSpec(relative=RelativePeriod.LAST_N_YEARS, n=5)
    )
    m = engine.build_time_series(
        requests=[request],
        period=PeriodRange(start=date(2021, 1, 1), end=date(2025, 12, 31)),
        group_by=GroupBy.YEAR,
        hubs=[registry.snapshot(h) for h in hubs],
        weather=data,
        generated_at=GENERATED,
        sources=[],
    ).model_copy(update={"evidence_id": "E2"})
    assert presentation.component_problem(m, comp("line_chart", "E2")) is None
    chart = presentation.resolve_component(m, comp("line_chart", "E2"), "c1")
    assert [s.hub_id for s in chart.series] == hubs
    assert [p.label for p in chart.series[0].points] == ["2021", "2022", "2023", "2024", "2025"]
    key = m.columns[0].key
    assert [p.cell for p in chart.series[2].points] == [
        r.cells[key] for r in m.rows if r.hub_id == "st_louis"
    ]
    assert chart.subtitle and "2021-01-01 to 2025-12-31" in chart.subtitle and "by year" in chart.subtitle
    rows = _csv_rows(presentation.matrix_csv(m, comp("line_chart", "E2")))
    assert len(rows) == 15 and rows[0]["period"] == "2021"


# --------------------------------------------------------------------------- M12 (D73): charts and labels


def _two_metric_ranking() -> Matrix:
    """The UI review M3 case: a ranking by the index with the freezing-days filter column."""
    index = _col("aggregate_building_loss_rate", "Building-loss index")
    freezing = _col(
        "freezing_days:2025",
        "Freezing days — 2025",
        unit="days",
        decimals=0,
        dimension=Dimension.DISRUPTION_EXPOSURE,
        source="Open-Meteo ERA5",
        dataset_version="ERA5",
    )
    rows = [
        Row(hub_id=h, hub_name=n, rank=i + 1, cells={index.key: _v(v), freezing.key: _v(f)})
        for i, (h, n, v, f) in enumerate(
            [("st_louis", "St. Louis, MO", 0.1419, 82.0), ("denver", "Denver, CO", 0.1355, 131.0)]
        )
    ]
    return Matrix(
        evidence_id="E5",
        kind=MatrixKind.RANKING,
        columns=[index, freezing],
        rows=rows,
        context=RankingContext(sort_column=index.key),
        generated_at=GENERATED,
    )


def test_m12_chart_title_names_only_the_plotted_columns():
    """UI review M3: the bar chart was titled "Building-loss index, Freezing days, 2025" but plotted only the
    index; the breakdown chart named "Building expected annual loss", which it does not plot."""
    m = _two_metric_ranking()
    chart = presentation.resolve_component(m, comp("bar_chart", "E5"))
    assert chart.title == "Building-loss index"
    assert [s.column_key for s in chart.series] == ["aggregate_building_loss_rate"]
    named = presentation.resolve_component(
        m, comp("bar_chart", "E5", title="Hubs above 30 freezing days, by building-loss index")
    )
    assert named.title == "Building-loss index"  # the model's title named the unplotted column
    kept = presentation.resolve_component(m, comp("bar_chart", "E5", title="Top hubs by building-loss index"))
    assert kept.title == "Top hubs by building-loss index"
    table = presentation.resolve_component(m, comp("table", "E5"))
    assert table.title == "Building-loss index, Freezing days — 2025"  # a table shows both columns
    breakdown_eal = breakdown().model_copy(
        update={
            "columns": [
                *breakdown().columns,
                _col(
                    "building_expected_annual_loss",
                    "Building expected annual loss",
                    unit="USD/yr",
                    decimals=0,
                ),
            ]
        }
    )
    assert (
        presentation.resolve_component(breakdown_eal, comp("breakdown", "E4")).title
        == "Building loss per $1M"
    )


def test_m12_notes_point_to_the_table_when_one_is_shown_otherwise_to_the_csv():
    m = _two_metric_ranking()
    alone = presentation.resolve_component(m, comp("bar_chart", "E5"))
    assert alone.notes == [
        "Freezing days — 2025 isn't on this chart (different measure); see the CSV export."
    ]
    beside = presentation.resolve_component(
        m, comp("bar_chart", "E5"), in_table=frozenset({"aggregate_building_loss_rate", "freezing_days:2025"})
    )
    assert beside.notes == ["Freezing days — 2025 isn't on this chart (different measure); see the table."]
    assert not any("CSV" in n for n in beside.notes)


class _OneRun:
    """A RunReader holding one finished run and its evidence (no database)."""

    def __init__(self, answer: AgentAnswer, matrices: list[Matrix]) -> None:
        self.run = {
            "id": "r1",
            "conversation_id": "c1",
            "seq": 1,
            "user_text": "q",
            "status": "complete",
            "answer_json": answer.model_dump_json(),
            "usage_json": None,
            "error_json": None,
            "started_at": "2026-12-02T00:00:00+00:00",
            "finished_at": "2026-12-02T00:00:01+00:00",
        }
        self.evidence = {m.evidence_id: m.model_dump_json() for m in matrices}

    def get_run(self, db_path, run_id):
        return self.run

    def get_evidence(self, db_path, conversation_id, evidence_ids):
        return {i: self.evidence[i] for i in evidence_ids if i in self.evidence}

    def run_evidence_ids(self, db_path, run_id):
        return list(self.evidence)

    def list_events(self, db_path, run_id):
        return []


def test_m12_run_view_knows_which_columns_a_table_of_the_answer_shows():
    m = _two_metric_ranking()
    beside = AgentAnswer(
        answer="x",
        evidence_ids=["E5"],
        components=[comp("bar_chart", "E5"), comp("table", "E5", columns=["freezing_days:2025"])],
    )
    view = presentation.build_run_view(Path("unused.db"), "r1", reader=_OneRun(beside, [m]))
    assert view.components[0].notes[0].endswith("; see the table.")
    alone = AgentAnswer(answer="x", evidence_ids=["E5"], components=[comp("bar_chart", "E5")])
    view = presentation.build_run_view(Path("unused.db"), "r1", reader=_OneRun(alone, [m]))
    assert view.components[0].notes[0].endswith("; see the CSV export.")


def test_m12_chart_axes_never_mix_scales_or_hazard_frequencies():
    """One value axis: a column whose values are far smaller (or larger) than the first column's would be
    flattened, and FEMA frequencies of different hazards are never compared on one axis (FREQUENCY_BASIS)."""
    agg = _col("aggregate_building_loss_rate", "Building-loss index")
    heat = _col("building_loss_rate:HWAV", "Building loss per $1M - Heat Wave", hazard="HWAV")
    flood = _col("building_loss_rate:IFLD", "Building loss per $1M - Inland Flooding", hazard="IFLD")
    cells = {agg.key: _v(1200.0), heat.key: _v(0.004), flood.key: _v(700.0)}
    m = Matrix(
        evidence_id="E6",
        kind=MatrixKind.COMPARISON,
        columns=[agg, heat, flood],
        rows=[Row(hub_id="dallas", hub_name="Dallas, TX", cells=cells)],
        context=ComparisonContext(),
        generated_at=GENERATED,
    )
    chart = presentation.resolve_component(m, comp("bar_chart", "E6"))
    assert [s.column_key for s in chart.series] == [agg.key, flood.key]
    assert chart.notes == [
        "Heat Wave loss per $1M isn't on this chart (very different scale); see the CSV export."
    ]
    freq = [
        _col(f"hazard_frequency:{h}", f"FEMA annualized frequency - {h}", unit="events/yr", hazard=h)
        for h in ("TRND", "HAIL")
    ]
    fm = Matrix(
        evidence_id="E7",
        kind=MatrixKind.COMPARISON,
        columns=freq,
        rows=[Row(hub_id="dallas", hub_name="Dallas, TX", cells={c.key: _v(1.5) for c in freq})],
        context=ComparisonContext(),
        generated_at=GENERATED,
    )
    fchart = presentation.resolve_component(fm, comp("bar_chart", "E7"))
    assert [s.column_key for s in fchart.series] == ["hazard_frequency:TRND"]
    assert fchart.notes == [
        "Hail frequency isn't on this chart (frequencies compare within one hazard only); see the CSV export."
    ]
    assert fchart.title == "Tornado"  # [D79] the subtitle names the measure


def test_m12_subtitles_say_long_run_fema_estimate_or_era5_history_for_the_period():
    fema = presentation.resolve_component(ranking(), comp("table", "E1"))
    assert fema.subtitle == (
        "Building-loss index: expected annual building loss per $1M of building value, summed over hazards | "
        "FEMA NRI December 2025 (long-term estimate, not a specific year)"
    )
    freq = presentation.resolve_component(
        comparison(), comp("table", "E2", columns=["hazard_frequency:HRCN"])
    )
    assert "FEMA annualized frequency (long-run average)" in (freq.subtitle or "")
    weather = presentation.resolve_component(_two_metric_ranking(), comp("table", "E5"))
    assert "Open-Meteo ERA5 (modelled reanalysis history for this period)" in (weather.subtitle or "")


def test_m12_breakdown_csv_lists_the_category_totals_it_shows():
    m = breakdown()
    ctx = m.context.model_copy(update={"category_totals": {"Severe Storm": _v(493.0), "Winter": _v(0.004)}})
    m = m.model_copy(update={"context": ctx})
    resolved = presentation.resolve_component(m, comp("breakdown", "E4"))
    assert resolved.breakdown is not None
    assert resolved.breakdown.category_totals[Category.SEVERE_STORM].value == 493.0
    text = presentation.matrix_csv(m, comp("breakdown", "E4"))
    assert "# Severe Storm building-loss index (Tornado + Hail + Strong Wind): 493.0 $ per $1M/yr\n" in text
    # [D79] a value under the $0.01 display floor is written in full in the CSV
    assert (
        "# Winter building-loss index (Winter Weather + Cold Wave + Ice Storm): 0.004 $ per $1M/yr\n" in text
    )


def test_m12_p6_display_keys_are_dropped_from_columns_and_sort():
    c = comp(
        "table", "E1", columns=["hub_name", "rank", "aggregate_building_loss_rate"], sort={"column": "rank"}
    )
    clean = presentation.without_display_keys(c)
    assert clean.columns == ["aggregate_building_loss_rate"] and clean.sort is None
    only = presentation.without_display_keys(comp("table", "E1", columns=["hub_name", "period_label"]))
    assert only.columns is None  # every metric column
    unknown = comp("table", "E1", columns=["loss_index"], sort={"column": "aggregate_building_loss_rate"})
    assert presentation.without_display_keys(unknown) is unknown  # left for the validator to reject
    assert not presentation.DISPLAY_KEYS & set(metrics.REGISTRY)  # never a metric column key


# --------------------------------------------------------------------- D79: number display and plain labels


def _show(cell: Cell, unit: str, decimals: int) -> str:
    return presentation.display_text(cell.value, cell.status.value, unit, decimals)


@pytest.mark.parametrize(
    ("value", "unit", "decimals", "shown"),
    [
        (1894.784115786227, "$ per $1M/yr", 2, "1,895"),  # whole dollars from $100
        (245.4, "$ per $1M/yr", 2, "245"),
        (2.6912, "$ per $1M/yr", 2, "2.69"),
        (0.6302, "$ per $1M/yr", 2, "0.630"),
        (0.0123, "$ per $1M/yr", 2, "0.0123"),
        (0.004, "$ per $1M/yr", 2, "<0.01"),  # below the $0.01 floor
        (0.0, "$ per $1M/yr", 2, "0"),
        (14.59880820330166, "days/yr", 3, "14.6"),  # FEMA frequencies: 1 decimal
        (2.0, "events/yr", 3, "2.0"),
        (0.2689, "events/yr", 3, "0.27"),  # 2 significant digits below 1
        (0.0004, "modelled events/yr", 3, "0.00040"),
        (0.18947841, "%/yr", 4, "0.189"),  # old evidence keeps its old rule
        (9.3151, "%", 1, "9.3"),  # weather: registry decimals, unchanged
        (131.0, "days", 0, "131"),
    ],
)
def test_d79_display_rules(value, unit, decimals, shown):
    col = _col("x", "x", unit=unit, decimals=decimals)
    assert (
        _show(_v(value, CellStatus.ZERO if value == 0 else CellStatus.VALUE), col.unit, col.decimals) == shown
    )


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (CellStatus.NOT_APPLICABLE, "Not applicable"),
        (CellStatus.INSUFFICIENT_DATA, "Insufficient data"),
    ],
)
def test_d79_missing_values_keep_their_status_never_a_dollar_amount(status, text):
    """D10: Not applicable / Insufficient data are never shown as 0 or <0.01 after the unit change."""
    assert (
        _show(
            _v(None, status),
            _col("building_loss_rate:CFLD", "x").unit,
            _col("building_loss_rate:CFLD", "x").decimals,
        )
        == text
    )


def test_d79_headers_are_short_and_the_subtitle_names_the_measure():
    hazards = [
        _col(f"building_loss_rate:{h}", f"Building loss per $1M - {h}", hazard=h) for h in ("WNTW", "CWAV")
    ]
    total = _col("aggregate_building_loss_rate", "Building-loss index", category="Winter")
    m = Matrix(
        evidence_id="E8",
        kind=MatrixKind.COMPARISON,
        columns=[*hazards, total],
        rows=[
            Row(hub_id="detroit", hub_name="Detroit, MI", cells={c.key: _v(3.0) for c in [*hazards, total]})
        ],
        context=ComparisonContext(),
        generated_at=GENERATED,
    )
    table = presentation.resolve_component(m, comp("table", "E8"))
    assert [c.label for c in table.columns] == ["Winter Weather", "Cold Wave", "Winter"]
    assert table.title == "Winter Weather, Cold Wave, Winter building-loss index"
    assert (table.subtitle or "").startswith("Expected annual building loss per $1M of building value")
    assert all(c.help and "not the company's own loss" in c.help for c in table.columns)
    freq = _col("hazard_frequency:WNTW", "FEMA annualized frequency - WNTW", unit="days/yr", hazard="WNTW")
    mixed = m.model_copy(update={"columns": [hazards[0], freq]})
    labels = [c.label for c in presentation.resolve_component(mixed, comp("table", "E8")).columns]
    assert labels == ["Loss per $1M · Winter Weather", "Frequency · Winter Weather"]  # measures differ


def test_d79_old_percent_evidence_still_displays_as_stored():
    """Evidence stored before D79 keeps its %/yr unit, its own label and its 3-significant-digit display."""
    old = _col("aggregate_building_loss_rate", "Building-loss index", unit="%/yr", decimals=4)
    m = ranking().model_copy(update={"columns": [old]})
    view = presentation.resolve_component(m, comp("table", "E1"))
    assert view.columns[0].label == "Building-loss index" and view.columns[0].unit == "%/yr"
    assert _show(m.rows[0].cells[old.key], old.unit, old.decimals) == "1,895"  # %/yr rule, same digits
    assert _show(_v(0.18947841), old.unit, old.decimals) == "0.189"


def test_d79_tiny_values_show_the_floor_but_export_in_full():
    m = ranking()
    view = presentation.resolve_component(m, comp("table", "E1"))
    chicago = next(r for r in view.rows if r.hub_id == "chicago")
    assert (
        _show(chicago.cells["aggregate_building_loss_rate"], m.columns[0].unit, m.columns[0].decimals)
        == "<0.01"
    )
    row = next(
        r
        for r in _csv_rows(presentation.matrix_csv(m, comp("table", "E1")))
        if r["hub_name"] == "Chicago, IL"
    )
    assert row["value"] == "0.001"


def test_d79_a_breakdown_column_is_per_hazard_row_never_all_hazards():
    """A hub breakdown's rows are its hazards: its expected-annual-loss column is per hazard, so neither the
    header nor the chart note may call it an all-hazards total."""
    eal = _col("building_expected_annual_loss", "Building expected annual loss", unit="USD/yr", decimals=0)
    m = breakdown()
    m = m.model_copy(
        update={
            "columns": [*m.columns, eal],
            "rows": [r.model_copy(update={"cells": {**r.cells, eal.key: _v(1e6)}}) for r in m.rows],
        }
    )
    table = presentation.resolve_component(m, comp("table", "E4"))
    assert [c.label for c in table.columns] == ["Loss per $1M", "Expected annual loss"]
    chart = presentation.resolve_component(m, comp("breakdown", "E4"), in_table=frozenset({eal.key}))
    assert (
        "Building expected annual loss isn't on this chart (different measure); see the table." in chart.notes
    )
