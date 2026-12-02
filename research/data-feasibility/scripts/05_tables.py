"""Step 5 - render results/*.json into markdown tables (results/tables.md) used by findings.md.
Usage:  python -I scripts/05_tables.py
"""
import json
from pathlib import Path

RES = Path(__file__).resolve().parents[1] / "results"
J = lambda n: json.loads((RES / n).read_text(encoding="utf-8"))  # noqa: E731
HZ = ["WNTW", "CWAV", "ISTM", "IFLD", "CFLD", "HRCN", "TRND", "HAIL", "SWND", "HWAV"]


def pct(x, d=5):
    return "N/A" if x is None else f"{x * 100:.{d}f}"


out = []
reg = J("hub_registry.json")["hubs"]
out += ["## Verified hub registry", "",
        "| Hub | County (Census) | FIPS | State | Census region / division | IANA timezone | FEMA county type | Proposed FIPS match |",
        "|---|---|---|---|---|---|---|---|"]
for r in reg:
    out.append(f"| {r['name']} | {r['county_name']} (LSAD {r['county_lsad_code']}) | `{r['county_fips']}` | {r['state_abbr']} | "
               f"{r['census_region']} / {r['census_division']} | {r['iana_timezone']} | {r['fema_county_type']} | {'yes' if r['proposed_fips_matches'] else 'NO'} |")

prof = J("fema_hub_profiles.json")
out += ["", "## A. Full hub profiles: building ALRB in % of county building value per year (NRI v1.20.0, December 2025)", "",
        "`N/A` = FEMA 'Not Applicable' (null in API), counted as 0 in the aggregates. `0` = FEMA 'No Expected Annual Losses' (a real zero).", "",
        "| Hub | " + " | ".join(HZ) + " | Aggregate (10) | Dominant | Completeness |", "|---|" + "---:|" * 11 + "---|---|"]
for p in prof:
    cells = [("N/A" if p["hazards"][z]["status"] == "not_applicable" else pct(p["hazards"][z]["ALRB"])) for z in HZ]
    out.append(f"| {p['name']} | " + " | ".join(cells) + f" | **{pct(p['aggregate_weather_ALRB_10'], 4)}** | {p['dominant_hazard']} "
               f"({p['dominant_hazard_share_of_aggregate'] * 100:.0f}%) | {p['data_completeness']} |")
out += ["", "### Category aggregates (% per year)", "", "| Hub | Winter | Flood | Hurricane | Severe Storm | Heat |", "|---|---:|---:|---:|---:|---:|"]
for p in prof:
    c = p["category_aggregate_ALRB"]
    out.append(f"| {p['name']} | {pct(c['Winter'], 6)} | {pct(c['Flood'], 5)} | {pct(c['Hurricane'], 5)} | {pct(c['Severe Storm'], 5)} | {pct(c['Heat'], 8)} |")

agg = J("aggregate_rankings.json")
out += ["", "### Overall ranking (10-hazard aggregate ALRB)", "", "| Rank | Hub | Aggregate %/yr | Dominant hazard | Inland Flooding share | Rank if IFLD excluded (diagnostic) |", "|---:|---|---:|---|---:|---:|"]
exr = {r["hub_id"]: r["rank"] for r in agg["diagnostic_overall_excluding_inland_flooding"]}
for r in agg["overall_10_hazards"]:
    out.append(f"| {r['rank']} | {r['hub_id']} | {pct(r['aggregate_ALRB'], 4)} | {r['dominant_hazard']} | {r['IFLD_share'] * 100:.0f}% | {exr[r['hub_id']]} |")

