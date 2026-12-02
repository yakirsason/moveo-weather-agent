"""Golden values for the product evaluation cases, recomputed from the Phase 1 research results.

Pure stdlib. Every number in `product_cases.json` must be reproducible from the read-only JSON files
in `research/data-feasibility/results/`; `backend/tests/test_eval_goldens.py` enforces that.

    python backend/evals/goldens.py            # check every golden value and ordering; exit 1 on mismatch
    python backend/evals/goldens.py --write    # rewrite the `value` fields from the research data

Conventions (also stated in product_cases.json):
- FEMA rates (`building_loss_rate`, `aggregate_building_loss_rate`) are fractions of county building
  value per year in the research files; the cases express them in `%/yr` (fraction x 100).
- Weather goldens exist only for calendar year 2025 (ERA5, hub timezone); other periods raise
  `GoldenUnavailable`, so a case that needs them must use structural checks instead.
"""

from __future__ import annotations

import json
import operator
import sys
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
RESULTS_DIR = BACKEND_DIR.parent / "research" / "data-feasibility" / "results"
CASES_PATH = Path(__file__).resolve().parent / "product_cases.json"

HUB_IDS = ("houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit")
TOOLS = ("get_hubs", "get_metrics", "rank_hubs", "compare_hubs", "analyze_hub")
HAZARDS = ("WNTW", "CWAV", "ISTM", "IFLD", "CFLD", "HRCN", "TRND", "HAIL", "SWND", "HWAV")
CATEGORIES = ("Winter", "Flood", "Hurricane", "Severe Storm", "Heat")
REGIONS = ("Midwest", "Northeast", "South", "West")
FEMA_METRICS = (
    "building_loss_rate",
    "aggregate_building_loss_rate",
    "building_expected_annual_loss",
    "hazard_frequency",
)
WEATHER_METRICS = (
    "snowfall_days",
    "snowfall_percentage",
    "total_snowfall",
    "freezing_days",
    "total_precipitation",
    "maximum_wind_gust",
)
METRIC_IDS = FEMA_METRICS + WEATHER_METRICS
# Unit each golden value is expressed in. `hazard_frequency` units vary by hazard (registry).
METRIC_UNITS = {
    "building_loss_rate": "%/yr",
    "aggregate_building_loss_rate": "%/yr",
    "building_expected_annual_loss": "USD/yr",
    "hazard_frequency": "per hazard (registry)",
    "snowfall_days": "days",
    "snowfall_percentage": "%",
    "total_snowfall": "cm",
    "freezing_days": "days",
    "total_precipitation": "mm",
    "maximum_wind_gust": "km/h",
}
YEAR_2025 = "2025-01-01..2025-12-31"
OPERATORS = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}
OP_SYMBOLS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class GoldenUnavailable(LookupError):
    """The research data does not contain this value; the case must use structural checks."""


@dataclass(frozen=True)
class Research:
    """The research result files, indexed by hub id where the file is per hub."""

    profiles: dict  # hub_id -> fema_hub_profiles.json entry
    weather_2025: dict  # hub_id -> hub_weather_2025_summary.json entry
    registry: dict  # hub_id -> hub_registry.json entry
    aggregate_rankings: dict
    midwest_winter: dict
    denver_snowfall_2025: dict
    dallas_breakdown: dict
    miami_vs_houston: dict


def _read(results_dir: Path, name: str) -> dict | list:
    return json.loads((results_dir / name).read_text(encoding="utf-8"))


def load_research(results_dir: Path = RESULTS_DIR) -> Research:
    return Research(
        profiles={p["hub_id"]: p for p in _read(results_dir, "fema_hub_profiles.json")},
        weather_2025={h["hub_id"]: h for h in _read(results_dir, "hub_weather_2025_summary.json")["hubs"]},
        registry={h["hub_id"]: h for h in _read(results_dir, "hub_registry.json")["hubs"]},
        aggregate_rankings=_read(results_dir, "aggregate_rankings.json"),
        midwest_winter=_read(results_dir, "midwest_winter_ranking.json"),
        denver_snowfall_2025=_read(results_dir, "denver_snowfall_2025.json"),
        dallas_breakdown=_read(results_dir, "dallas_breakdown.json"),
        miami_vs_houston=_read(results_dir, "miami_vs_houston.json"),
    )


