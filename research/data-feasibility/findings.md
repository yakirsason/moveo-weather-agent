# Phase 1 feasibility report: Weather Risk Intelligence Agent

All requests were made on 2026-12-02 between 09:38 and 10:00 UTC. The scripts used only the Python standard library. Every number below can be regenerated offline from `evidence/` with `scripts/04_analyze.py` and `scripts/05_tables.py`. Full tables are in [results/tables.md](results/tables.md).

## 1. Executive summary

**Verdict: CONDITIONAL PASS.** Both data sources are live, need no authentication, and returned complete data for all 8 hubs. The proposed FEMA metric was verified to the bit, and all four example questions can be answered with real numbers. The conditions are four evidence gaps and some methodology decisions the owner needs to make:

1. **ALRB was verified exactly.** For all 73 numeric hub×hazard pairs, the reported `_ALRB` equals `_EALB / BUILDVALUE` with an absolute difference of 0.0 in float64. The value is a fraction of total county building value per year, not a percentage. The denominator is the same county-wide `BUILDVALUE` for every hazard, not the hazard exposure `_EXPB`. FEMA's own composite `EAL_VALB` is exactly the sum of the 17 hazard EALBs, so FEMA itself aggregates by summation.
2. **Inland Flooding dominates the aggregate.** It is the dominant hazard in 7 of 8 hubs and makes up 51–89% of each hub's 10-hazard aggregate. The only exception is Miami, where Hurricane is dominant. In practice, the overall ranking is close to an inland-flood ranking.
3. **Winter and heat losses are tiny in building-loss terms.** Winter is 0.2–1.0% of each Midwest hub's aggregate, and Heat Wave ALRB is about 10⁻⁹. On ALRB, Minneapolis ranks *last* of the 4 Midwest hubs for winter, but it has the *highest* winter frequencies (16.6 winter-weather events/yr and 8.9 cold-wave event-days/yr). ALRB measures building damage, not operational disruption. This is the most important methodology finding.
4. **The Dallas premise is only partly supported.** Dallas ranks **5 of 8** overall. It is nationally extreme for **hail (ALR percentile 98.3) and tornado (97.9)**, and it ranks #1 of the 8 hubs for tornado and #2 for hail, winter and severe storm.
5. **Evidence gaps:**
   - (a) `hazards.fema.gov` reset every TLS connection, so the v1.20 Technical Documentation could not be retrieved. FEMA-owned ArcGIS item metadata was used instead.
   - (b) Annualized-frequency units are documented by FEMA only for v1.19 (March 2023).
   - (c) FEMA's composite `ALR_VALB` is a constant **1.12256×** `EAL_VALB/BUILDVALUE` for every hub, which is unexplained.
   - (d) Open-Meteo's free tier is **non-commercial only**.

## 2. API feasibility results

| Source | Endpoint | Auth | Result |
|---|---|---|---|
| FEMA NRI Counties | `services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0/query` | None | The candidate endpoint is **current**: it is a FEMA-owned view layer `NRI_Counties_Prod` with 467 fields, data version "December 2025 (1.20.0)". All 8 hubs returned exactly 1 record each. |
| Open-Meteo archive | `archive-api.open-meteo.com/v1/archive` | None (free tier) | `models=era5` honoured: the response is the exact 0.25° grid cell. 365/365 days, 0 nulls, all 7 variables for all 8 hubs. |
| Census Geocoder | `geocoding.geo.census.gov/geocoder/geographies/coordinates` | None | 8/8 resolved, benchmark `Public_AR_Current`, vintage `Current_Current`. |
| Census TIGERweb | `tigerWMS_Current/MapServer/62` (Regions), `/60` (Divisions) | None | 8/8 resolved. The Geocoder itself does not return region. |
| FEMA NRI web docs | `hazards.fema.gov/nri/*` | — | **FAILED**: TLS reset from 3 clients. `fema.gov` returns 403. See `evidence/docs/references.md`. |

**HTTP 200 does not mean success. These behaviours were observed (raw files in `evidence/fema/invalid_*`, `evidence/openmeteo/invalid_*`):**