mw = J("midwest_winter_ranking.json")
out += ["", "## B. Midwest winter ranking (WNTW + CWAV + ISTM)", "",
        "| Rank | Hub | Winter ALRB %/yr | Winter EAL (building, USD/yr) | WNTW ALRB % (share) | CWAV ALRB % (share) | ISTM ALRB % (share) | WNTW freq (events/yr) | CWAV freq (event-days/yr) | ISTM freq (event-days/yr) |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
for r in mw["ranking"]:
    c = r["contributions"]
    out.append(f"| {r['rank']} | {r['hub_id']} | {pct(r['winter_ALRB'], 6)} | {r['winter_EALB_usd']:,.0f} | "
               + " | ".join(f"{pct(c[z]['ALRB'], 6)} ({c[z]['share'] * 100:.0f}%)" for z in ("WNTW", "CWAV", "ISTM"))
               + " | " + " | ".join(f"{c[z]['AFREQ']:.2f}" for z in ("WNTW", "CWAV", "ISTM")) + " |")
out += ["", "Alternative orderings (context only): " + "; ".join(f"{k}: {' > '.join(v)}" for k, v in mw["alternative_orderings_for_context"].items())]

mh = J("miami_vs_houston.json")
out += ["", "## C. Miami-Dade vs Harris (Houston)", "",
        "| Hazard | Metric | Miami-Dade | Harris |", "|---|---|---:|---:|"]
for z, nm in (("HRCN", "Hurricane"), ("IFLD", "Inland Flooding"), ("CFLD", "Coastal Flooding")):
    m, h = mh["miami"][z], mh["houston"][z]
    out += [f"| {nm} | ALRB %/yr | {pct(m['ALRB'])} | {pct(h['ALRB'])} |",
            f"| | EAL building (USD/yr) | {m['EALB']:,.0f} | {h['EALB']:,.0f} |",
            f"| | Exposure EXPB (USD) / share of county building value | {m['EXPB']:,.0f} / {m['EXPB_share_of_BUILDVALUE'] * 100:.1f}% | {h['EXPB']:,.0f} / {h['EXPB_share_of_BUILDVALUE'] * 100:.1f}% |",
            f"| | Annualized frequency ({m['AFREQ_unit_v1_19_doc']}) | {m['AFREQ']:.4g} | {h['AFREQ']:.4g} |",
            f"| | Historic loss ratio HLRB | {m['HLRB']:.4g} | {h['HLRB']:.4g} |",
            f"| | ALR national percentile | {m['ALR_NPCTL']:.1f} | {h['ALR_NPCTL']:.1f} |"]

d = J("dallas_breakdown.json")
out += ["", "## D. Dallas County breakdown", "", f"Overall rank among the 8 hubs: **{d['rank_among_8_overall']} of 8**. Composite (all-18-hazard) ALR national percentile: {d['composite_all_hazard_ALR_NPCTL']:.1f}.", "",
        "| Hazard | ALRB %/yr | Share of Dallas aggregate | Rank among 8 hubs | National ALR percentile | FEMA EAL rating |", "|---|---:|---:|---:|---:|---|"]
for x in d["hazards_sorted_by_ALRB"]:
    share = "" if x["share"] is None else f"{x['share'] * 100:.2f}%"
    npctl = "-" if x["ALR_NPCTL"] is None else f"{x['ALR_NPCTL']:.1f}"
    rk = x["rank_among_8_for_this_hazard"] if x["ALRB"] is not None else "-"
    out.append(f"| {x['hazard']} | {pct(x['ALRB'], 6)} | {share} | {rk} | {npctl} | {x['EALR']} |")
out.append("")
out.append("Dallas category ranks among 8: " + ", ".join(f"{k} {v}" for k, v in d["category_ranks"].items()))

wx = J("hub_weather_2025_summary.json")["hubs"]
out += ["", "## Historical weather 2025 (ERA5 via Open-Meteo, modelled grid cell)", "",
        "| Hub | Grid cell (lat, lon, elev m) | Days | Nulls | Snow days >0 | Total snow cm | Days Tmin<0°C | Precip mm | Max daily gust km/h (date) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|"]
for r in wx:
    out.append(f"| {r['hub_id']} | {r['grid_lat']}, {r['grid_lon']}, {r['grid_elevation_m']:.0f} | {r['dates_returned']} | {0 if r['all_7_variables_null_free'] else 'some'} | "
               f"{r['snow_days_gt0']} | {r['total_snowfall_cm']} | {r['freezing_days_tmin_lt_0C']} | {r['annual_precipitation_mm']} | {r['max_daily_wind_gust_kmh']} ({r['date_of_max_gust']}) |")
(RES / "tables.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))
