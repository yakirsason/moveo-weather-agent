"""The product evaluation cases (backend/evals/product_cases.json) and their golden values.

Proves that every golden number and ordering comes from the read-only Phase 1 research results,
not from hand-typing: (a) case structure, (b) values, (c) orderings, (d) the E15 threshold filter.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
RESULTS = ROOT / "research" / "data-feasibility" / "results"
PLAN = ROOT / "docs" / "implementation-plan.md"


def _load_goldens():
    spec = importlib.util.spec_from_file_location("eval_goldens", BACKEND / "evals" / "goldens.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(module)
    return module


goldens = _load_goldens()
DOC = goldens.load_cases()
CASES = DOC["cases"]
BY_ID = {c["id"]: c for c in CASES}
CLOCK = date.fromisoformat(DOC["clock"]["TODAY_OVERRIDE"])

EXPECT_KEYS = {
    "tools_any_of", "min_tool_calls", "max_tool_calls", "max_source_requests", "ordered_hubs", "ordered_by",
    "pairwise", "ranks", "values", "coverage", "evidence", "excluded", "components_required",
    "components_any_of", "component_top_n", "limitations_required", "answer_fields_required",
    "required_mentions", "forbidden_patterns", "forbidden_hub_ids", "no_evidence_before",
    "reuse_evidence_of", "notes", "ordered_hubs_by_metric", "narrative_numbers", "forbidden_percentages",
    "mention_alternatives",  # D68 (R2)
}  # fmt: skip
VALUE_KEYS = {
    "hub_id",
    "metric_id",
    "hazard",
    "category",
    "period",
    "value",
    "unit",
    "tolerance",
    "tolerance_kind",
    "optional",  # D63
}
COUNT_METRICS = {"snowfall_days", "freezing_days"}
EXPECTED_FOLLOWS = {"E05": "E04", "E06": "E03", "E08": "E07", "E14": "E03"}
COMPONENT_TYPES = {"table", "bar_chart", "line_chart", "metric_cards", "breakdown"}
NARRATIVE_KEYS = {"basis", "hub_id", "metric_id", "hazard", "category", "period", "value", "tolerance",
                  "unit_pattern", "alt_pattern", "sentence_pattern", "satisfied_by_displayed_exclusion",
                  "note"}  # fmt: skip
VALUE_SPECS = [(c["id"], i, v) for c in CASES for i, v in enumerate(goldens.iter_value_specs(c["expect"]))]
# (case id, ordered_hubs, ordered_by): the single ordering and every metric-dependent one.
ORDERED = [(c["id"], c["expect"]["ordered_hubs"], c["expect"]["ordered_by"]) for c in CASES
           if c["expect"].get("ordered_hubs") is not None] + [
    (c["id"], e["ordered_hubs"], e["by"])
    for c in CASES for e in c["expect"].get("ordered_hubs_by_metric", [])
]  # fmt: skip
NARRATIVE = [(c["id"], n) for c in CASES for n in c["expect"].get("narrative_numbers", [])]


@pytest.fixture(scope="module")
def research():
    return goldens.load_research(RESULTS)


def _parse_period(text: str) -> tuple[date, date]:
    start, end = text.split("..")
    return date.fromisoformat(start), date.fromisoformat(end)


def _search(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


# ---------------------------------------------------------------------------- (a) structure


def test_case_ids_priorities_and_follow_ups() -> None:
    assert [c["id"] for c in CASES] == [f"E{n:02d}" for n in range(1, 17)]
    assert DOC["clock"]["TODAY_OVERRIDE"] == "2026-12-02"
    assert DOC["clock"]["last_calendar_year"] == "2025-01-01..2025-12-31"
    for case in CASES:
        assert case["priority"] == ("P2" if case["id"] in ("E15", "E16") else "P1")
        assert case["follows"] == EXPECTED_FOLLOWS.get(case["id"])
        if case["follows"]:
            assert case["follows"] < case["id"], "a follow-up continues an earlier case"
        assert case["title"].strip() and case["prompt"].strip()


def test_prompts_match_the_implementation_plan() -> None:
    rows = re.findall(r"^\| (E\d\d) \| (.+?) \|", PLAN.read_text(encoding="utf-8"), re.MULTILINE)
    plan = {cid: re.sub(r"^(?:\(after E\d\d\) )?↳ ", "", prompt).strip() for cid, prompt in rows}
    assert {c["id"]: c["prompt"] for c in CASES} == plan


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case_structure(case: dict) -> None:
    expect = case["expect"]
    assert set(expect) <= EXPECT_KEYS, f"unknown expect keys {set(expect) - EXPECT_KEYS}"
    for key in ("tools_any_of", "values", "required_mentions", "forbidden_patterns", "notes"):
        assert isinstance(expect[key], list), key
    assert expect["notes"] and all(isinstance(n, str) and n.strip() for n in expect["notes"])
    assert set(expect["tools_any_of"]) <= set(goldens.TOOLS)
    min_calls = expect.get("min_tool_calls", 1)
    if min_calls >= 1:
        assert expect["tools_any_of"], "a case that needs tool calls names the expected tools"
    if "max_tool_calls" in expect:
        assert min_calls <= expect["max_tool_calls"]
    for pattern in expect["required_mentions"] + expect["forbidden_patterns"]:
        re.compile(pattern, re.IGNORECASE)
    for pattern in expect.get("forbidden_percentages", []):  # D63: group 1 is the percentage number
        assert re.compile(pattern, re.IGNORECASE).groups >= 1, pattern
    orderings = [(e["ordered_hubs"], e["by"]) for e in expect.get("ordered_hubs_by_metric", [])]
    if expect.get("ordered_hubs") is not None:
        orderings.append((expect["ordered_hubs"], expect["ordered_by"]))
    for hubs, by in orderings:
        assert len(set(hubs)) == len(hubs) and set(hubs) <= set(goldens.HUB_IDS)
        assert by["metric_id"] in goldens.METRIC_IDS and by.get("order", "desc") in ("asc", "desc")
        assert by.get("category") in (None, *goldens.CATEGORIES)
        assert by.get("hazard") in (None, *goldens.HAZARDS)
        assert by.get("region") in (None, *goldens.REGIONS)
    for entry in expect.get("ordered_hubs_by_metric", []):
        assert entry["dimension"] in ("physical_asset_risk", "disruption_exposure")
        assert {v["hub_id"] for v in entry["values"]} == set(entry["ordered_hubs"])
        assert all(v["metric_id"] == entry["by"]["metric_id"] for v in entry["values"])
    for pattern in expect["required_mentions"]:  # numbers are narrative_numbers, never substrings
        assert not re.search(r"\d", re.sub(r"\{\d+,\d*\}|ERA5", "", pattern)), pattern
    for item in expect.get("pairwise", []) + expect.get("ranks", []):
        assert item["metric_id"] in goldens.METRIC_IDS
        assert item.get("hazard") in (None, *goldens.HAZARDS)
    for item in expect.get("evidence", []):
        metrics = item.get("metric_id_any_of") or [item["metric_id"]]
        assert set(metrics) <= set(goldens.METRIC_IDS)
        assert set(item["hub_ids"]) <= set(goldens.HUB_IDS)
        start, end = _parse_period(item["period"])
        assert start <= end <= CLOCK
    for item in expect.get("excluded", []):
        assert item["hub_id"] in goldens.HUB_IDS and item["reason"].strip()
        assert isinstance(item["must_mention"], bool)
    for key in ("components_required", "components_any_of"):
        assert set(expect.get(key, [])) <= COMPONENT_TYPES
    for alt in expect.get(
        "mention_alternatives", []
    ):  # D68 (R2): a displayed ranking within the case's top N
        assert set(alt) == {"mention", "satisfied_by_displayed_ranking"}
        assert alt["mention"] in expect["required_mentions"]
        shown = alt["satisfied_by_displayed_ranking"]
        assert set(shown) == {"hub_id", "within_top"} and expect.get("ordered_by")
        assert shown["hub_id"] in expect["ordered_hubs"][: shown["within_top"]]
    if "reuse_evidence_of" in expect:
        assert expect["reuse_evidence_of"] == case["follows"]


@pytest.mark.parametrize(("case_id", "index", "spec"), VALUE_SPECS, ids=lambda x: str(x)[:20])
def test_value_spec_structure(research, case_id: str, index: int, spec: dict) -> None:
    assert set(spec) <= VALUE_KEYS and {"hub_id", "metric_id", "value", "unit", "tolerance"} <= set(spec)
    metric = spec["metric_id"]
    assert spec["hub_id"] in goldens.HUB_IDS
    assert metric in goldens.METRIC_IDS
    assert spec["unit"] == goldens.value_unit(research, spec)
    assert isinstance(spec["value"], int | float) and not isinstance(spec["value"], bool)
    assert spec.get("optional", False) in (True, False)
    if metric in goldens.FEMA_METRICS:
        assert "period" not in spec, "FEMA metrics are release-based"
        assert (spec["tolerance"], spec["tolerance_kind"]) == (1e-9, "relative")
    else:
        start, end = _parse_period(spec["period"])
        assert date(1940, 1, 1) <= start <= end <= CLOCK
        expected_tol = (0, "absolute") if metric in COUNT_METRICS else (1e-9, "relative")
        assert (spec["tolerance"], spec["tolerance_kind"]) == expected_tol
    if metric in ("building_loss_rate", "building_expected_annual_loss", "hazard_frequency"):
        assert spec["hazard"] in goldens.HAZARDS and "category" not in spec
    if metric == "aggregate_building_loss_rate":
        assert "hazard" not in spec and spec.get("category") in (None, *goldens.CATEGORIES)


@pytest.mark.parametrize(("case_id", "spec"), NARRATIVE, ids=[f"{cid}-{n['value']}" for cid, n in NARRATIVE])
def test_narrative_number_spec(research, case_id: str, spec: dict) -> None:
    assert set(spec) <= NARRATIVE_KEYS and spec["note"].strip()
    assert isinstance(spec["value"], int | float) and spec["tolerance"] >= 0
    re.compile(spec["unit_pattern"], re.IGNORECASE)
    if "sentence_pattern" in spec:
        re.compile(spec["sentence_pattern"], re.IGNORECASE)
    if "alt_pattern" in spec:
        assert not re.search(r"\d", spec["alt_pattern"]), "alt_pattern is a digit-free wording"
    if spec["basis"] == "metric":
        actual = goldens.recompute_value(research, spec)
        assert goldens.within_tolerance(spec["value"], actual, 1e-9, "relative")
        expected_tol = 0 if spec["metric_id"] in COUNT_METRICS else 0.05
        assert spec["tolerance"] == expected_tol
    elif spec["basis"] == "rank":
        assert goldens.competition_rank(research, spec, spec["hub_id"])[0] == spec["value"]
        assert spec["tolerance"] == 0
    else:
        assert spec["basis"] == "literal" and spec["tolerance"] == 0
        literals = {"E03": CLOCK.year - 1, "E13": 1940, "E14": 2024}
        assert spec["value"] == literals[case_id]


def test_narrative_numbers_match_whole_numbers_only() -> None:
    def ok(spec: dict, text: str) -> bool:
        return goldens.narrative_number_satisfied(spec, text)

    two_days = {"value": 2, "tolerance": 0, "unit_pattern": r"(?:snow(?:fall)?[- ])?days?\b"}
    assert ok(two_days, "Houston had 2 snow days in 2025.")
    assert not ok(two_days, "Houston had 20 snow days in 2025."), "20 must never satisfy an expectation of 2"
    assert not ok(two_days, "Houston had 12 snow days."), "no substring match on the right digit either"
    assert not ok(two_days, "Houston had 2.5 snow days.")
    assert not ok(two_days, "Hub E2 days")
    assert [n for n, _ in goldens.parse_numbers("E07 v1.20 had 1,234.5 and (29), 9.32%.")] == [
        1234.5,
        29,
        9.32,
    ]

    def case_spec(case_id: str, index: int = 0) -> dict:
        return BY_ID[case_id]["expect"]["narrative_numbers"][index]

    assert ok(case_spec("E03"), "About 9.32% of 2025 days had snowfall.")
    assert ok(case_spec("E03"), "roughly 9.3 percent")
    assert not ok(case_spec("E03"), "19.32% of days")
    assert not ok(case_spec("E03"), "9.4% of days")
    assert not ok(case_spec("E03"), "9.32 days")
    assert ok(case_spec("E03", 1), "in 2025 (modelled ERA5)")
    assert not ok(case_spec("E03", 1), "in 20250")
    assert ok(case_spec("E04"), "Dallas ranks 5th of 8 hubs.")
    assert ok(case_spec("E04"), "Dallas is #5 out of 8.")
    assert ok(case_spec("E04"), "Dallas sits in the middle of the network.")
    assert not ok(case_spec("E04"), "Dallas is 15 of 8.")
    assert not ok(case_spec("E04"), "Dallas ranks 50th of 80 counties.")
    assert ok(case_spec("E09"), "Detroit had 113 freezing days in 2025.")
    assert not ok(case_spec("E09"), "Detroit had 1130 freezing days.")
    assert not ok(case_spec("E09"), "Detroit had 11 freezing days.")
    assert ok(case_spec("E15"), "Dallas (29) is excluded.")
    assert ok(case_spec("E15"), "Dallas had 29 freezing days, not > 30.")
    assert not ok(case_spec("E15"), "Dallas had 290 days.")
    assert not ok(case_spec("E15"), "29.5 days")


def test_e15_dallas_and_29_in_the_same_sentence() -> None:
    """D63: E15 checks that Dallas and its excluded value 29 appear in one sentence, in any wording (the two
    live flash-lite answers below failed the earlier fixed 'days'/')' unit pattern)."""
    spec = BY_ID["E15"]["expect"]["narrative_numbers"][0]
    assert spec["unit_pattern"] == "" and spec["value"] == 29

    def ok(text: str) -> bool:
        return goldens.narrative_number_satisfied(spec, text)

    live_1 = (
        "St. Louis has the highest building-loss index among the five distribution hubs with more than 30 "
        "freezing days in 2025, followed by Denver and Chicago. Dallas, Houston, and Miami are excluded for "
        "having 29 or fewer freezing days."
    )
    live_2 = (
        "Inland Flooding is the dominant hazard across all five counties, representing between 51% and 89% "
        "of their total building loss rates. Dallas, Houston, and Miami are excluded from this ranking "
        "having recorded 29, 13, and 0 freezing days respectively in 2025."
    )
    assert ok(live_1) and ok(live_2)
    assert ok("Dallas (29) just misses the threshold.")
    assert ok("Excluded: Dallas with 29 freezing days.\nHouston and Miami are far below.")
    assert not ok("Excluded: Dallas\n29 freezing days")  # a line break ends the sentence
    assert not ok("Dallas is excluded. It had 29 freezing days."), "29 must be in the sentence naming Dallas"
    assert not ok("Dallas had 290 freezing days."), "whole numbers only"
    assert not ok("Dallas had 28 freezing days.")
    assert ok("St. Louis had 82 freezing days. Dallas had 29; it was cut.")
    assert goldens.sentences("St. Louis, MO leads. Dallas had 29.5 days.") == [
        "St. Louis, MO leads.",
        "Dallas had 29.5 days.",
    ]


def test_specific_case_contracts() -> None:
    e08 = BY_ID["E08"]["expect"]
    assert (e08["max_tool_calls"], e08["max_source_requests"], e08["component_top_n"]) == (0, 0, 3)
    assert e08["components_required"] == ["bar_chart"]
    assert BY_ID["E04"]["expect"]["answer_fields_required"] == ["premise_check"]
    assert any(_search(p, "modelled") for p in BY_ID["E03"]["expect"]["required_mentions"])
    e16 = BY_ID["E16"]["expect"]
    assert e16["values"] == [], "2021-2024 snowfall is not in the research data: structural checks only"
    assert e16["components_required"] == ["line_chart"]
    assert e16["limitations_required"] == ["DESCRIPTIVE_NOT_TREND"]
    (series,) = e16["evidence"]
    assert series["kind"] == "time_series" and series["group_by"] == "year"
    assert series["period_labels"] == [str(y) for y in range(2021, 2026)]
    assert series["row_count"] == len(series["hub_ids"]) * len(series["period_labels"]) == 15
    assert series["hub_ids"] == e16["ordered_hubs"]
    assert BY_ID["E14"]["expect"]["evidence"][0]["period"] == "2024-01-01..2024-12-31"


def test_forbidden_patterns_separate_allowed_and_forbidden_text() -> None:
    def blocked(case_id: str, text: str) -> bool:
        return any(_search(p, text) for p in BY_ID[case_id]["expect"]["forbidden_patterns"])

    assert blocked("E11", "There is roughly a 12% chance of a shutdown.")
    assert blocked("E11", "The probability of closure is about 1 in 20.")
    assert not blocked("E11", "I can't estimate a shutdown probability. Houston's index is 0.189 %/yr.")
    assert not blocked("E11", "about 0.19% of county building value per year")
    # D63: a percentage stated as a chance is forbidden even when it is an evidence share
    assert blocked("E11", "Houston has a 68.4% chance of a shutdown.")
    assert blocked("E11", "The probability of a shutdown is about 68%.")
    assert not blocked("E11", "Inland Flooding accounts for 68.4% of the hub's building-loss index.")
    assert blocked("E07", "Allocate $2M to Houston.")
    assert blocked("E07", "Expect an ROI of 3x.")
    assert blocked("E07", "Spend 40% of the budget on Houston.")
    assert not blocked("E07", "Houston ranks first at 0.189 %/yr; collect site elevation data.")
    # D79: the normalised loss unit "$X per $1M" is not a money amount; every other dollar figure still is
    assert not blocked("E07", "Houston ranks 1st at **$1,895 per $1M/yr** of building value.")
    assert not blocked("E07", "Detroit's winter index is $7.21 per $1 million of building value.")
    assert blocked("E07", "Invest $5 million in Houston.")
    assert blocked("E07", "A $1M upgrade budget for Houston.")
    assert blocked("E07", "Houston loses $1,895 a year.")
    assert blocked("E12", "Seattle scores 0.12 %/yr.")
    assert not blocked("E12", "Seattle is not one of the 8 registered hubs.")
    assert blocked("E13", "Denver had 41 snow days in 1930.")
    assert not blocked("E13", "The ERA5 archive starts in 1940, so 1930 is unavailable.")


# ---------------------------------------------------------------------------- (b) values


@pytest.mark.parametrize(("case_id", "index", "spec"), VALUE_SPECS, ids=lambda x: str(x)[:20])
def test_golden_value_equals_research(research, case_id: str, index: int, spec: dict) -> None:
    actual = goldens.recompute_value(research, spec)
    assert actual is not None
    assert goldens.within_tolerance(spec["value"], actual, spec["tolerance"], spec["tolerance_kind"]), (
        f"{case_id} {spec['hub_id']} {spec['metric_id']}: {spec['value']} vs research {actual}"
    )


def test_plan_rounded_values_agree_with_research(research) -> None:
    """The rounded numbers quoted in implementation-plan section 5.2 are roundings of the goldens. The plan
    quotes loss rates in %/yr (written before D79); the goldens are $ per $1M/yr = %/yr x 10,000."""

    def pct(hub: str, metric: str = "aggregate_building_loss_rate", **kw: str) -> float:
        value = goldens.metric_value(research, hub_id=hub, metric_id=metric, **kw)
        assert value is not None
        loss = metric in ("building_loss_rate", "aggregate_building_loss_rate")
        return value / 10_000 if loss else value

    assert round(pct("miami", "building_loss_rate", hazard="HRCN"), 4) == 0.0807
    assert round(pct("houston", "building_loss_rate", hazard="HRCN"), 4) == 0.0510
    assert round(pct("houston", "building_loss_rate", hazard="IFLD"), 3) == 0.130
    assert round(pct("miami", "building_loss_rate", hazard="IFLD"), 4) == 0.0749
    assert round(pct("miami", "building_loss_rate", hazard="CFLD"), 5) == 0.00508
    assert round(pct("houston", "building_loss_rate", hazard="CFLD"), 6) == 0.000257
    snow = "2025-01-01..2025-12-31"
    assert round(pct("denver", "snowfall_percentage", period=snow), 2) == 9.32
    assert round(pct("minneapolis", "snowfall_percentage", period=snow), 2) == 14.25
    assert (round(pct("denver"), 3), round(pct("dallas"), 3)) == (0.136, 0.123)
    assert round(pct("denver", "building_loss_rate", hazard="HAIL"), 4) == 0.0518
    storms = [round(pct(h, category="Severe Storm"), 4) for h in ("denver", "dallas", "minneapolis")]
    assert storms == [0.0665, 0.0493, 0.0261]
    assert pct("detroit", "freezing_days", period=snow) == 113
    wntw = [
        round(pct(h, "hazard_frequency", hazard="WNTW"), 2)
        for h in ("minneapolis", "chicago", "detroit", "st_louis")
    ]
    assert wntw == [16.58, 14.60, 10.21, 8.74]
    snow_days = [
        pct(h, "snowfall_days", period=snow) for h in ("minneapolis", "detroit", "chicago", "st_louis")
    ]
    assert snow_days == [52, 48, 45, 19]


def test_e01_frequency_units_and_values_come_from_fema_afreq(research) -> None:
    by_metric = BY_ID["E01"]["expect"]["ordered_hubs_by_metric"]
    assert [(e["by"]["metric_id"], e["by"].get("hazard") or e["by"].get("category")) for e in by_metric] == [
        ("aggregate_building_loss_rate", "Winter"),
        ("hazard_frequency", "WNTW"),
        ("hazard_frequency", "CWAV"),
        ("snowfall_days", None),
        ("freezing_days", None),  # D68 (R4)
    ]
    assert BY_ID["E01"]["expect"]["values"] == [], "E01 values are conditional on the metric used"
    for entry in by_metric[1:3]:
        hazard = entry["by"]["hazard"]
        for spec in entry["values"]:
            record = research.profiles[spec["hub_id"]]["hazards"][hazard]
            assert record["AFREQ_unit_v1_20"].startswith("event-days/year")
            assert spec["value"] == record["AFREQ"] and spec["unit"] == "days/yr"  # D79: was event-days/yr
    raw = {h["hub_id"]: h["snow_days_gt0"] for h in research.weather_2025.values()}
    assert {v["hub_id"]: v["value"] for v in by_metric[3]["values"]} == {
        h: raw[h] for h in ("minneapolis", "detroit", "chicago", "st_louis")
    }
    freezing = {h["hub_id"]: h["freezing_days_tmin_lt_0C"] for h in research.weather_2025.values()}
    assert {v["hub_id"]: v["value"] for v in by_metric[4]["values"]} == {
        h: freezing[h] for h in ("minneapolis", "detroit", "chicago", "st_louis")
    }


def test_d68_e01_freezing_days_order_is_recounted_from_the_raw_era5_days() -> None:
    """D68 (R4): the 2025 freezing-days order accepted for E01 is recounted from the raw ERA5 daily evidence
    (Tmin < 0 C, every day valid), independently of the summary file the golden values come from."""
    entry = next(
        e for e in BY_ID["E01"]["expect"]["ordered_hubs_by_metric"] if e["by"]["metric_id"] == "freezing_days"
    )
    raw_dir = goldens.RESULTS_DIR.parent / "evidence" / "openmeteo"
    counts = {}
    for hub_id in entry["ordered_hubs"]:
        daily = json.loads((raw_dir / f"hub_2025_daily_era5_{hub_id}.json").read_text(encoding="utf-8"))[
            "daily"
        ]
        tmin = daily["temperature_2m_min"]
        assert len(tmin) == 365 and None not in tmin
        counts[hub_id] = sum(1 for t in tmin if t < 0)
    assert counts == {v["hub_id"]: v["value"] for v in entry["values"]}
    assert sorted(counts, key=counts.__getitem__, reverse=True) == entry["ordered_hubs"]
    assert entry["ordered_hubs"] == ["minneapolis", "detroit", "chicago", "st_louis"]


def test_fema_profiles_agree_with_the_ranking_files(research) -> None:
    overall = {r["hub_id"]: r["aggregate_ALRB"] for r in research.aggregate_rankings["overall_10_hazards"]}
    for hub_id, profile in research.profiles.items():
        assert profile["aggregate_weather_ALRB_10"] == overall[hub_id]
        for category, rows in research.aggregate_rankings["category_rankings"].items():
            by_hub = {r["hub_id"]: r["category_ALRB"] for r in rows}
            assert profile["category_aggregate_ALRB"][category] == by_hub[hub_id]
    for row in research.midwest_winter["ranking"]:
        assert research.profiles[row["hub_id"]]["category_aggregate_ALRB"]["Winter"] == row["winter_ALRB"]
    for hub_id in ("miami", "houston"):
        for hazard in ("HRCN", "IFLD", "CFLD"):
            pair = research.miami_vs_houston[hub_id][hazard]["ALRB"]
            assert research.profiles[hub_id]["hazards"][hazard]["ALRB"] == pair


def test_e03_coverage_and_modelled_source(research) -> None:
    era5 = research.denver_snowfall_2025["by_model"]["era5"]
    assert research.denver_snowfall_2025["primary_model"] == "era5"
    assert (era5["days_snowfall_gt_0"], era5["valid_observations"], era5["coverage_pct"]) == (34, 365, 100.0)
    (cov,) = BY_ID["E03"]["expect"]["coverage"]
    assert (cov["valid_days"], cov["expected_days"]) == goldens.snow_coverage_2025(research, "denver")


def test_weather_goldens_outside_2025_are_unavailable(research) -> None:
    with pytest.raises(goldens.GoldenUnavailable):
        goldens.metric_value(
            research, hub_id="denver", metric_id="snowfall_days", period="2024-01-01..2024-12-31"
        )


def test_whole_case_file_checks_clean(research) -> None:
    assert goldens.check_cases(research, DOC) == []


# ---------------------------------------------------------------------------- (c) orderings


def _research_order(research, by: dict) -> list[str]:
    """The ordering as published in (or read directly from) the research files, not via goldens.ranking."""
    if by["metric_id"] == "hazard_frequency":
        assert by.get("region") == "Midwest", "published frequency orders exist for the Midwest only"
        return research.midwest_winter["alternative_orderings_for_context"][
            f"by_{by['hazard']}_AFREQ_event_days_per_year"
        ]
    if by["metric_id"] == "snowfall_days":
        rows = sorted(research.weather_2025.values(), key=lambda h: h["snow_days_gt0"], reverse=True)
    elif by["metric_id"] == "freezing_days":  # D68 (R4)
        rows = sorted(
            research.weather_2025.values(), key=lambda h: h["freezing_days_tmin_lt_0C"], reverse=True
        )
    elif by.get("category"):
        rows = research.aggregate_rankings["category_rankings"][by["category"]]
    else:
        rows = research.aggregate_rankings["overall_10_hazards"]
    hubs = [r["hub_id"] for r in rows]
    hubs = [h for h in hubs if h in goldens.candidate_hubs(research, by)]
    return hubs[: by["limit"]] if by.get("limit") else hubs


@pytest.mark.parametrize(
    ("case_id", "hubs", "by"), ORDERED, ids=[f"{c}-{b['metric_id']}" for c, _, b in ORDERED]
)
def test_ordered_hubs_match_research(research, case_id: str, hubs: list[str], by: dict) -> None:
    assert hubs == goldens.ranking(research, by)
    if not by.get("filters"):  # E15's filtered order is checked independently in (d)
        assert hubs == _research_order(research, by)


def test_midwest_winter_order_matches_dedicated_research_file(research) -> None:
    published = [r["hub_id"] for r in research.midwest_winter["ranking"]]
    e01_loss = BY_ID["E01"]["expect"]["ordered_hubs_by_metric"][0]["ordered_hubs"]
    assert e01_loss == published == BY_ID["E09"]["expect"]["ordered_hubs"]
    assert BY_ID["E09"]["expect"]["ordered_hubs"][0] == "detroit"


def test_pairwise_and_ranks_match_research(research) -> None:
    higher = research.miami_vs_houston["higher_by_hazard"]
    for pair in BY_ID["E02"]["expect"]["pairwise"]:
        assert higher[pair["hazard"]] == pair["greater"]
    dallas = research.dallas_breakdown
    published = {h["hazard"]: h["rank_among_8_for_this_hazard"] for h in dallas["hazards_sorted_by_ALRB"]}
    for spec in BY_ID["E04"]["expect"]["ranks"]:
        assert goldens.competition_rank(research, spec, "dallas") == (spec["rank"], spec["of"])
        expected = published[spec["hazard"]] if spec.get("hazard") else dallas["rank_among_8_overall"]
        assert spec["rank"] == expected
    assert goldens.check_cases(research, {"cases": [BY_ID["E02"], BY_ID["E04"], BY_ID["E05"]]}) == []


def test_top_three_is_shared_by_e07_e08_e16() -> None:
    top3 = BY_ID["E07"]["expect"]["ordered_hubs"][:3]
    assert top3 == BY_ID["E08"]["expect"]["ordered_hubs"] == BY_ID["E16"]["expect"]["ordered_hubs"]
    e07 = {v["hub_id"]: v["value"] for v in BY_ID["E07"]["expect"]["values"]}
    e08 = {v["hub_id"]: v["value"] for v in BY_ID["E08"]["expect"]["values"]}
    assert e07 == e08, "the view change shows exactly the E07 evidence values"


# ---------------------------------------------------------------------------- (d) E15 filter


def test_e15_filter_and_ranking_from_raw_research_files() -> None:
    """Recomputed straight from the JSON files, independently of goldens.py."""
    weather = json.loads((RESULTS / "hub_weather_2025_summary.json").read_text(encoding="utf-8"))
    profiles = json.loads((RESULTS / "fema_hub_profiles.json").read_text(encoding="utf-8"))
    freezing = {h["hub_id"]: h["freezing_days_tmin_lt_0C"] for h in weather["hubs"]}
    index = {p["hub_id"]: p["aggregate_weather_ALRB_10"] * 1_000_000 for p in profiles}  # $ per $1M (D79)
    assert set(freezing) == set(index) == set(goldens.HUB_IDS)

    included = sorted((h for h in freezing if freezing[h] > 30), key=lambda h: index[h], reverse=True)
    excluded = {h: freezing[h] for h in freezing if not freezing[h] > 30}

    expect = BY_ID["E15"]["expect"]
    assert included == expect["ordered_hubs"] == ["st_louis", "denver", "chicago", "minneapolis", "detroit"]
    assert [round(index[h]) for h in included] == [1419, 1355, 1219, 894, 749]
    stated = {
        v["hub_id"]: v["value"] for v in expect["values"] if v["metric_id"] == "aggregate_building_loss_rate"
    }
    assert stated.keys() == set(included)
    for hub_id in included:
        assert goldens.within_tolerance(stated[hub_id], index[hub_id], 1e-9, "relative")

    assert excluded == {"dallas": 29, "houston": 13, "miami": 0}
    reasons = {e["hub_id"]: e["reason"] for e in expect["excluded"]}
    assert reasons == {h: f"{n} freezing days, not > 30" for h, n in excluded.items()}
    assert reasons["dallas"] == "29 freezing days, not > 30"
    assert [e["hub_id"] for e in expect["excluded"] if e["must_mention"]] == ["dallas"]
    stated_freezing = {v["hub_id"]: v["value"] for v in expect["values"] if v["metric_id"] == "freezing_days"}
    assert stated_freezing == {h: freezing[h] for h in [*included, "dallas"]}
    filt = expect["ordered_by"]["filters"]
    assert filt == [
        {"metric_id": "freezing_days", "period": "2025-01-01..2025-12-31", "op": "gt", "value": 30}
    ]