| Case | Observed response |
|---|---|
| Unknown FIPS `'99999'` | HTTP 200, `features: []` |
| FIPS without leading zero `'8031'` | HTTP 200, `features: []`. **FIPS must be a 5-character string.** |
| Unquoted numeric `STCOFIPS=17031` | HTTP 200, 1 match (implicit cast; do not rely on it) |
| Unknown field / malformed `where` / bad layer | HTTP 200 + `{"error":{"code":400,...}}` |
| `statisticType: countDistinct` | HTTP 200 + error object (not supported) |
| Long GET query (2,248-char URL; a 2,087-char GET succeeded) | **HTTP 404 with an IIS HTML page**, not JSON (`evidence/fema/errors/`). The same query via **POST** succeeded. |
| Ocean point to Census Geocoder | HTTP 200, `Counties: []` |
| Open-Meteo bad variable, model or reversed dates | HTTP 400 `{"error":true,"reason":...}` |
| Open-Meteo daily request **without `timezone`** | HTTP 200, **silently GMT** (`utc_offset_seconds: 0`), even though the docs say timezone is required |
| Open-Meteo ERA5, last 7 days (2026-11-25..12-01) | 1 value, then **6 trailing `null`s** (documented 5-day ERA5 delay) |
| Open-Meteo `models=era5_land` snowfall | **365/365 `null`**. ERA5-Land has no snowfall variable. |

## 3. Verified geographic mappings

**All 8 proposed FIPS codes are correct. There are no mismatches.** Sources: `evidence/census/`, `results/hub_registry.json`.

| Hub | County (Census) | FIPS | Region / Division | IANA tz | FEMA COUNTYTYPE |
|---|---|---|---|---|---|
| Chicago | Cook County | `17031` | Midwest / East North Central | America/Chicago | County |
| Minneapolis | Hennepin County | `27053` | Midwest / West North Central | America/Chicago | County |
| Detroit | Wayne County | `26163` | Midwest / East North Central | America/Detroit | County |
| St. Louis | **St. Louis city** (LSAD 25) | `29510` | Midwest / West North Central | America/Chicago | **City** |
| Denver | Denver County | `08031` | West / Mountain | America/Denver | County |
| Dallas | Dallas County | `48113` | South / West South Central | America/Chicago | County |
| Houston | Harris County | `48201` | South / West South Central | America/Chicago | County |
| Miami | Miami-Dade County | `12086` | South / South Atlantic | America/New_York | County |

- **St. Louis:** the coordinate falls in **St. Louis city (29510)**. This is an independent city: TIGERweb FUNCSTAT `F`, LSAD 25, NRI building value $74.3B. It is a separate county-equivalent from **St. Louis County (29189)**, which has LSAD 06 and NRI building value $263.9B. Both exist as separate NRI records. Choosing between them is a business decision (§11).
- **Timezones** come from Open-Meteo `timezone=auto`, which is a coordinate-based lookup, and every identifier was checked against IANA `zone1970.tab`. This is not a formal point-in-polygon check against an authoritative boundary file. It is adequate for these 8 counties. Future hubs near zone boundaries need a boundary-based check.
- **Leading zeros:** Denver `08031` is returned as a string by Census and by FEMA (`STCOFIPS` is `esriFieldTypeString`).

## 4. Dataset versions and field definitions

- **Version:** every one of the 3,232 county records has `NRI_VER = "December 2025"`. The FEMA item description states "December 2025 (1.20.0)". The layer's `dataLastEditDate` is 2025-12-16 and the item was modified 2025-12-18. Separately, `schemaLastEditDate` is 2026-11-02, so the schema changed after the data release and should be watched.
- **Uniqueness:** 3,232 rows, 3,232 distinct `STCOFIPS`, 0 duplicates (HAVING COUNT>1 query).
- **Prefixes:** all 10 proposed prefixes exist. `IFLD` is labelled **"Inland Flooding"**. FEMA's v1.19 items still call it "Riverine Flooding", so this is a rename or redefinition in v1.20, and the scope change could not be confirmed from the docs.
- **Fields verified:** all of these exist as doubles unless noted: `_ALRB`, `_EALB`, `_AFREQ`, `_EXPB`, `_EALR` (string), `_RISKS`, `_RISKR` (string), `STCOFIPS`, `COUNTY`, `STATE`, `BUILDVALUE`, `NRI_VER` (string). Also needed:
  - `_EVNTS` (event count)
  - `_HLRB` (historic loss ratio)
  - `_ALR_NPCTL`: **national percentile of the hazard's loss rate.** It is scale-free and is a better extreme-hazard indicator than `_RISKS`.
  - `COUNTYTYPE`, `STATEABBRV`, `EAL_VALB`, `ALR_VALB`
  - `_EALR` is required to tell apart N/A, insufficient data and valid zero (§7).
