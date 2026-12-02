"""Step 5 - render results/*.json into markdown tables (results/tables.md) used by findings.md.

Formatting rules (closeout): rates are shown as % per year with 3 significant figures, so small positive
values are never displayed as 0. A true FEMA zero ('No Expected Annual Losses') is shown as `0`;
FEMA 'Not Applicable' is shown as `N/A`; 'Insufficient Data' would be shown as `INSUFF`.
Usage:  python -I scripts/05_tables.py
"""
import json
from pathlib import Path

RES = Path(__file__).resolve().parents[1] / "results"
J = lambda n: json.loads((RES / n).read_text(encoding="utf-8"))  # noqa: E731
HZ = ["WNTW", "CWAV", "ISTM", "IFLD", "CFLD", "HRCN", "TRND", "HAIL", "SWND", "HWAV"]


def pct(x):
    """fraction -> '% per year' string, 3 significant figures; exact zero stays '0'."""
    if x is None:
        return "N/A"
    if x == 0:
        return "0"
    return f"{x * 100:.3g}"


def cell(h):
    return {"not_applicable": "N/A", "insufficient_data": "INSUFF"}.get(h["status"], pct(h["ALRB"]))


def p1(x):
    return "-" if x is None else f"{x:.1f}"


out = []
reg = J("hub_registry.json")["hubs"]
out += ["## Verified hub registry", "",
        "| Hub | County (Census) | FIPS | State | Census region / division | IANA timezone | FEMA county type | Proposed FIPS match |",
        "|---|---|---|---|---|---|---|---|"]
for r in reg:
    out.append(f"| {r['name']} | {r['county_name']} (LSAD {r['county_lsad_code']}) | `{r['county_fips']}` | {r['state_abbr']} | "
               f"{r['census_region']} / {r['census_division']} | {r['iana_timezone']} | {r['fema_county_type']} | {'yes' if r['proposed_fips_matches'] else 'NO'} |")

prof = J("fema_hub_profiles.json")
out += ["", "## A. Hub profiles: building ALRB, % of county building value per year (NRI v1.20.0, December 2025)", "",
        "This is a building-loss prioritization index, not a probability of logistics disruption or a forecast of company loss. "
        "Values use 3 significant figures. `0` = FEMA 'No Expected Annual Losses' (a real zero). "
        "`N/A` = FEMA 'Not Applicable' (null in the API), which contributes 0 to the aggregate only and stays flagged.", "",
        "| Hub | " + " | ".join(HZ) + " | Aggregate (10) | Dominant | Completeness |", "|---|" + "---:|" * 11 + "---|---|"]
for p in prof:
    cells = [cell(p["hazards"][z]) for z in HZ]
    out.append(f"| {p['name']} | " + " | ".join(cells) + f" | **{pct(p['aggregate_weather_ALRB_10'])}** | {p['dominant_hazard']} "
               f"({p['dominant_hazard_share_of_aggregate'] * 100:.0f}%) | {p['data_completeness']} |")
CATS = {"Winter": ["WNTW", "CWAV", "ISTM"], "Flood": ["IFLD", "CFLD"], "Hurricane": ["HRCN"],
        "Severe Storm": ["TRND", "HAIL", "SWND"], "Heat": ["HWAV"]}
out += ["", "### Category aggregates (% per year, 3 s.f.)", "",
        "`N/A` = every hazard in the category is FEMA 'Not Applicable' for that county. Partly N/A categories sum only the applicable hazards.", "",
        "| Hub | Winter | Flood | Hurricane | Severe Storm | Heat |", "|---|---:|---:|---:|---:|---:|"]
for p in prof:
    c = p["category_aggregate_ALRB"]
    vals = ["N/A" if all(p["hazards"][z]["status"] == "not_applicable" for z in CATS[k]) else pct(c[k]) for k in CATS]
    out.append(f"| {p['name']} | " + " | ".join(vals) + " |")

agg = J("aggregate_rankings.json")
basis = J("national_building_percentile_basis.json")
pmap = {p["hub_id"]: p for p in prof}
out += ["", "### Overall ranking (10-hazard building-loss index)", "",
        f"Tie policy: {agg['tie_policy']}.",
        f"'Building-only national percentile' = % of {basis['aggregate_n_comparable']:,} comparable US counties with a lower 10-hazard index. "
        "This is our computation from FEMA's published ALRB fields, not a FEMA percentile.", "",
        "| Rank | Hub | Index %/yr | Building-only national percentile | Dominant hazard | Inland Flooding share | Rank if IFLD excluded (diagnostic) |",
        "|---:|---|---:|---:|---|---:|---:|"]
exr = {r["hub_id"]: r["rank"] for r in agg["diagnostic_overall_excluding_inland_flooding"]}
for r in agg["overall_10_hazards"]:
    out.append(f"| {r['rank']} | {r['hub_id']} | {pct(r['aggregate_ALRB'])} | {p1(pmap[r['hub_id']]['aggregate_building_national_pct_below'])} | "
               f"{r['dominant_hazard']} | {r['IFLD_share'] * 100:.0f}% | {exr[r['hub_id']]} |")