def load_cases(path: Path = CASES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _hazard(research: Research, hub_id: str, hazard: str | None) -> dict:
    if hazard not in HAZARDS:
        raise ValueError(f"metric needs a valid hazard code, got {hazard!r}")
    return research.profiles[hub_id]["hazards"][hazard]


def _weather_2025(research: Research, hub_id: str, period: str | None) -> dict:
    if period != YEAR_2025:
        raise GoldenUnavailable(f"research weather covers {YEAR_2025} only, not {period!r}")
    row = research.weather_2025[hub_id]
    if not (row["complete_year"] and row["all_7_variables_null_free"] and row["dates_returned"] == 365):
        raise GoldenUnavailable(f"{hub_id} 2025 weather is incomplete in the research data")
    return row


def snow_coverage_2025(research: Research, hub_id: str, period: str | None = YEAR_2025) -> tuple[int, int]:
    """(valid_days, expected_days) for 2025 snowfall; Denver uses the dedicated ERA5 snowfall study."""
    _weather_2025(research, hub_id, period)  # rejects any other period
    if hub_id == "denver":
        era5 = research.denver_snowfall_2025["by_model"]["era5"]
        return era5["valid_observations"], era5["expected_calendar_days"]
    row = _weather_2025(research, hub_id, YEAR_2025)
    return row["dates_returned"], 365


def _snow_days_2025(research: Research, hub_id: str, period: str | None) -> int:
    days = _weather_2025(research, hub_id, period)["snow_days_gt0"]
    if hub_id == "denver":  # two research files must agree before either becomes a golden
        study = research.denver_snowfall_2025["by_model"]["era5"]["days_snowfall_gt_0"]
        if study != days:
            raise AssertionError(f"Denver 2025 snow days disagree across research files: {days} vs {study}")
    return days


def metric_value(
    research: Research,
    *,
    hub_id: str,
    metric_id: str,
    hazard: str | None = None,
    category: str | None = None,
    period: str | None = None,
) -> float | None:
    """One metric for one hub, in the unit of METRIC_UNITS. None = FEMA 'not applicable'."""
    if hub_id not in research.profiles:
        raise GoldenUnavailable(f"hub {hub_id!r} is not in the research data")
    if metric_id in FEMA_METRICS and period is not None:
        raise ValueError(f"{metric_id} is release-based and takes no period")
    profile = research.profiles[hub_id]

    if metric_id == "aggregate_building_loss_rate":
        if hazard is not None:
            raise ValueError("aggregate_building_loss_rate takes a category, not a hazard")
        if category is None:
            return profile["aggregate_weather_ALRB_10"] * 100
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        return profile["category_aggregate_ALRB"][category] * 100
    if metric_id in ("building_loss_rate", "building_expected_annual_loss", "hazard_frequency"):
        record = _hazard(research, hub_id, hazard)
        field = {"building_loss_rate": "ALRB", "building_expected_annual_loss": "EALB"}.get(
            metric_id, "AFREQ"
        )
        if record["status"] == "not_applicable":
            return None
        if record["status"] not in ("valid_value", "valid_zero"):
            raise GoldenUnavailable(f"{hub_id} {hazard} status {record['status']!r}")
        raw = record[field]
        return raw * 100 if metric_id == "building_loss_rate" else raw

    if metric_id == "snowfall_days":
        return _snow_days_2025(research, hub_id, period)
    if metric_id == "snowfall_percentage":
        valid, _expected = snow_coverage_2025(research, hub_id, period)
        return _snow_days_2025(research, hub_id, period) / valid * 100
    weather_fields = {
        "total_snowfall": "total_snowfall_cm",
        "freezing_days": "freezing_days_tmin_lt_0C",
        "total_precipitation": "annual_precipitation_mm",
        "maximum_wind_gust": "max_daily_wind_gust_kmh",
    }
    if metric_id in weather_fields:
        return _weather_2025(research, hub_id, period)[weather_fields[metric_id]]
    raise ValueError(f"unknown metric {metric_id!r}")


def recompute_value(research: Research, spec: dict) -> float | None:
    """Recompute one `expect.values` entry of a case."""
    return metric_value(
        research,
        hub_id=spec["hub_id"],
        metric_id=spec["metric_id"],
        hazard=spec.get("hazard"),
        category=spec.get("category"),
        period=spec.get("period"),
    )


def _by_value(research: Research, by: dict, hub_id: str) -> float | None:
    return metric_value(
        research,
        hub_id=hub_id,
        metric_id=by["metric_id"],
        hazard=by.get("hazard"),
        category=by.get("category"),
        period=by.get("period"),
    )


def candidate_hubs(research: Research, by: dict) -> list[str]:
    """Hubs selected by `hub_ids` / `region` before any numeric filter."""
    hubs = list(by.get("hub_ids") or HUB_IDS)
    if by.get("region"):
        hubs = [h for h in hubs if research.registry[h]["census_region"] == by["region"]]
    return hubs


def apply_filters(research: Research, by: dict) -> tuple[list[str], list[dict]]:
    """Split the selected hubs into (included, excluded) by every filter in `by['filters']`.

    Exclusions carry the reason format used in the cases: '<value> <label>, not <op> <threshold>'.
    """
    included, excluded = [], []
    for hub_id in candidate_hubs(research, by):
        reason = None
        for flt in by.get("filters") or []:
            value = _by_value(research, flt, hub_id)
            if value is None or not OPERATORS[flt["op"]](value, flt["value"]):
                label = flt["metric_id"].replace("_", " ")
                shown = "unavailable" if value is None else _fmt(value)
                reason = f"{shown} {label}, not {OP_SYMBOLS[flt['op']]} {_fmt(flt['value'])}"
                break
        if reason is None:
            included.append(hub_id)
        else:
            excluded.append({"hub_id": hub_id, "reason": reason})
    return included, excluded


def _fmt(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else str(number)


def ranking(research: Research, by: dict) -> list[str]:
    """Hub ids ordered by `by` (desc by default, top `limit`); ties keep hub_id order; N/A sorts last."""
    included, _ = apply_filters(research, by)
    values = {h: _by_value(research, by, h) for h in included}
    reverse = by.get("order", "desc") == "desc"
    present = sorted((h for h in included if values[h] is not None), key=lambda h: h)
    present.sort(key=lambda h: values[h], reverse=reverse)
    ordered = present + sorted(h for h in included if values[h] is None)
    return ordered[: by["limit"]] if by.get("limit") else ordered


def competition_rank(research: Research, by: dict, hub_id: str) -> tuple[int, int]:
    """(rank, of) with equal values sharing a rank (1, 2, 2, 4), as in aggregate_rankings.json."""
    included, _ = apply_filters(research, by)
    values = {h: _by_value(research, by, h) or 0.0 for h in included}
    rank = 1 + sum(1 for h in included if values[h] > values[hub_id])
    return rank, len(included)


def within_tolerance(expected: float, actual: float, tolerance: float, kind: str) -> bool:
    if kind == "relative":
        return abs(expected - actual) <= tolerance * max(abs(expected), abs(actual))
    if kind == "absolute":
        return abs(expected - actual) <= tolerance
    raise ValueError(f"unknown tolerance kind {kind!r}")


def check_cases(research: Research, cases_doc: dict) -> list[str]:
    """Every mismatch between the cases file and the research data (empty list = all goldens hold)."""
    problems: list[str] = []
    for case in cases_doc["cases"]:
        expect, cid = case["expect"], case["id"]
        for spec in expect.get("values", []):
            actual = recompute_value(research, spec)
            if actual is None or not within_tolerance(
                spec["value"], actual, spec["tolerance"], spec["tolerance_kind"]
            ):
                problems.append(
                    f"{cid} value {spec['hub_id']}/{spec['metric_id']}: {spec['value']} != {actual}"
                )
        if expect.get("ordered_hubs") is not None:
            actual_order = ranking(research, expect["ordered_by"])
            if actual_order != expect["ordered_hubs"]:
                problems.append(f"{cid} ordered_hubs {expect['ordered_hubs']} != {actual_order}")
        for pair in expect.get("pairwise", []):
            greater = _by_value(research, pair, pair["greater"])
            lesser = _by_value(research, pair, pair["lesser"])
            if greater is None or lesser is None or not greater > lesser:
                problems.append(f"{cid} pairwise {pair['greater']} > {pair['lesser']} fails")
        for spec in expect.get("ranks", []):
            actual_rank = competition_rank(research, spec, spec["hub_id"])
            if actual_rank != (spec["rank"], spec["of"]):
                problems.append(f"{cid} rank {spec['hub_id']}: {(spec['rank'], spec['of'])} != {actual_rank}")
        for spec in expect.get("coverage", []):
            actual_cov = snow_coverage_2025(research, spec["hub_id"], spec["period"])
            if actual_cov != (spec["valid_days"], spec["expected_days"]):
                problems.append(f"{cid} coverage {spec['hub_id']}: {actual_cov}")
        if expect.get("excluded") is not None:
            _, actual_excluded = apply_filters(research, expect["ordered_by"])
            stated = [{"hub_id": e["hub_id"], "reason": e["reason"]} for e in expect["excluded"]]
            if sorted(stated, key=str) != sorted(actual_excluded, key=str):
                problems.append(f"{cid} excluded {stated} != {actual_excluded}")
    return problems


def write_values(research: Research, path: Path = CASES_PATH) -> None:
    """Fill every `expect.values[].value` from the research data (keeps everything else)."""
    doc = load_cases(path)
    for case in doc["cases"]:
        for spec in case["expect"].get("values", []):
            spec["value"] = recompute_value(research, spec)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    research = load_research()
    if "--write" in argv:
        write_values(research)
    problems = check_cases(research, load_cases())
    for problem in problems:
        print(f"MISMATCH  {problem}")
    print(f"{len(problems)} mismatch(es)" if problems else "All golden values match the research data")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