- **Units:**
  - `BUILDVALUE`, `_EALB`, `_EXPB` are USD.
  - `_ALRB` is a fraction per year (Houston aggregate 0.001895 = 0.1895%/yr).
  - `_RISKS` and `_ALR_NPCTL` are 0–100.
  - Precision is full float64. Some inputs are visibly rounded or discrete (Miami IFLD `AFREQ = 4`, `HLRB` identical across counties).
- **Annualized frequency is NOT one unit.** FEMA's own ArcGIS items document these units for v1.19 only:
  - *events/yr*: Winter Weather, Coastal Flooding, Hurricane, Tornado, Hail, Strong Wind
  - *event-days/yr*: Cold Wave, Heat Wave, Ice Storm, Riverine Flooding
- **Empirical support for different bases:** `EVNTS/AFREQ` (the implied record length) differs by hazard:
  - IFLD 28.0 yrs exactly
  - WNTW/CWAV 11–19
  - HAIL ≈ 38–39
  - TRND 43–138
  - HRCN 0–408 (Chicago has 0 events but AFREQ 0.0093)
  - `CFLD_EVNTS` is null everywhere

  So some frequencies are modelled or area-based, not counts per year (`results/afreq_basis_summary.json`). **Frequencies must never be summed or compared across hazards.** The v1.20 units for IFLD and CFLD are unverified.

## 5. Numerical results for the four example questions

Values are **building ALRB as % of county building value per year**, from NRI v1.20.0.

### A. Hub profiles (all hubs complete, 10/10 hazards resolved)

| Hub | Winter | Flood (IFLD+CFLD) | Hurricane | Severe storm | Heat | **Aggregate** | Rank | Dominant (share) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Houston (Harris) | 0.00050 | 0.12981 | 0.05103 | 0.00814 | 0.0000003 | **0.1895** | 1 | IFLD (68%) |
| Miami (Miami-Dade) | 0.00017 | 0.07999 | 0.08069 | 0.00286 | 0.0000001 | **0.1637** | 2 | HRCN (49%) |
| St. Louis (city) | 0.00053 | 0.12216 | 0.00002 | 0.01915 | 0.0000008 | **0.1419** | 3 | IFLD (86%) |
| Denver | 0.00017 | 0.06882 | N/A | 0.06655 | 0.0000002 | **0.1355** | 4 | IFLD (51%) |
| Dallas | 0.00070 | 0.07251 | 0.00014 | 0.04926 | 0.0000004 | **0.1226** | 5 | IFLD (59%) |
| Chicago (Cook) | 0.00027 | 0.10889 | 0.00001 | 0.01274 | 0.0000021 | **0.1219** | 6 | IFLD (89%) |
| Minneapolis (Hennepin) | 0.00026 | 0.06304 | N/A | 0.02605 | 0.0000003 | **0.0894** | 7 | IFLD (71%) |
| Detroit (Wayne) | 0.00072 | 0.06644 | 0.00003 | 0.00772 | 0.0000002 | **0.0749** | 8 | IFLD (89%) |

- **N/A (FEMA "Not Applicable", null in the API):**
  - CFLD: Minneapolis, St. Louis, Denver, Dallas
  - HRCN: Denver, Minneapolis
  - ISTM: Miami

  These are counted as 0 in the aggregates. Miami `WNTW` is a real 0 ("No Expected Annual Losses").
- There are no ties at full precision.
- Per-hazard values are in `results/fema_hub_profiles.json`. The 10 selected hazards cover 96.9–99.7% of each hub's all-hazard building EAL, except **St. Louis, where they cover 76%** because earthquake EAL is $33.2M/yr.
- **Diagnostic:** without IFLD the order changes substantially: Miami > Denver > Houston > Dallas > Minneapolis > St. Louis > Chicago > Detroit.

### B. Midwest winter ranking (WNTW + CWAV + ISTM)

| Rank | Hub | Winter ALRB %/yr | Ice storm share | Winter Weather freq (events/yr) | Cold Wave freq (event-days/yr) | Ice Storm freq (event-days/yr) | Winter EAL $/yr |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Detroit | 0.000721 | 82% | 10.21 | 2.68 | 1.88 | 2.57M |
| 2 | St. Louis | 0.000534 | 87% | 8.74 | 1.68 | 1.55 | 0.40M |
| 3 | Chicago | 0.000269 | 57% | 14.60 | 4.25 | 0.58 | 2.70M |
| 4 | Minneapolis | 0.000257 | 48% | **16.58** | **8.95** | 0.49 | 0.77M |

