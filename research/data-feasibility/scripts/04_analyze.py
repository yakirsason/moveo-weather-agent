"""Step 4 - offline analysis. Reads ONLY saved raw evidence (no network) and writes results/*.json|csv.

No weights, thresholds or synthetic scores are introduced. All rates are FEMA's own fields or
direct ratios of FEMA fields. Usage:  python -I scripts/04_analyze.py
"""
import csv
import json
import statistics
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EV, RES = ROOT / "evidence", ROOT / "results"
RES.mkdir(exist_ok=True)
HUBS = json.loads((ROOT / "scripts" / "hubs_proposed.json").read_text())

HAZ = {"WNTW": "Winter Weather", "CWAV": "Cold Wave", "ISTM": "Ice Storm", "IFLD": "Inland Flooding",
       "CFLD": "Coastal Flooding", "HRCN": "Hurricane", "TRND": "Tornado", "HAIL": "Hail",
       "SWND": "Strong Wind", "HWAV": "Heat Wave"}
CATEGORY = {"Winter": ["WNTW", "CWAV", "ISTM"], "Flood": ["IFLD", "CFLD"], "Hurricane": ["HRCN"],
            "Severe Storm": ["TRND", "HAIL", "SWND"], "Heat": ["HWAV"]}
# Annualized-frequency units verified in FEMA NRI v1.20 Technical Documentation (Dec 2025):
# Table 5 (PDF p.52) + hazard-section equation definitions + Appendix B periods of record.
# See evidence/docs/fema_v1.20_techdoc_findings.md. NOTE: v1.19 ArcGIS items said WNTW = "events/year";
# v1.20 states event-days/year. Frequencies differ in basis and period -> never sum across hazards.
AFREQ_UNIT = {"WNTW": "event-days/year (2005-2024)", "CWAV": "event-days/year (2005-2024)",
              "ISTM": "event-days/year (1946-2014)", "IFLD": "event-days/year (1996-2023)",
              "CFLD": "modelled events/year (sum of floodplain + high-tide-flooding sub-type frequencies)",
              "HRCN": "events/year (Atlantic 1851-2024)", "TRND": "events/year (1986-2023)",
              "HAIL": "events/year (1986-2023)", "SWND": "events/year (1986-2023)",
              "HWAV": "event-days/year (2005-2024)"}
STD_RATINGS = {"Very Low", "Relatively Low", "Relatively Moderate", "Relatively High", "Very High"}
ALL_B_HAZ = ["AVLN", "CFLD", "CWAV", "ERQK", "HAIL", "HWAV", "HRCN", "ISTM", "LNDS", "LTNG", "IFLD",
             "SWND", "TRND", "TSUN", "VLCN", "WFIR", "WNTW"]  # all hazards that carry _EALB/_ALRB


def jload(p):
    return json.loads((EV / p).read_text(encoding="utf-8"))