mw = J("midwest_winter_ranking.json")
out += ["", "## B. Midwest winter ranking (WNTW + CWAV + ISTM)", "",
        "Frequencies use FEMA v1.20 units: all three winter hazards are counted in **event-days per year**, over different record periods "
        "(WNTW and CWAV 2005–2024; ISTM 1946–2014). They are shown for context only and never summed.", "",
        "| Rank | Hub | Winter ALRB %/yr | Winter building EAL (USD/yr) | WNTW ALRB % (share) | CWAV ALRB % (share) | ISTM ALRB % (share) | WNTW event-days/yr | CWAV event-days/yr | ISTM event-days/yr |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
for r in mw["ranking"]:
    c = r["contributions"]
    out.append(f"| {r['rank']} | {r['hub_id']} | {pct(r['winter_ALRB'])} | {r['winter_EALB_usd']:,.0f} | "
               + " | ".join(f"{pct(c[z]['ALRB'])} ({c[z]['share'] * 100:.1f}%)" for z in ("WNTW", "CWAV", "ISTM"))
               + " | " + " | ".join(f"{c[z]['AFREQ']:.2f}" for z in ("WNTW", "CWAV", "ISTM")) + " |")
out += ["", "Alternative orderings (context only): " + "; ".join(f"{k}: {' > '.join(v)}" for k, v in mw["alternative_orderings_for_context"].items())]

mh = J("miami_vs_houston.json")
out += ["", "## C. Miami-Dade vs Harris (Houston)", "",
        "| Hazard | Metric | Miami-Dade | Harris |", "|---|---|---:|---:|"]
for z, nm in (("HRCN", "Hurricane"), ("IFLD", "Inland Flooding"), ("CFLD", "Coastal Flooding")):
    m, h = mh["miami"][z], mh["houston"][z]
    out += [f"| {nm} | ALRB %/yr | {pct(m['ALRB'])} | {pct(h['ALRB'])} |",
            f"| | Building EAL (USD/yr) | {m['EALB']:,.0f} | {h['EALB']:,.0f} |",
            f"| | Exposure EXPB (USD) / share of county building value | {m['EXPB']:,.0f} / {m['EXPB_share_of_BUILDVALUE'] * 100:.1f}% | {h['EXPB']:,.0f} / {h['EXPB_share_of_BUILDVALUE'] * 100:.1f}% |",
            f"| | Annualized frequency, {m['AFREQ_unit_v1_20']} | {m['AFREQ']:.4g} | {h['AFREQ']:.4g} |",
            f"| | Historic loss ratio HLRB | {m['HLRB']:.4g} | {h['HLRB']:.4g} |",
            f"| | Building-only national percentile (ours) | {p1(m['building_ALRB_national_pct_below'])} | {p1(h['building_ALRB_national_pct_below'])} |",
            f"| | FEMA `_ALR_NPCTL` (building+population+agriculture blend) | {p1(m['FEMA_ALR_NPCTL_all_consequence'])} | {p1(h['FEMA_ALR_NPCTL_all_consequence'])} |"]

d = J("dallas_breakdown.json")
out += ["", "## D. Dallas County breakdown", "",
        f"Overall rank among the 8 hubs: **{d['rank_among_8_overall']} of 8**. "
        f"Building-only national percentile of the 10-hazard index (ours): {p1(d['aggregate_building_national_pct_below'])}. "
        f"For reference only, FEMA composite `ALR_NPCTL` (all 18 hazards, building+population+agriculture blend): "
        f"{p1(d['FEMA_composite_ALR_NPCTL_all_hazard_all_consequence'])}. This is not comparable to our index.", "",
        "| Hazard | ALRB %/yr | Share of Dallas index | Rank among 8 hubs | Building-only national percentile (ours) | FEMA `_ALR_NPCTL` (blend) | FEMA EAL rating |",
        "|---|---:|---:|---:|---:|---:|---|"]
for x in d["hazards_sorted_by_ALRB"]:
    share = "" if x["share"] is None else f"{x['share'] * 100:.2f}%"
    rk = x["rank_among_8_for_this_hazard"] if x["ALRB"] is not None else "-"
    out.append(f"| {x['hazard']} | {pct(x['ALRB'])} | {share} | {rk} | {p1(x['building_ALRB_national_pct_below'])} | "
               f"{p1(x['FEMA_ALR_NPCTL_all_consequence'])} | {x['EALR']} |")
out.append("")
out.append("Dallas category ranks among 8: " + ", ".join(f"{k} {v}" for k, v in d["category_ranks"].items()))

wx = J("hub_weather_2025_summary.json")["hubs"]
out += ["", "## Historical weather 2025 (ERA5 via Open-Meteo, modelled grid cell)", "",
        "| Hub | Grid cell (lat, lon, elev m) | Days | Nulls | Snow days >0 | Total snow cm | Days Tmin<0 °C | Precip mm | Max daily gust km/h (date) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|"]
for r in wx:
    out.append(f"| {r['hub_id']} | {r['grid_lat']}, {r['grid_lon']}, {r['grid_elevation_m']:.0f} | {r['dates_returned']} | {0 if r['all_7_variables_null_free'] else 'some'} | "
               f"{r['snow_days_gt0']} | {r['total_snowfall_cm']} | {r['freezing_days_tmin_lt_0C']} | {r['annual_precipitation_mm']} | {r['max_daily_wind_gust_kmh']} ({r['date_of_max_gust']}) |")
(RES / "tables.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))