The ALRB ranking is driven by **ice storms**. Cold-wave building losses are effectively zero (≤ 0.000001%). Ranked by event frequency, the order is reversed: Minneapolis > Chicago > Detroit > St. Louis. Chicago and Minneapolis differ by only 0.000012 percentage points, which is well inside model uncertainty. **Do not present this ranking without the frequency context.**

### C. Miami-Dade vs Harris (Houston): hazards kept separate

| Hazard | Metric | Miami-Dade | Harris | Higher |
|---|---|---:|---:|---|
| Hurricane | ALRB %/yr | 0.0807 | 0.0510 | Miami (1.58×) |
| | Building EAL $/yr | 289.5M | 428.0M | Harris (larger building stock) |
| | Exposure (share of county) | $358.7B (100%) | $838.7B (100%) | |
| | Frequency (events/yr) | 0.305 | 0.184 | Miami |
| Inland flooding | ALRB %/yr | 0.0749 | 0.1296 | Harris (1.73×) |
| | Building EAL $/yr | 268.7M | 1,086.7M | Harris |
| | Frequency (event-days/yr, v1.19 unit, unverified for v1.20) | 4.0 | 5.14 | Harris |
| Coastal flooding | ALRB %/yr | 0.00508 | 0.00026 | Miami (19.8×) |
| | Exposure (share of county) | $181.1B (50.5%) | $197.9B (23.6%) | |
| | Frequency (events/yr, v1.19 unit, unverified for v1.20) | 2.25 | 3.76 | Harris, yet lower loss |

`HLRB` is identical for the two counties for both hurricane (0.002783) and coastal flooding (0.003426). The loss ratios are regional parameters, not county or facility vulnerability. The relative answer (rate vs dollars) depends on which question is asked. Both should be shown.

### D. Dallas

**Rank 5 of 8 overall** (0.1226%/yr). The all-18-hazard ALR national percentile is 29.5, which is *below* the national median.

| Driver | ALRB %/yr | Share | Rank among 8 | National ALR percentile |
|---|---:|---:|---:|---:|
| Inland flooding | 0.0725 | 59% | 5 | 38.6 |
| **Hail** | 0.0292 | 24% | 2 | **98.3** |
| **Tornado** | 0.0197 | 16% | **1** | **97.9** |
| Ice storm | 0.00058 | 0.5% | 2 | 38.8 |

The data does **not** support "Dallas is a high-risk hub overall." It **does** support "Dallas has nationally extreme severe-convective-storm (hail and tornado) building-loss rates." FEMA's own `_EALR` rating calls Dallas "Very High" for 7 hazards, including Heat Wave with an ALR percentile of 5.1. That is because the ratings scale with absolute dollars, and a large county gets high ratings (§6).

### Denver 2025 snowfall (ERA5, America/Denver, 2025-01-01..2025-12-31)

| Check | ERA5 (primary) | best_match (default) | NOAA station DIA (USW00003017) |
|---|---:|---:|---:|
| Expected days / returned / unique / duplicates | 365 / 365 / 365 / 0 | 365 / 365 / 365 / 0 | 365 / 365 / 365 / 0 |
| Valid / missing | 365 / 0 | 365 / 0 | 364 / 1 (2025-05-21) |
| Days with snowfall > 0 | **34** | 43 | 26 (+19 "trace" days recorded as 0) |
| Days without snowfall | 331 | 322 | 338 |
| % of valid days | **9.32%** | 11.78% | 7.14% (full-year bounds 7.12–7.40%) |
| Coverage | 100% | 100% | 99.73% |
| Total snowfall | **58.52 cm** | 57.54 cm | 75.5 cm |
| Max day | 7.77 cm | 7.21 cm | 10.9 cm |