def wjson(name, obj):
    (RES / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def wcsv(name, rows):
    with (RES / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def rank(items, key):
    """Proposed product tie policy: descending by value at full float64 precision; EQUAL values receive
    EQUAL ranks (standard competition ranking 1,2,2,4); display order among ties is stable (hub_id asc).
    Ties are listed explicitly in tied_with."""
    s = sorted(items, key=lambda r: (-r[key], r["hub_id"]))
    for r in s:
        r["rank"] = 1 + sum(o[key] > r[key] for o in s)
        r["tied_with"] = [o["hub_id"] for o in s if o is not r and o[key] == r[key]]
    return s


def pct_below(value, population):
    """Building-only national percentile (our definition, not FEMA's): % of comparable counties whose
    value is strictly lower. Deterministic; reported with the comparison-set size."""
    return round(100 * sum(v < value for v in population) / len(population), 2)


# ---------------------------------------------------------------- 1. geography / registry
zones = {ln.split("\t")[2] for ln in (EV / "docs/iana_zone1970.tab").read_text(encoding="utf-8").splitlines()
         if ln and not ln.startswith("#")}
registry, geo_mismatch = [], []
for h in HUBS:
    g = jload(f"census/geocoder_{h['hub_id']}.json")["result"]
    c, s = g["geographies"]["Counties"][0], g["geographies"]["States"][0]
    reg = jload(f"census/tigerweb_region_{h['hub_id']}.json")["features"][0]["attributes"]
    div = jload(f"census/tigerweb_division_{h['hub_id']}.json")["features"][0]["attributes"]
    om = jload(f"openmeteo/hub_2025_daily_era5_{h['hub_id']}.json")
    nri = jload(f"fema/county_{h['hub_id']}_allfields.json")["features"][0]["attributes"]
    rec = {
        "hub_id": h["hub_id"], "name": h["name"], "lat": h["lat"], "lon": h["lon"],
        "county_fips": c["GEOID"], "county_name": c["NAME"], "county_lsad_code": c["LSADC"],
        "state_fips": c["STATE"], "state_abbr": s["STUSAB"], "state_name": s["NAME"],
        "census_region": reg["BASENAME"], "census_region_code": reg["REGION"],
        "census_division": div["BASENAME"], "census_division_code": div["DIVISION"],
        "iana_timezone": om["timezone"], "iana_timezone_in_tzdb_zone1970": om["timezone"] in zones,
        "fema_nri_id": nri["NRI_ID"], "fema_county_name": nri["COUNTY"], "fema_county_type": nri["COUNTYTYPE"],
        "fema_nri_version": nri["NRI_VER"],
        "proposed_fips": h["proposed_fips"], "proposed_fips_matches": c["GEOID"] == h["proposed_fips"],
        "census_benchmark": g["input"]["benchmark"]["benchmarkName"], "census_vintage": g["input"]["vintage"]["vintageName"],
        "sources": {"county": f"evidence/census/geocoder_{h['hub_id']}.json",
                    "region": f"evidence/census/tigerweb_region_{h['hub_id']}.json",
                    "timezone": f"evidence/openmeteo/hub_2025_daily_era5_{h['hub_id']}.json (timezone=auto)"},
    }
    if not rec["proposed_fips_matches"]:
        geo_mismatch.append(rec)
    registry.append(rec)
wjson("hub_registry.json", {"note": "Representative city-centre coordinates, not facility addresses. "
                                   "Add hubs by appending to scripts/hubs_proposed.json and re-running.",
                            "mismatches_vs_proposed": geo_mismatch, "hubs": registry})
wcsv("hub_registry.csv", [{k: v for k, v in r.items() if k != "sources"} for r in registry])
stl = jload("census/tigerweb_stlouis_city_vs_county.json")["features"]
stl_fema = jload("fema/stlouis_city_vs_county.json")["features"]

# ---------------------------------------------------------------- 2. FEMA records
sel = jload("fema/hubs_selected_fields.json")
assert "error" not in sel and len(sel["features"]) == 8, "combined FEMA query incomplete"
by_fips = {f["attributes"]["STCOFIPS"]: f["attributes"] for f in sel["features"]}
full = {h["hub_id"]: jload(f"fema/county_{h['hub_id']}_allfields.json") for h in HUBS}
fema_checks = []
for h in HUBS:
    d = full[h["hub_id"]]
    feats = d.get("features", [])
    fema_checks.append({"hub_id": h["hub_id"], "arcgis_error": d.get("error"), "n_features": len(feats),
                        "stcofips": feats[0]["attributes"]["STCOFIPS"] if feats else None,
                        "exceededTransferLimit": d.get("exceededTransferLimit"),
                        "nri_ver": feats[0]["attributes"]["NRI_VER"] if feats else None,
                        "identical_to_combined_query": bool(feats) and all(
                            feats[0]["attributes"].get(k) == v for k, v in by_fips[h["proposed_fips"]].items())})


def status_of(a, hz):
    ealr, alrb = a[f"{hz}_EALR"], a[f"{hz}_ALRB"]
    if ealr == "Not Applicable":
        return "not_applicable" if alrb is None else "ANOMALY_na_with_value"
    if ealr == "Insufficient Data":
        return "insufficient_data" if alrb is None else "ANOMALY_insufficient_with_value"
    if ealr == "No Expected Annual Losses":
        return "valid_zero" if alrb == 0 else "ANOMALY_noeal_nonzero"
    if ealr in STD_RATINGS and alrb is not None:
        return "valid_value"
    return f"UNEXPECTED({ealr},{alrb})"


# ---------------------------------------------------------------- 3. ALRB verification
verif = []
for h in HUBS:
    a = by_fips[h["proposed_fips"]]
    bv = a["BUILDVALUE"]
    for hz in HAZ:
        alrb, ealb, expb = a[f"{hz}_ALRB"], a[f"{hz}_EALB"], a[f"{hz}_EXPB"]
        calc = ealb / bv if ealb is not None else None
        absd = abs(alrb - calc) if alrb is not None and calc is not None else None
        rel = (absd / alrb if alrb else (0.0 if absd == 0 else None)) if absd is not None else None
        verif.append({"hub_id": h["hub_id"], "stcofips": a["STCOFIPS"], "hazard": hz, "status": status_of(a, hz),
                      "BUILDVALUE": bv, "EALB": ealb, "EXPB": expb, "ALRB_reported": alrb, "EALB_div_BUILDVALUE": calc,
                      "abs_diff": absd, "rel_diff": rel,
                      "EALB_div_EXPB": (ealb / expb) if ealb is not None and expb else None,
                      "EXPB_div_BUILDVALUE": (expb / bv) if expb is not None else None})
wcsv("alrb_verification.csv", verif)
num = [v for v in verif if v["rel_diff"] is not None]
alt = [v for v in num if v["EALB_div_EXPB"] is not None and v["ALRB_reported"]]
alrb_summary = {
    "hypothesis": "ALRB = EALB / BUILDVALUE (county total building value)",
    "n_hub_hazard_pairs": len(verif), "n_numeric_pairs_compared": len(num),
    "n_null_pairs_not_applicable": sum(v["status"] == "not_applicable" for v in verif),
    "max_abs_diff": max(v["abs_diff"] for v in num), "max_rel_diff": max(v["rel_diff"] for v in num),
    "median_rel_diff": statistics.median(v["rel_diff"] for v in num),
    "pairs_exactly_equal_float64": sum(v["abs_diff"] == 0 for v in num),
    "alternative_EALB_div_EXPB_max_rel_diff_vs_reported": max(abs(v["EALB_div_EXPB"] - v["ALRB_reported"]) / v["ALRB_reported"] for v in alt),
    "coastal_flood_EXPB_share_of_BUILDVALUE": {v["hub_id"]: v["EXPB_div_BUILDVALUE"] for v in verif if v["hazard"] == "CFLD" and v["EXPB"] is not None},
    "denominator_is_constant_across_hazards": "BUILDVALUE is a single county-level field; ALRB matches EALB/BUILDVALUE for every hazard, "
                                              "while EALB/EXPB diverges (e.g. coastal flooding, where EXPB is a fraction of BUILDVALUE).",
    "representation": "dimensionless fraction of total county building value per year (multiply by 100 for %/yr)",
}

# composite fields: does FEMA itself sum hazard EALs? what is ALR_VALB?
composite = []
for h in HUBS:
    a = full[h["hub_id"]]["features"][0]["attributes"]
    s_eal = sum(a[f"{z}_EALB"] or 0 for z in ALL_B_HAZ)
    s_alr = sum(a[f"{z}_ALRB"] or 0 for z in ALL_B_HAZ)
    composite.append({"hub_id": h["hub_id"], "EAL_VALB": a["EAL_VALB"], "sum_EALB_17_hazards": s_eal,
                      "sum_EALB_over_EAL_VALB": s_eal / a["EAL_VALB"], "ALR_VALB": a["ALR_VALB"],
                      "EAL_VALB_div_BUILDVALUE": a["EAL_VALB"] / a["BUILDVALUE"],
                      "sum_ALRB_17_hazards": s_alr, "ALR_VALB_over_EAL_VALB_div_BV": a["ALR_VALB"] / (a["EAL_VALB"] / a["BUILDVALUE"]),
                      "FEMA_composite_ALR_NPCTL_all_hazard_all_consequence": a["ALR_NPCTL"],
                      "sum_EALB_10_selected": sum(a[f"{z}_EALB"] or 0 for z in HAZ),
                      "selected_share_of_composite_EAL_VALB": sum(a[f"{z}_EALB"] or 0 for z in HAZ) / a["EAL_VALB"],
                      "non_selected_hazard_EALB": {z: a[f"{z}_EALB"] for z in ALL_B_HAZ if z not in HAZ and a[f"{z}_EALB"]}})
alrb_summary["composite_checks"] = composite
wjson("alrb_verification_summary.json", alrb_summary)

# ---------------------------------------------------------------- 3b. national building-only comparison sets
# FEMA _ALR_NPCTL is an EAL-weighted blend of building, population and agriculture rate percentiles
# (Tech Doc v1.20 Eq.17-19) and is NOT a building percentile. We compute our own, building-only:
#  * per hazard: among counties where that hazard is applicable and ALRB is numeric
#    (excludes 'Not Applicable' and 'Insufficient Data'), % of counties with strictly lower ALRB
#  * 10-hazard aggregate: among counties with no 'Insufficient Data' in the 10 hazards
#    (Not Applicable -> 0, as in D10), % of counties with a strictly lower aggregate
nat_rows = [f["attributes"] for pg in (0, 1) for f in jload(f"fema/national_alrb_page{pg}.json")["features"]]
assert len(nat_rows) == 3232 and len({r["STCOFIPS"] for r in nat_rows}) == 3232, "national ALRB pull incomplete"
nat_by_hz = {hz: [r[f"{hz}_ALRB"] for r in nat_rows if r[f"{hz}_ALRB"] is not None and r[f"{hz}_EALR"] != "Not Applicable"]
             for hz in HAZ}
nat_agg = []
for r in nat_rows:
    vals = [(0.0 if r[f"{z}_EALR"] == "Not Applicable" else r[f"{z}_ALRB"]) for z in HAZ]
    if all(v is not None for v in vals):
        nat_agg.append(sum(vals))
national_sets = {"per_hazard_n_comparable": {hz: len(v) for hz, v in nat_by_hz.items()},
                 "aggregate_n_comparable": len(nat_agg),
                 "definition": "percent of comparable US counties with a strictly lower building ALRB (ours, not a FEMA field)"}

# ---------------------------------------------------------------- 4. hub profiles + rankings
profiles = []
for h, reg in zip(HUBS, registry):
    a = by_fips[h["proposed_fips"]]
    hz_rows = {}
    for hz, nm in HAZ.items():
        st = status_of(a, hz)
        hz_rows[hz] = {"hazard": nm, "status": st, "ALRB": a[f"{hz}_ALRB"], "EALB": a[f"{hz}_EALB"],
                       "EXPB": a[f"{hz}_EXPB"], "AFREQ": a[f"{hz}_AFREQ"], "AFREQ_unit_v1_20": AFREQ_UNIT[hz],
                       "EVNTS": a[f"{hz}_EVNTS"], "HLRB": a[f"{hz}_HLRB"], "EALR": a[f"{hz}_EALR"],
                       "building_ALRB_national_pct_below": (pct_below(a[f"{hz}_ALRB"], nat_by_hz[hz])
                                                            if st == "valid_value" or st == "valid_zero" else None),
                       "FEMA_ALR_NPCTL_all_consequence": a[f"{hz}_ALR_NPCTL"], "RISKS": a[f"{hz}_RISKS"], "RISKR": a[f"{hz}_RISKR"]}
    contrib = {hz: (r["ALRB"] if r["status"] in ("valid_value", "valid_zero") else 0.0 if r["status"] == "not_applicable" else None)
               for hz, r in hz_rows.items()}
    incomplete = [hz for hz, v in contrib.items() if v is None]
    cats = {c: (None if any(contrib[z] is None for z in zs) else sum(contrib[z] for z in zs)) for c, zs in CATEGORY.items()}
    total = None if incomplete else sum(contrib.values())
    dom = max((z for z in HAZ if contrib[z] is not None), key=lambda z: contrib[z])
    sorted_contrib = sorted(((z, contrib[z]) for z in HAZ if contrib[z]), key=lambda t: -t[1])
    profiles.append({
        "hub_id": h["hub_id"], "name": h["name"], "county_fips": reg["county_fips"], "county": reg["county_name"],
        "state": reg["state_abbr"], "census_region": reg["census_region"], "nri_version": a["NRI_VER"],
        "BUILDVALUE": a["BUILDVALUE"], "hazards": hz_rows,
        "category_aggregate_ALRB": cats, "aggregate_weather_ALRB_10": total,
        "aggregate_weather_ALRB_10_pct_per_year": total * 100 if total is not None else None,
        "aggregate_building_national_pct_below": pct_below(total, nat_agg) if total is not None else None,
        "dominant_hazard": dom, "dominant_hazard_share_of_aggregate": contrib[dom] / total if total else None,
        "contribution_shares": {z: v / total for z, v in sorted_contrib} if total else None,
        "not_applicable_hazards_counted_as_zero": [z for z, r in hz_rows.items() if r["status"] == "not_applicable"],
        "incomplete_hazards": incomplete, "data_completeness": "complete" if not incomplete else "incomplete",
        "composite_all18_ALR_VALB": a["ALR_VALB"], "FEMA_composite_ALR_NPCTL_all_hazard_all_consequence": a["ALR_NPCTL"],
    })
wjson("fema_hub_profiles.json", profiles)
wjson("national_building_percentile_basis.json", national_sets)
long_rows = [{"hub_id": p["hub_id"], "county_fips": p["county_fips"], "hazard_code": hz, **r}
             for p in profiles for hz, r in p["hazards"].items()]
wcsv("fema_hub_hazard_long.csv", long_rows)

agg = rank([{"hub_id": p["hub_id"], "name": p["name"], "aggregate_ALRB": p["aggregate_weather_ALRB_10"],
             "dominant_hazard": p["dominant_hazard"], "dominant_share": p["dominant_hazard_share_of_aggregate"],
             "IFLD_share": (p["contribution_shares"] or {}).get("IFLD", 0)} for p in profiles], "aggregate_ALRB")
# sensitivity: same ranking excluding inland flooding (diagnostic only - not a proposed metric)
ex_ifld = rank([{"hub_id": p["hub_id"], "aggregate_ALRB_excl_IFLD": p["aggregate_weather_ALRB_10"] - p["hazards"]["IFLD"]["ALRB"]}
                for p in profiles], "aggregate_ALRB_excl_IFLD")
cat_rank = {c: rank([{"hub_id": p["hub_id"], "category_ALRB": p["category_aggregate_ALRB"][c]} for p in profiles], "category_ALRB")
            for c in CATEGORY}
wjson("aggregate_rankings.json", {"overall_10_hazards": agg, "category_rankings": cat_rank,
                                  "diagnostic_overall_excluding_inland_flooding": ex_ifld,
                                  "tie_policy": "descending by value at full float64 precision; equal values receive equal ranks "
                                                "(competition ranking 1,2,2,4); stable display order by hub_id; ties listed in tied_with"})

# Midwest winter
mw = []
for hid in ["chicago", "minneapolis", "detroit", "st_louis"]:
    p = next(x for x in profiles if x["hub_id"] == hid)
    w = {z: p["hazards"][z] for z in CATEGORY["Winter"]}
    tot = p["category_aggregate_ALRB"]["Winter"]
    mw.append({"hub_id": hid, "county": p["county"], "winter_ALRB": tot, "winter_ALRB_pct_per_year": tot * 100,
               "winter_EALB_usd": sum(w[z]["EALB"] for z in w),
               "contributions": {z: {"ALRB": w[z]["ALRB"], "share": w[z]["ALRB"] / tot, "EALB": w[z]["EALB"],
                                     "AFREQ": w[z]["AFREQ"], "AFREQ_unit": AFREQ_UNIT[z], "EVNTS": w[z]["EVNTS"],
                                     "building_ALRB_national_pct_below": w[z]["building_ALRB_national_pct_below"],
                                     "FEMA_ALR_NPCTL_all_consequence": w[z]["FEMA_ALR_NPCTL_all_consequence"], "RISKS": w[z]["RISKS"], "EALR": w[z]["EALR"]} for z in w},
               "winter_share_of_10_hazard_aggregate": tot / p["aggregate_weather_ALRB_10"]})
mw_ranked = rank(mw, "winter_ALRB")
mw_alt = {
    "by_winter_EALB_usd": [r["hub_id"] for r in sorted(mw, key=lambda r: -r["winter_EALB_usd"])],
    "by_WNTW_AFREQ_event_days_per_year": [r["hub_id"] for r in sorted(mw, key=lambda r: -r["contributions"]["WNTW"]["AFREQ"])],
    "by_CWAV_AFREQ_event_days_per_year": [r["hub_id"] for r in sorted(mw, key=lambda r: -r["contributions"]["CWAV"]["AFREQ"])],
    "by_WNTW_RISKS": [r["hub_id"] for r in sorted(mw, key=lambda r: -r["contributions"]["WNTW"]["RISKS"])],
}
wjson("midwest_winter_ranking.json", {"metric": "sum of WNTW+CWAV+ISTM building ALRB (fraction of county building value per year)",
                                      "ranking": mw_ranked, "alternative_orderings_for_context": mw_alt})

# Miami vs Houston
mh = {}
for hid in ["miami", "houston"]:
    p = next(x for x in profiles if x["hub_id"] == hid)
    mh[hid] = {"county": p["county"], "BUILDVALUE": p["BUILDVALUE"],
               **{z: {k: p["hazards"][z][k] for k in ("ALRB", "EALB", "EXPB", "AFREQ", "EVNTS", "HLRB", "EALR", "building_ALRB_national_pct_below", "FEMA_ALR_NPCTL_all_consequence", "RISKS")}
                  | {"AFREQ_unit_v1_20": AFREQ_UNIT[z], "EXPB_share_of_BUILDVALUE": p["hazards"][z]["EXPB"] / p["BUILDVALUE"]}
                  for z in ("HRCN", "IFLD", "CFLD")},
               "sum_HRCN_IFLD_CFLD_ALRB": sum(p["hazards"][z]["ALRB"] for z in ("HRCN", "IFLD", "CFLD"))}
mh["higher_by_hazard"] = {z: max(("miami", "houston"), key=lambda k: mh[k][z]["ALRB"]) for z in ("HRCN", "IFLD", "CFLD")}
mh["ratio_miami_over_houston_ALRB"] = {z: mh["miami"][z]["ALRB"] / mh["houston"][z]["ALRB"] for z in ("HRCN", "IFLD", "CFLD")}
mh["ratio_miami_over_houston_EALB_usd"] = {z: mh["miami"][z]["EALB"] / mh["houston"][z]["EALB"] for z in ("HRCN", "IFLD", "CFLD")}
wjson("miami_vs_houston.json", mh)

# Dallas
dp = next(x for x in profiles if x["hub_id"] == "dallas")
dal_rank_overall = next(r for r in agg if r["hub_id"] == "dallas")
dallas = {"county": dp["county"], "aggregate_weather_ALRB_10": dp["aggregate_weather_ALRB_10"],
          "rank_among_8_overall": dal_rank_overall["rank"],
          "aggregate_building_national_pct_below": dp["aggregate_building_national_pct_below"],
          "hazards_sorted_by_ALRB": sorted(({"hazard": z, "ALRB": r["ALRB"], "share": (dp["contribution_shares"] or {}).get(z),
                                             "EALR": r["EALR"], "building_ALRB_national_pct_below": r["building_ALRB_national_pct_below"],
                                             "FEMA_ALR_NPCTL_all_consequence": r["FEMA_ALR_NPCTL_all_consequence"], "RISKS": r["RISKS"],
                                             "rank_among_8_for_this_hazard": next(q["rank"] for q in rank(
                                                 [{"hub_id": x["hub_id"], "v": x["hazards"][z]["ALRB"] or 0.0} for x in profiles], "v")
                                                 if q["hub_id"] == "dallas")}
                                            for z, r in dp["hazards"].items()), key=lambda t: -(t["ALRB"] or 0)),
          "category_ranks": {c: next(r["rank"] for r in cat_rank[c] if r["hub_id"] == "dallas") for c in CATEGORY},
          "FEMA_composite_ALR_NPCTL_all_hazard_all_consequence": dp["FEMA_composite_ALR_NPCTL_all_hazard_all_consequence"]}
wjson("dallas_breakdown.json", dallas)

# ---------------------------------------------------------------- 5. missing-data semantics (national, observed)
sem = {}
for hz in HAZ:
    d = jload(f"fema/national_semantics_{hz}.json")
    rows = []
    for f in d["features"]:
        a = f["attributes"]
        if a[f"{hz}_EALR"] in STD_RATINGS and a[f"{hz}_RISKR"] in STD_RATINGS:
            continue
        rows.append({"EALR": a[f"{hz}_EALR"], "RISKR": a[f"{hz}_RISKR"], "n_counties": a["n_rows"],
                     **{f"nonnull_{s}": a[f"nonnull_{s}"] for s in ("ALRB", "EALB", "AFREQ", "EXPB", "RISKS")},
                     "ALRB_range": [a["min_ALRB"], a["max_ALRB"]], "AFREQ_range": [a["min_AFREQ"], a["max_AFREQ"]]})
    std = [f["attributes"] for f in d["features"] if f["attributes"][f"{hz}_EALR"] in STD_RATINGS and f["attributes"][f"{hz}_RISKR"] in STD_RATINGS]
    sem[hz] = {"total_counties": sum(f["attributes"]["n_rows"] for f in d["features"]),
               "standard_rating_counties": sum(a["n_rows"] for a in std),
               "standard_rating_null_ALRB": sum(a["n_rows"] - a["nonnull_ALRB"] for a in std),
               "standard_rating_with_zero_ALRB_present": any(a["min_ALRB"] == 0 for a in std),
               "non_standard_groups": rows}
om_nulls = {}
for f in sorted((EV / "openmeteo").glob("*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    if "daily" in d:
        om_nulls[f.name] = {k: {"n": len(v), "nulls": sum(x is None for x in v)} for k, v in d["daily"].items() if k != "time"}
    else:
        om_nulls[f.name] = {"error_body": d}
wjson("missing_data_assessment.json", {
    "fema_hub_status_matrix": {p["hub_id"]: {z: r["status"] for z, r in p["hazards"].items()} for p in profiles},
    "fema_national_observed_semantics": sem,
    "fema_version_consistency": json.loads((EV / "fema/nri_ver_distribution.json").read_text())["features"],
    "fema_per_hub_query_checks": fema_checks,
    "openmeteo_null_counts": om_nulls,
})

# ---------------------------------------------------------------- 6. Open-Meteo: Denver + all hubs
def daily_checks(d, var, y0=date(2025, 1, 1), y1=date(2025, 12, 31)):
    t, v = d["daily"]["time"], d["daily"][var]
    expected = [(y0 + timedelta(i)).isoformat() for i in range((y1 - y0).days + 1)]
    valid = [x for x in v if isinstance(x, (int, float)) and x == x and x >= 0]
    return {"expected_calendar_days": len(expected), "returned_dates": len(t), "unique_dates": len(set(t)),
            "duplicate_dates": len(t) - len(set(t)), "dates_equal_expected_sequence": t == expected,
            "first_date": t[0], "last_date": t[-1], "arrays_aligned": len(t) == len(v),
            "valid_observations": len(valid), "missing_or_invalid": len(v) - len(valid)}, t, v


den = {}
for model, fn in (("era5", "denver_2025_snowfall_era5.json"), ("best_match(default)", "denver_2025_snowfall_best_match.json"),
                  ("era5_land", "denver_2025_snowfall_era5_land.json")):
    d = jload(f"openmeteo/{fn}")
    chk, t, v = daily_checks(d, "snowfall_sum")
    vals = [x for x in v if x is not None]
    pos = [x for x in vals if x > 0]
    miss = chk["missing_or_invalid"]
    r = {"source_file": f"evidence/openmeteo/{fn}", "returned_grid_lat": d["latitude"], "returned_grid_lon": d["longitude"],
         "grid_elevation_m": d["elevation"], "timezone": d["timezone"], "utc_offset_seconds": d["utc_offset_seconds"],
         "unit": d["daily_units"]["snowfall_sum"], **chk}
    if vals:
        r.update({"days_snowfall_gt_0": len(pos), "days_snowfall_eq_0": len(vals) - len(pos),
                  "pct_snow_days_among_valid": round(100 * len(pos) / len(vals), 2),
                  "coverage_pct": round(100 * len(vals) / chk["expected_calendar_days"], 2),
                  "pct_bounds_full_year": [round(100 * len(pos) / 365, 2), round(100 * (len(pos) + miss) / 365, 2)],
                  "total_snowfall_cm": round(sum(vals), 2), "max_daily_snowfall_cm": max(vals),
                  "min_positive_daily_snowfall_cm": min(pos) if pos else None,
                  "descriptive_distribution_of_snow_days_cm": {  # illustrative bins only; NOT risk thresholds
                      ">0": len(pos), ">=0.1": sum(x >= 0.1 for x in vals), ">=1.0": sum(x >= 1 for x in vals),
                      ">=2.54 (1 inch)": sum(x >= 2.54 for x in vals), ">=15.24 (6 inch)": sum(x >= 15.24 for x in vals)},
                  "snow_days_by_month": {m: sum(1 for tt, x in zip(t, v) if x and x > 0 and tt[5:7] == m) for m in
                                         [f"{i:02d}" for i in range(1, 13)]}})
    else:
        r["note"] = "all values null - model provides no snowfall variable"
    den[model] = r
wjson("denver_snowfall_2025.json", {"location": {"lat": 39.7392, "lon": -104.9903, "timezone": "America/Denver"},
                                    "period": ["2025-01-01", "2025-12-31"], "primary_model": "era5", "by_model": den})

wx = []
for h in HUBS:
    d = jload(f"openmeteo/hub_2025_daily_era5_{h['hub_id']}.json")
    dl = d["daily"]
    chk, _, _ = daily_checks(d, "snowfall_sum")
    ok = {k: all(x is not None for x in vv) for k, vv in dl.items() if k != "time"}
    gust = dl["wind_gusts_10m_max"]
    wx.append({"hub_id": h["hub_id"], "model": "era5", "grid_lat": d["latitude"], "grid_lon": d["longitude"],
               "grid_elevation_m": d["elevation"], "timezone": d["timezone"],
               "dates_returned": chk["returned_dates"], "duplicates": chk["duplicate_dates"],
               "complete_year": chk["dates_equal_expected_sequence"], "all_7_variables_null_free": all(ok.values()),
               "snow_days_gt0": sum(x > 0 for x in dl["snowfall_sum"]), "total_snowfall_cm": round(sum(dl["snowfall_sum"]), 1),
               "freezing_days_tmin_lt_0C": sum(x < 0 for x in dl["temperature_2m_min"]),
               "annual_precipitation_mm": round(sum(dl["precipitation_sum"]), 1),
               "annual_rain_mm": round(sum(dl["rain_sum"]), 1),
               "max_daily_precip_mm": max(dl["precipitation_sum"]),
               "max_daily_wind_gust_kmh": max(gust), "date_of_max_gust": dl["time"][gust.index(max(gust))],
               "max_daily_wind_speed_kmh": max(dl["wind_speed_10m_max"]),
               "min_tmin_C": min(dl["temperature_2m_min"]), "max_tmax_C": max(dl["temperature_2m_max"]),
               "units": d["daily_units"]})
wjson("hub_weather_2025_summary.json", {"caveat": "Modelled ERA5 reanalysis grid-cell values (~0.25 deg), not station observations. "
                                                  "Descriptive context only; not part of any risk score.", "hubs": wx})
wcsv("hub_weather_2025_summary.csv", [{k: v for k, v in r.items() if k != "units"} for r in wx])

# ---------------------------------------------------------------- 7. performance
log = [json.loads(ln) for ln in (EV / "request_log.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
perf = {}
for r in log:
    host = r["url"].split("/")[2]
    perf.setdefault(host, []).append(r)
perf_out = {}
for host, rs in perf.items():
    ds = sorted(x["duration_ms"] for x in rs)
    perf_out[host] = {"requests": len(rs), "statuses": {str(s): sum(x["http_status"] == s for x in rs) for s in {x["http_status"] for x in rs}},
                      "median_ms": statistics.median(ds), "p90_ms": ds[int(0.9 * (len(ds) - 1))], "max_ms": ds[-1],
                      "max_bytes": max(x["bytes"] for x in rs)}
wjson("api_performance.json", {"note": "Single-client measurements from one network location; indicative only.",
                               "by_host": perf_out, "first_request_utc": log[0]["request_utc"], "last_request_utc": log[-1]["request_utc"]})
print("results written:", sorted(p.name for p in RES.iterdir()))

# ---------------------------------------------------------------- 8. frequency basis check (EVNTS / AFREQ)
# If AFREQ = EVNTS / record_years, the ratio reveals each hazard's implied period of record.
# Differing ratios across hazards show frequencies are not on a common basis (diagnostic, inference only).
fq = []
for p in profiles:
    for hz, r in p["hazards"].items():
        if r["EVNTS"] is not None and r["AFREQ"]:
            fq.append({"hub_id": p["hub_id"], "hazard": hz, "EVNTS": r["EVNTS"], "AFREQ": r["AFREQ"],
                       "EVNTS_div_AFREQ": round(r["EVNTS"] / r["AFREQ"], 3), "AFREQ_unit_v1_20": AFREQ_UNIT[hz]})
        elif r["status"] != "not_applicable":
            fq.append({"hub_id": p["hub_id"], "hazard": hz, "EVNTS": r["EVNTS"], "AFREQ": r["AFREQ"],
                       "EVNTS_div_AFREQ": None, "AFREQ_unit_v1_20": AFREQ_UNIT[hz]})
wcsv("afreq_basis_check.csv", fq)
by_h = {}
for r in fq:
    if r["EVNTS_div_AFREQ"] is not None:
        by_h.setdefault(r["hazard"], []).append(r["EVNTS_div_AFREQ"])
wjson("afreq_basis_summary.json", {hz: {"min": min(v), "max": max(v), "n": len(v)} for hz, v in by_h.items()})
print("afreq basis:", {hz: (min(v), max(v)) for hz, v in by_h.items()})

# ---------------------------------------------------------------- 9. NOAA GHCN-D station cross-check (supplementary)
noaa_p = EV / "noaa/ghcnd_USW00003017_2025_snow.json"
if noaa_p.exists():
    nd = json.loads(noaa_p.read_text(encoding="utf-8"))
    expected = [(date(2025, 1, 1) + timedelta(i)).isoformat() for i in range(365)]
    got = {r["DATE"]: r for r in nd}
    missing = [d0 for d0 in expected if d0 not in got or got[d0].get("SNOW") in (None, "")]
    vals = {d0: float(got[d0]["SNOW"]) for d0 in expected if d0 not in missing}
    trace = [d0 for d0 in vals if (got[d0].get("SNOW_ATTRIBUTES") or ",").split(",")[0] == "T"]
    pos = [d0 for d0, v in vals.items() if v > 0]
    era = jload("openmeteo/denver_2025_snowfall_era5.json")["daily"]
    era_pos = {t for t, v in zip(era["time"], era["snowfall_sum"]) if v and v > 0}
    wjson("denver_snowfall_2025_station_crosscheck.json", {
        "source": "NOAA NCEI GHCN-Daily USW00003017 (Denver Intl Airport), SNOW in mm (units=metric)",
        "caveat": "Station ~30 km from hub coordinate; different quantity (measured snowfall) vs ERA5 modelled grid-cell snowfall.",
        "expected_days": 365, "records_returned": len(nd), "valid_snow_obs": len(vals), "missing_dates": missing,
        "days_snow_gt_0": len(pos), "trace_days_flagged_T_recorded_as_0": len(trace),
        "pct_snow_days_among_valid": round(100 * len(pos) / len(vals), 2),
        "pct_bounds_full_year_if_missing_were_snow_or_not": [round(100 * len(pos) / 365, 2), round(100 * (len(pos) + len(missing)) / 365, 2)],
        "total_snowfall_cm": round(sum(vals.values()) / 10, 2), "max_daily_snowfall_cm": max(vals.values()) / 10,
        "era5_vs_station_day_agreement": {"both_snow": len(era_pos & set(pos)), "era5_only": len(era_pos - set(pos)),
                                          "station_only": len(set(pos) - era_pos)},
    })