- The ERA5 date and value arrays are aligned, and the date sequence equals the expected calendar sequence exactly. Because coverage is 100%, the ERA5 bounds collapse to 9.32%.
- **Modelled vs significant snowfall:** the smallest ERA5 positive value is 0.07 cm. Of the 34 ERA5 days, 20 are ≥ 1 cm and 6 are ≥ 2.54 cm (1 inch); 0 are ≥ 15 cm. These bins are descriptive, not proposed thresholds.
- ERA5 and the station agree on 21 snow days; 13 are ERA5-only and 5 are station-only. The model grid cell (39.75, −105.0, 1,599 m) is not the airport, ~30 km away.
- **Answer:** "about 9% of days in 2025 had *modelled* snowfall at the Denver grid cell (34/365)". This should not be phrased as a measured or disruptive-snow fact.

### 8-hub weather context 2025 (ERA5; descriptive only, not part of any score)

| Hub | Snow days | Snow cm | Tmin<0 °C days | Precip mm | Max daily gust km/h |
|---|---:|---:|---:|---:|---:|
| Chicago | 45 | 68.7 | 104 | 881 | 85.3 |
| Minneapolis | 52 | 79.2 | 134 | 839 | 73.4 |
| Detroit | 48 | 71.8 | 113 | 815 | 81.4 |
| St. Louis | 19 | 50.4 | 82 | 1,088 | 86.4 |
| Denver | 34 | 58.5 | 110 | 500 | 63.0 |
| Dallas | 2 | 11.1 | 29 | 1,008 | 82.8 |
| Houston | 2 | 8.1 | 13 | 1,305 | 72.4 |
| Miami | 0 | 0.0 | 0 | 1,248 | 58.3 |

All 8 × 7 variables × 365 days were returned with 0 nulls.

## 6. Risk methodology validation

- **ALRB definition: confirmed.** Reported `_ALRB` is identical to `EALB/BUILDVALUE` in 73/73 pairs, with max relative difference 0.0. It is *not* `EALB/EXPB`, which is up to 24.8× larger than the reported value (Detroit coastal flooding), where `EXPB` is only 4–50% of `BUILDVALUE`. The denominator is constant across hazards within a county, so per-hazard ALRBs are directly additive. Their sum over all 17 building hazards equals `EAL_VALB/BUILDVALUE` exactly. This was verified against data; the v1.20 technical documentation was unreachable.
- **FEMA composite `ALR_VALB` should not be used.** It equals 1.1225582 × `EAL_VALB/BUILDVALUE` for all 8 hubs, a constant undocumented factor. Our sum is reproducible; FEMA's composite rate is not.
- **Is summation defensible?** Mostly, yes, as a *prioritization index*. Expected values add regardless of correlation (linearity of expectation), and FEMA itself builds composite EAL by summation. Correlation between hazards (for example hurricane wind and coastal surge in the same storm, or the winter hazards in the same system) affects tail and variance, not the expected-value sum. **The real risk is double counting**, if one historical loss is attributed to two hazards, for example hurricane rainfall flooding (Harvey) in both HRCN and IFLD loss histories. The v1.20 attribution rules could not be checked (docs unreachable), so this remains **unverified**.
- **Weaknesses of the aggregate for this use case:**
  - (a) It is dominated by one hazard (IFLD) everywhere.
  - (b) Building damage ≠ logistics disruption. Winter, cold and heat contribute about 0 even though they drive real operational impact.
  - (c) Extreme single hazards are hidden: Dallas hail and tornado at the 98th percentile, and Denver hail at 0.0518%/yr (2nd-highest single non-flood value) still rank 4–5 overall.
  - (d) Community building value is not the company's asset value.
- **FEMA `_RISKS`, `_RISKR` and `_EALR` are not suitable for comparing hubs.** They are driven by absolute dollars (and, for RISK, by community social vulnerability and resilience). For example, Cook County winter-weather `RISKS = 100`, and Dallas heat-wave `EALR = "Very High"` with a rate percentile of 5.1. **`_ALR_NPCTL`** (national percentile of the hazard loss rate) is the scale-free companion metric to show extremes per hazard.
- **Category ranking** is defensible within a category because the denominator and units are the same. Frequencies may be shown but never summed across hazards.
- **Tie policy (implemented in the analysis):** descending at full float64 precision, ties broken by `hub_id` ascending and listed explicitly. There are no ties in the current data, but near-ties exist (Chicago vs Dallas aggregate: 0.1219 vs 0.1226; Chicago vs Minneapolis winter). Reporting at 2–3 significant digits would make these look tied.

## 7. Data quality and missing-data findings

FEMA semantics were **observed** nationally across 3,232 counties (`results/missing_data_assessment.json`). FEMA's text definitions were not retrievable.

| `_EALR` label | Numeric fields | Example | Treatment |
|---|---|---|---|
| Standard 5 ratings | populated; `ALRB` can be exactly 0 inside "Very Low" (WNTW, CWAV, IFLD) | — | value |
| **No Expected Annual Losses** | `ALRB = EALB = 0`, but `AFREQ` and `EXPB` can be > 0 (events occurred, no modelled loss) | Miami WNTW; 167 counties HRCN | **valid zero** |
| **Not Applicable** | **all null** (`ALRB`, `EALB`, `AFREQ`, `EXPB`, `RISKS`) | CFLD 2,644 counties; HRCN 747; ISTM 231 | 0 contribution, flagged (hazard is outside FEMA's modelled domain) |
| **Insufficient Data** | **all null** | TRND, HAIL, SWND 7 counties; HWAV 30 | **null, never 0**; exclude from fully comparable ranking |
| `_RISKR` "Insufficient Data" but `_EALR` valid | `ALRB` populated, `RISKS` null | 88 counties (e.g. IFLD, HRCN) | ALRB usable; RISK score missing |
| `_RISKR` "No Rating" | `RISKS = 0` | — | — |

- None of the 8 hubs has Insufficient Data. All profiles are complete, all records are version-consistent, and the per-hub queries are identical to the combined query.
- **Open-Meteo:** missing values are JSON `null`, observed in the trailing days within the ERA5 delay and in ERA5-Land snowfall. The docs do not describe this; it was observed only. Values are **modelled reanalysis grid-cell estimates** (0.25°, ~25 km, with grid elevation reported), not on-site measurements. The NOAA comparison shows a meaningful divergence: 34 vs 26 days, 58.5 vs 75.5 cm.
- **Daylight saving time:** Open-Meteo documents that DST is ignored within a request. Denver returned a fixed offset of −25200 s (MST) all year, so summer daily windows are shifted by 1 h.

**Uncertainty levels**

1. **Data:** NRI is county-level, built from national inputs with regional loss ratios. The ERA5 grid is not point-specific. The model choice changes the Denver result (34 vs 43 days).
2. **Model and method:** NRI EAL is a modelled expectation. Hazard frequency bases differ. Possible double counting between flood and hurricane. The undocumented `ALR_VALB` factor. The aggregate is IFLD-dominated.
3. **Business:** hubs are city-centre proxies. There is no facility construction, elevation, operations or financial data. **No output may be presented as a shutdown probability or as the company's expected loss.**

## 8. Performance observations

`results/api_performance.json`; single client, one network.

| Host | Requests | Median | p90 | Max | Notes |
|---|---:|---:|---:|---:|---|
| services.arcgis.com (FEMA) | 64 | 760 ms | 1,025 ms | 1,310 ms | ~90 kB per county with `outFields=*`; 67 kB for 8 hubs with selected fields in one call. `maxRecordCount` 2000; `cacheMaxAge` 30 s |
| archive-api.open-meteo.com | 16 | 419 ms | 442 ms | 866 ms | ~18 kB per hub-year with 7 variables |
| geocoding.geo.census.gov | 9 | 720 ms | 735 ms | 840 ms | — |
| tigerweb.geo.census.gov | 17 | 676 ms | 707 ms | 722 ms | — |

**Considerations for later phases (not implemented):**

- **FEMA:** NRI changes about once per release. Cache by `NRI_VER` and the layer's `dataLastEditDate`. The data is effectively static between releases, so a bundled snapshot plus a version check is safer than live calls per question. Treat any `error` key, empty `features`, or non-JSON (HTML 404) as a failure. Use POST for long queries. Timeouts of about 10 s are reasonable, with 1–2 retries on 5xx or network errors only.
- **Open-Meteo:** historical results older than about 5 days can be cached indefinitely, subject to later ERA5T→ERA5 revision, which was not verified here. The last ~5 days return `null`. Always pass `timezone` and `models` explicitly. Stay within the 600/min free-tier limit.

## 9. Limitations and risks

- The FEMA v1.20 technical documentation was **not retrieved** (TLS resets). Definitions rely on FEMA-owned ArcGIS metadata, v1.19 frequency documentation, and exact empirical verification.
- IFLD and CFLD v1.20 frequency units are unverified. "Inland" vs "Riverine" scope is unverified. The `ALR_VALB` factor is unexplained.
- NRI building value is the **whole community's** building stock, not the company's facility.
- NRI ratings are relative to all US counties. "Not Applicable" means outside FEMA's modelled domain, not a proven zero physical hazard.
- **Open-Meteo licensing:** the free API is **non-commercial only**. A production product for a logistics company needs a paid plan or another source. CC BY 4.0 attribution is required.
- **FEMA terms:** "planning purposes only", a mandatory citation statement, and no FEMA or DHS logos.
- **St. Louis:** the coordinate resolves to St. Louis city, which is small. Real logistics facilities are commonly in St. Louis County or Illinois.

## 10. Recommended changes

1. Keep **ALRB** as the primary metric. Label it "**building-loss-rate index** (% of county building value per year), FEMA NRI v1.20". Present it as a prioritization index, never as a forecast or as company loss.
2. Always show **per-hazard contributions** and the **dominant hazard's share** next to any aggregate. Add **`_ALR_NPCTL`** per hazard to show extremes. Do **not** use `_RISKS`, `_RISKR`, `_EALR` or composite `ALR_VALB` for hub comparison.
3. For winter (and heat) questions, show **frequency context per hazard, with units**, next to ALRB. Never sum frequencies across hazards.
4. Missing-data policy: "Not Applicable" → 0 with a visible flag. "Insufficient Data" → null and excluded from full ranking. "No Expected Annual Losses" → 0. Any null value whose label does not match → treat as an error.
5. Open-Meteo: `models=era5`, an explicit `timezone`, and the phrase "modelled snowfall". Report coverage with every statistic.
6. Store FIPS as 5-character strings. Pin and cite `NRI_VER`.

## 11. Decisions requiring owner approval

1. **Aggregate metric:** approve summed 10-hazard ALRB as the prioritization index, *given* that IFLD drives 51–89% of it, or choose category-first presentation as the default.
2. **Winter answer framing:** ALRB ranks Detroit first and Minneapolis last. Approve showing FEMA frequency context alongside, or approve answering winter questions primarily with frequency (no aggregation across hazards).
3. **Not Applicable as 0:** approve this contribution policy.
4. **St. Louis hub:** city (29510) as proposed, or St. Louis County (29189)?
5. **Open-Meteo licensing:** accept the free non-commercial tier for the assignment demo only, and record that production needs a commercial plan.
6. **Supplementary NOAA source:** approve or reject using NOAA GHCN-Daily as a measured cross-check. It is not yet part of the product scope.
7. **FEMA documentation gap:** accept the empirical verification, or require retrieval of the v1.20 Technical Documentation (from another network) before methodology sign-off.

## Acceptance gates

| Gate | Result | Evidence |
|---|---|---|
| G1 FEMA live API connectivity | **PASS** | 64 requests: 54 HTTP 200 (including deliberate error-object tests), 10 × 404 from long GET URLs, all fixed with POST; `evidence/request_log.jsonl` |
| G2 All 8 FEMA hub records retrieved and verified | **PASS** | 8/8 single records, no `error`, FIPS unique, version consistent; `missing_data_assessment.json` → `fema_per_hub_query_checks` |
| G3 Geographic mappings verified | **PASS** | Census Geocoder + TIGERweb 8/8, no mismatches; timezone via coordinate lookup + IANA check (caveat §3) |
| G4 Hazard fields, units, dataset version | **INCONCLUSIVE** | Fields, version and ALRB/EAL units validated. **v1.20 AFREQ units documented only for v1.19; IFLD/CFLD unverified** |
| G5 ALRB methodology verified | **PASS** | 73/73 exact; `alrb_verification.csv`. The doc-side definition was not retrievable; composite `ALR_VALB` anomaly documented |
| G6 Aggregate methodology evaluated and limits documented | **PASS** | §6; `aggregate_rankings.json` |
| G7 Open-Meteo connectivity | **PASS** | 13 × 200, 3 expected 400s |
| G8 Denver 2025 snowfall independently verified | **PASS** | 34/365 = 9.32%, 100% coverage; model and station sensitivity shown |
| G9 Historical weather across 8 hubs | **PASS** | 8 × 7 × 365, 0 nulls |
| G10 Missing-data semantics investigated | **PASS** | Observed national semantics + Open-Meteo nulls (§7) |
| G11 Four example questions supported | **PASS** | §5 A–D and Denver, each with its limitations |
| G12 Evidence and reproducible calculations preserved | **PASS** | `evidence/`, `scripts/`, offline `04_analyze.py` |
