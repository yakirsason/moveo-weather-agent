# Phase 1 feasibility report: Weather Risk Intelligence Agent

**Status: research closed out (2026-12-02).** The owner approved decisions D1–D14; see [docs/decisions.md](../../docs/decisions.md). This revision includes the closeout check against FEMA's v1.20 Technical Documentation. All corrections are listed in §0.

- Live requests were made on 2026-12-02 between 09:38 and 10:18 UTC. FEMA access was 09:39:45–10:18:09 UTC.
- The scripts use the Python standard library only. Every number can be regenerated offline from `evidence/` with `scripts/04_analyze.py` and `scripts/05_tables.py`.
- Full tables: [results/tables.md](results/tables.md). FEMA documentation evidence: [evidence/docs/fema_v1.20_techdoc_findings.md](evidence/docs/fema_v1.20_techdoc_findings.md).

**Required FEMA attribution.** This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s).
- Dataset: National Risk Index Counties, version December 2025 (1.20.0).
- Endpoint: `https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0`.
- Accessed 2026-12-02, 09:39–10:18 UTC.

Weather data by Open-Meteo.com (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change Service.

## 0. Closeout changes (versus the first version of this report)

| # | Change | Evidence |
|---|---|---|
| C1 | **FEMA v1.20 Technical Documentation obtained.** It was fetched through the owner's browser with approval; scripted access gets HTTP 403. Units, the ALRB definition, `ALR_NPCTL` and the peril mapping are now checked against it. | `evidence/docs/fema_national-risk-index_technical-documentation_v1.20.pdf` (SHA-256 `dab49d31…e1e0`) |
| C2 | **Correction: Winter Weather frequency is in event-days/yr, not events/yr.** The v1.19 ArcGIS item was wrong for v1.20. All units are now cited from the v1.20 document. | Tech Doc Table 5 (PDF p.52), p.398 |
| C3 | **Correction: `_ALR_NPCTL` is not a building-only percentile.** It is an EAL-weighted blend of building, population and agriculture rate percentiles. The earlier recommendation to use it as a building companion metric is **withdrawn**. | Tech Doc Eq. 17–19 (PDF pp.89–90) |
| C4 | **New: building-only national percentile.** Computed by us from FEMA's published per-county ALRB (3,232 counties) and labelled as ours. | `scripts/02c_fema_national_alrb.py`, `results/national_building_percentile_basis.json` |
| C5 | **Correction to the Dallas answer.** Dallas's 10-hazard building index sits at the **53.3rd** national percentile. The earlier claim "below the national median (29.5)" used FEMA's all-hazard, all-consequence blend and was misleading. Dallas tornado's building-only percentile is **85.6** (not 97.9); hail is **97.2**. | §5 D |
| C6 | **National all-hazard percentiles are now separated from our 10-hazard building index** everywhere in the report and tables. | §5, §6 |
| C7 | **Rounding fix.** Tables use 3 significant figures, so small positive values (e.g. Chicago Cold Wave 2.77e-07 %/yr) are no longer shown as `0.00000`. Real zeros and N/A are shown distinctly. | `results/tables.md` |
| C8 | **Tie policy changed** to equal ranks for equal values (competition ranking 1,2,2,4) with a stable display order. | `scripts/04_analyze.py:rank` |
| C9 | **Hurricane/flood attribution partly documented** (peril mapping). Overlap is not ruled out. | Tech Doc Table 8 (PDF p.66) |
| C10 | **Full FEMA attribution added**: statement, endpoint, version and access time. | above |

Raw evidence from the first pass is unchanged. The closeout added these files:
- the Technical Documentation PDF and its text extract
- `fema_v1.20_techdoc_findings.md`
- `evidence/fema/national_alrb_page{0,1}.json`
- new lines in `request_log.jsonl`

## 1. Executive summary

**Verdict: PASS. All 12 gates pass. The documentation limitations that remain are recorded under D14 and do not block the next phase.**

1. **ALRB is verified in both the documentation and the data.** FEMA Eq. 15 defines ALRB as hazard EAL ÷ *full community* building value. Reported `_ALRB` equals `_EALB / BUILDVALUE` bit-for-bit in 73/73 hub×hazard pairs. It is a decimal fraction per year. FEMA's composite `EAL_VALB` is exactly the sum of the 17 hazard EALBs.
2. **The 10-hazard aggregate is a building-loss prioritization index.** It is not a probability of logistics disruption, a shutdown probability, or a forecast of the company's losses.
3. **Inland Flooding dominates the index.** It is the dominant hazard in 7 of 8 hubs (51–89% of the index); Miami is the exception, with Hurricane dominant.
4. **Winter and heat contribute almost nothing in building-loss terms.** On ALRB, Minneapolis ranks last of the Midwest hubs for winter, but it has the most winter event-days (16.6 Winter Weather and 8.9 Cold Wave event-days per year). This is why D8 keeps Physical Asset Risk and Disruption Exposure separate.
5. **Dallas ranks 5th of 8.** It is slightly above the national median on the building index (53.3rd percentile). It has nationally high hail (97.2) and tornado (85.6) building-loss rates and is 1st of the 8 hubs for tornado.
6. **Remaining gaps:**
   - (a) Composite `ALR_VALB` = 1.1226 × the documented Eq. 16 value, unexplained.
   - (b) Double counting of the same storm's damage across hazard models (Hurricane / Coastal / Inland flooding) is not ruled out.
   - (c) Two internal inconsistencies in the FEMA documentation (Cold Wave measure label, Coastal Flooding occurrence basis).
   - (d) `hazards.fema.gov` is still unreachable from this network.
   - (e) Open-Meteo's free tier is non-commercial only (D12).

## 2. API feasibility results

| Source | Endpoint | Auth | Result |
|---|---|---|---|
| FEMA NRI Counties | `services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0/query` | None | Current endpoint: FEMA-owned view `NRI_Counties_Prod`, 467 fields, "December 2025 (1.20.0)". 8/8 hubs returned 1 record each. The national pull returned 3,232/3,232 counties in 2 pages (`maxRecordCount` 2000). |
| Open-Meteo archive | `archive-api.open-meteo.com/v1/archive` | None (free tier) | `models=era5` was honoured (exact 0.25° grid cell). 365/365 days, 0 nulls, 7 variables × 8 hubs. |
| Census Geocoder / TIGERweb | `geographies/coordinates`; `tigerWMS_Current` layers 60, 62 | None | 8/8 county, region and division resolved. |
| FEMA documentation | fema.gov Technical Documentation PDF | — | HTTP 403 to scripts; **retrieved through the browser** (C1). `hazards.fema.gov` resets TLS connections. |

**HTTP 200 does not mean success (observed):**
- An unknown FIPS, or a FIPS without its leading zero (`'8031'`), returns 200 with `features: []`.
- An unknown field, malformed `where`, bad layer or `countDistinct` returns 200 with `{"error":{...}}`.
- A GET URL of ≥2,248 characters returns an HTML IIS 404 (2,087 characters worked). POST works.
- An ocean point sent to the Census Geocoder returns 200 with `Counties: []`.
- Open-Meteo returns 400 `{"error":true,"reason":...}` for a bad variable, model or date order.
- An Open-Meteo request with no `timezone` silently uses **GMT**.
- The last ~5 ERA5 days come back as `null`.
- `era5_land` snowfall is 365/365 `null`.

## 3. Verified geographic mappings

All 8 proposed FIPS codes are correct. Registry: `results/hub_registry.json`.

| Hub | County | FIPS | Region / Division | IANA tz |
|---|---|---|---|---|
| Chicago | Cook County | `17031` | Midwest / East North Central | America/Chicago |
| Minneapolis | Hennepin County | `27053` | Midwest / West North Central | America/Chicago |
| Detroit | Wayne County | `26163` | Midwest / East North Central | America/Detroit |
| St. Louis | **St. Louis city** (independent city, LSAD 25; D11) | `29510` | Midwest / West North Central | America/Chicago |
| Denver | Denver County | `08031` | West / Mountain | America/Denver |
| Dallas | Dallas County | `48113` | South / West South Central | America/Chicago |
| Houston | Harris County | `48201` | South / West South Central | America/Chicago |
| Miami | Miami-Dade County | `12086` | South / South Atlantic | America/New_York |

- **St. Louis:** St. Louis County (`29189`, building value $263.9B) is a separate record from the city ($74.3B).
- **Timezones** come from Open-Meteo `timezone=auto`, with each identifier checked against IANA `zone1970.tab`. Future hubs near a zone boundary need a boundary-based check.
- **FIPS codes** are 5-character strings throughout.

## 4. Dataset versions and field definitions

- **Version:** all 3,232 records have `NRI_VER = "December 2025"`. `dataLastEditDate` is 2025-12-16. `schemaLastEditDate` is 2026-11-02, so watch for schema changes. The Technical Documentation is dated December 2025, v1.20.
- **`STCOFIPS`:** 3,232 distinct values, 0 duplicates.
- **Fields:** all 10 prefixes exist. `IFLD` is "Inland Flooding", which replaces the v1.19 "Riverine Flooding". The fields used are `_ALRB`, `_EALB`, `_EXPB`, `_AFREQ`, `_EVNTS`, `_HLRB` (double) and `_EALR`, `_RISKR` (string). `_EALR` is needed to tell N/A, Insufficient Data and real zero apart (§7).
- **Units:**
  - `BUILDVALUE`, `_EALB`, `_EXPB`: USD. Building value comes from Hazus 6.0 / 2020 Census, inflation-adjusted to December 2024 (Tech Doc p.57).
  - `_ALRB`: decimal fraction per year (Tech Doc §5.6.3).
  - `_RISKS`, `_ALR_NPCTL`: 0–100. See §6 for what `_ALR_NPCTL` actually measures.
- **Annualized frequency** units are **verified against v1.20** (Table 5 + hazard-section equations + Appendix B):

| Hazard | Unit | Period of record | Note |
|---|---|---|---|
| Winter Weather | **event-days/yr** | 2005–2024 | v1.19 item said events/yr (C2) |
| Cold Wave | event-days/yr | 2005–2024 | Table 5 labels the measure "Annualized probability", which conflicts with the hazard section and with values >1 (doc inconsistency) |
| Ice Storm | event-days/yr | 1946–2014 | — |
| Inland Flooding | event-days/yr (county) | 1996–2023 | Matches observed `EVNTS/AFREQ` = 28.0 years exactly |
| Coastal Flooding | modelled events/yr | n/a (modelled) | Sum of sub-type frequencies: SFHA 0.01 / 0.002 + NOAA high-tide flooding (up to 7.5/yr). Occurrence basis is "No event count" in Table 5 but "Distinct events" in Appendix B |
| Hurricane | events/yr | Atlantic 1851–2024 | 49-km fishnet, area-weighted (Chicago: `EVNTS` 0, `AFREQ` 0.0093) |
| Tornado | events/yr | 1986–2023 | Area-weighted, by sub-type |
| Hail | events/yr | 1986–2023 | Matches observed `EVNTS/AFREQ` ≈ 38–39.5 |
| Strong Wind | events/yr | 1986–2023 | — |
| Heat Wave | event-days/yr | 2005–2024 | — |

Frequencies mix events, event-days and modelled sums over different periods, so **they are never summed or compared across hazards**.

## 5. Results for the four example questions

Rates are **building ALRB in % of county building value per year**, shown to 3 significant figures (NRI v1.20.0).
- "**Index**" = the sum of the 10 selected hazards. Not Applicable counts as 0 and is flagged (D10).
- "**Bldg nat. pct**" = our building-only national percentile: the % of comparable US counties with a strictly lower value. Comparable means the hazard is applicable for that county; for the index, it means no Insufficient Data. This is **not** a FEMA field.

### A. Hub profiles and overall ranking (all 8 hubs complete; no ties)

| Rank | Hub | Winter | Flood | Hurricane | Severe storm | Heat | **Index** | Bldg nat. pct (of 3,195) | Dominant (share) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | Houston (Harris) | 0.000501 | 0.130 | 0.0510 | 0.00814 | 2.79e-07 | **0.189** | 84.4 | IFLD (68%) |
| 2 | Miami (Miami-Dade) | 0.000173 | 0.0800 | 0.0807 | 0.00286 | 1.15e-07 | **0.164** | 77.2 | HRCN (49%) |
| 3 | St. Louis (city) | 0.000534 | 0.122 | 1.77e-05 | 0.0191 | 7.45e-07 | **0.142** | 67.2 | IFLD (86%) |
| 4 | Denver | 0.000173 | 0.0688 | N/A | 0.0665 | 1.92e-07 | **0.136** | 63.4 | IFLD (51%) |
| 5 | Dallas | 0.000695 | 0.0725 | 0.000144 | 0.0493 | 3.62e-07 | **0.123** | 53.3 | IFLD (59%) |
| 6 | Chicago (Cook) | 0.000269 | 0.109 | 5.63e-06 | 0.0127 | 2.10e-06 | **0.122** | 52.7 | IFLD (89%) |
| 7 | Minneapolis (Hennepin) | 0.000257 | 0.0630 | N/A | 0.0261 | 3.31e-07 | **0.0894** | 21.3 | IFLD (71%) |
| 8 | Detroit (Wayne) | 0.000721 | 0.0664 | 3.29e-05 | 0.00772 | 2.14e-07 | **0.0749** | 9.1 | IFLD (89%) |

- **N/A** means FEMA "Not Applicable":
  - CFLD: Minneapolis, St. Louis, Denver, Dallas
  - HRCN: Denver, Minneapolis
  - ISTM: Miami

  Miami WNTW is a real **0** ("No Expected Annual Losses").
- Per-hazard values are in `results/tables.md` and `results/fema_hub_profiles.json`.
- The 10 hazards cover 96.9–99.7% of each hub's all-hazard building EAL. St. Louis is the exception at 76%, because earthquake is excluded.
- **Near-ties:** Dallas vs Chicago (0.1226 vs 0.1219) is a difference well inside model uncertainty.
- **Diagnostic:** with IFLD excluded, the order is Miami > Denver > Houston > Dallas > Minneapolis > St. Louis > Chicago > Detroit.

### B. Midwest winter (WNTW + CWAV + ISTM)

| Rank | Hub | Winter ALRB %/yr | Ice-storm share | WNTW event-days/yr | CWAV event-days/yr | ISTM event-days/yr | Winter building EAL $/yr |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Detroit | 0.000721 | 82% | 10.2 | 2.68 | 1.88 | 2.57M |
| 2 | St. Louis | 0.000534 | 87% | 8.74 | 1.68 | 1.55 | 0.40M |
| 3 | Chicago | 0.000269 | 57% | 14.6 | 4.25 | 0.58 | 2.70M |
| 4 | Minneapolis | 0.000257 | 48% | **16.6** | **8.95** | 0.49 | 0.77M |

- **Ice storms drive the ALRB ranking.** Cold-wave building ALRB is 2.2e-07 to 1.2e-06 %/yr, at most 0.5% of each hub's winter total.
- **Ranked by event-days, the order reverses** (Minneapolis > Chicago > Detroit > St. Louis). This is context only: the three frequencies are never summed, and each has its own record period.
- **Chicago vs Minneapolis** differ by 0.000012 percentage points, which is not meaningful.
- **Winter's share of each hub's index** is 0.2–1.0%.

### C. Miami-Dade vs Harris (Houston): hazards kept separate

| Hazard | Metric | Miami-Dade | Harris |
|---|---|---:|---:|
| Hurricane | ALRB %/yr | **0.0807** | 0.0510 |
| | Building EAL $/yr | 289.5M | **428.0M** |
| | Frequency (events/yr) | 0.305 | 0.184 |
| | Bldg nat. pct (among 2,485 applicable counties) | 89.9 | 87.2 |
| Inland flooding | ALRB %/yr | 0.0749 | **0.130** |
| | Building EAL $/yr | 268.7M | **1,086.7M** |
| | Frequency (event-days/yr) | 4.00 | 5.14 |
| | Bldg nat. pct (of 3,232) | 42.1 | 85.5 |
| Coastal flooding | ALRB %/yr | **0.00508** | 0.000257 |
| | Exposure (share of county value) | 50.5% | 23.6% |
| | Frequency (modelled events/yr) | 2.25 | 3.76 |
| | Bldg nat. pct (among 588 applicable counties) | 77.5 | 48.5 |

- Miami is higher on rate for hurricane (1.58×) and coastal flooding (19.8×).
- Harris is higher on rate for inland flooding (1.73×), and on dollars for both hurricane and inland flooding, because it has more buildings.
- `HLRB` is identical for both counties (HRCN 0.002783, CFLD 0.003426). These are regional loss parameters, not facility vulnerability.
- **Do not add these three hazards and present the sum as "hurricane risk".** Storm-surge losses feed the Hurricane loss ratio, while Coastal Flooding exposure is built from surge zones (§6).

### D. Dallas

| Hazard | ALRB %/yr | Share of Dallas index | Rank among 8 | Bldg nat. pct (ours) | FEMA `_ALR_NPCTL` (blend, reference only) |
|---|---:|---:|---:|---:|---:|
| Inland flooding | 0.0725 | 59% | 5 | 38.8 | 38.6 |
| **Hail** | 0.0292 | 24% | 2 | **97.2** | 98.3 |
| **Tornado** | 0.0197 | 16% | **1** | **85.6** | 97.9 |
| Ice storm | 0.000578 | 0.5% | 2 | 45.8 | 38.8 |

- **Index:** 0.123 %/yr, **rank 5 of 8**, building-only national percentile **53.3**.
- **FEMA's composite `ALR_NPCTL` of 29.5 covers all 18 hazards and all consequence types**, so it is not comparable to our index (C5).
- **Answer:** the data does not support "Dallas is the highest-risk hub". It does support "Dallas has nationally high severe-convective-storm (hail, tornado) building-loss rates and the highest tornado rate of the 8 hubs."
- FEMA's `_EALR` ratings label Dallas "Very High" for 7 hazards, because those ratings scale with absolute dollars and Dallas County is large (§6).

### Denver 2025 snowfall (ERA5, America/Denver, 2025-01-01..2025-12-31)

| Check | ERA5 (primary, D6) | best_match | NOAA station DIA (supplementary, D13) |
|---|---:|---:|---:|
| Expected / returned / unique days / duplicates | 365 / 365 / 365 / 0 | 365 / 365 / 365 / 0 | 365 / 365 / 365 / 0 |
| Valid / missing | 365 / 0 | 365 / 0 | 364 / 1 (2025-05-21) |
| Days with snowfall > 0 | **34** | 43 | 26 (+19 trace days recorded as 0) |
| % of valid days | **9.32%** (bounds 9.32–9.32) | 11.78% | 7.14% (full-year bounds 7.12–7.40%) |
| Total / max day | **58.52 cm** / 7.77 cm | 57.54 / 7.21 cm | 75.5 / 10.9 cm |

- The smallest positive ERA5 value is 0.07 cm. Of the 34 ERA5 snow days, 20 are ≥1 cm and 6 are ≥2.54 cm. These are descriptive bins, not thresholds.
- ERA5 and the station agree on 21 snow days.
- **Answer:** "34 of 365 days (9.32%) in 2025 had *modelled* snowfall at the Denver ERA5 grid cell (39.75, −105.0, 1,599 m)." This is not a count of measured or operationally significant snow days.

### 8-hub weather context, 2025 (ERA5; descriptive only, not part of any score)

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

All 8 hubs × 7 variables × 365 days were returned with 0 nulls.

## 6. Risk methodology validation

- **ALRB definition:** confirmed by FEMA Eq. 15 and by the data (73/73 exact). It is *not* `EALB/EXPB`, which is up to 24.8× larger for Detroit coastal flooding, where `EXPB` is 4% of county value. The denominator is the same across hazards, so hazard ALRBs add. Their sum over all 17 building hazards equals `EAL_VALB/BUILDVALUE` exactly.
- **Composite `ALR_VALB`: do not use.** Eq. 16 says it should equal `EAL_VALB/BUILDVALUE`, but the published field is 1.1225582× that for all 8 hubs. The difference is unexplained, so our own sum is used instead.
- **What the aggregate means:** a *building-loss prioritization index*, i.e. FEMA-modelled expected annual building damage in the county per dollar of county building value. It is **not** a probability of logistics disruption, a shutdown probability, or the company's expected loss.
- **Summing is defensible as an expectation:** expected values add regardless of correlation between hazards, which affects only variance and tails. FEMA's composite EAL is itself a sum.
- **The real risk is double counting.** FEMA maps each SHELDUS peril to exactly one hazard (Tech Doc Table 8). However, storm-surge losses inform the Hurricane loss ratio, while Coastal Flooding exposure uses SLOSH surge zones. Hurricane rain recorded under a flood peril feeds Inland Flooding while the same storm's wind feeds Hurricane. FEMA does not state whether summed EALs double count, so the limitation stays (D4).
- **Weaknesses of the index:**
  - Inland Flooding dominates it.
  - Building damage is not disruption: winter, cold and heat add about 0 (D8).
  - Extreme single hazards are hidden in the sum, e.g. Denver hail at the 99.3rd building-only percentile and Dallas hail at the 97.2nd. The dominant hazard and per-hazard ranks must always be shown.
- **Percentiles: three different things.**
  - Our building-only percentile is computed among comparable counties (applicable for that hazard; complete across the 10 for the index).
  - FEMA `_ALR_NPCTL` per hazard is a blend of building, population and agriculture percentiles, computed among applicable counties (Eq. 17–19). For example, Dallas Cold Wave is 73.4 on building only but 21.0 in FEMA's blend.
  - FEMA composite `ALR_NPCTL` covers all 18 hazards and all consequences.

  Only the first is comparable to our index.
- **`_RISKS`, `_RISKR`, `_EALR`:** these scale with absolute dollars, and RISK also includes social vulnerability and resilience. Do not use them to compare hubs.
- **Category ranking** is valid, because each category shares one denominator and one unit.
- **Tie policy:** values are compared at full float64 precision. Equal values get **equal ranks** (1,2,2,4), and the display order is stable by `hub_id`. There are no exact ties in the current data. Near-ties should be described as such.

## 7. Data quality and missing-data findings

FEMA semantics were observed across all 3,232 counties (`results/missing_data_assessment.json`):

| `_EALR` label | Numeric fields | Example | Treatment (D10) |
|---|---|---|---|
| 5 standard ratings | populated; ALRB can be exactly 0 | — | value |
| No Expected Annual Losses | ALRB = EALB = 0; AFREQ and EXPB can be > 0 | Miami WNTW; 167 counties HRCN | valid 0 |
| Not Applicable | all null | CFLD 2,644; HRCN 747; ISTM 231 counties | 0 in the index only; flagged; excluded from percentile sets |
| Insufficient Data | all null | TRND/HAIL/SWND 7; HWAV 30 | null, never 0; excluded from complete rankings |
| `_RISKR` "Insufficient Data" with valid `_EALR` | ALRB present, RISKS null | 88 counties | ALRB usable |

- None of the 8 hubs has Insufficient Data.
- **Open-Meteo** uses `null` for missing values. This was observed only; the docs don't describe it. Its data are modelled reanalysis (0.25°), not on-site measurements.
- **Daylight saving time:** Open-Meteo ignores DST within a request. Denver returned a fixed offset of −25,200 s all year.

**Uncertainty**
1. **Data:** county-level, national inputs; regional loss ratios; SHELDUS losses are "a baseline lower bound" (Tech Doc p.63). The ERA5 grid is not a point.
2. **Model and method:** modelled expectations; mixed frequency bases; possible cross-hazard overlap; the `ALR_VALB` anomaly; an index dominated by flooding.
3. **Business:** hubs are proxy points, with no facility, operations or financial data. Nothing may be presented as a shutdown probability or as company loss.

## 8. Performance observations

| Host | Requests | Median | p90 | Max |
|---|---:|---:|---:|---:|
| services.arcgis.com (FEMA) | 66 | 0.78 s | 1.05 s | 2.0 s (national page, 1.4 MB) |
| archive-api.open-meteo.com | 16 | 0.42 s | 0.44 s | 0.87 s |
| geocoding.geo.census.gov | 10 | 0.72 s | 0.84 s | 1.16 s (docs page) |
| tigerweb.geo.census.gov | 17 | 0.68 s | 0.71 s | 0.72 s |

- FEMA NRI data is static between releases. Cache it by `NRI_VER` and `dataLastEditDate`, and re-check periodically.
- Treat any `error` key, an empty `features` list, or a non-JSON response as a failure. Use POST for long queries and paginate past 2,000 records.
- Historical Open-Meteo data older than about 5 days can be cached. Always pass `models` and `timezone`, and respect the free-tier limits.

## 9. Limitations and remaining evidence gaps (D14)

| Gap | Status |
|---|---|
| Composite `ALR_VALB` factor 1.1226 versus Eq. 16 | **Unresolved**; field not used |
| Cross-hazard double counting (hurricane / coastal / inland flooding) | **Partly documented** (one-to-one peril mapping); overlap at the model level not ruled out |
| Cold Wave measure labelled "Annualized probability" in Table 5 | Inconsistent with the hazard section and the data; event-days/yr used |
| Coastal Flooding occurrence basis ("No event count" vs "Distinct events") | Inconsistent in the doc; unit "modelled events/yr" verified in §7.4 |
| `hazards.fema.gov` unreachable; fema.gov 403 to scripts | The Technical Documentation was obtained by browser; the web glossary was not reviewed |
| ERA5T→ERA5 revision of recent days; Open-Meteo null semantics | Not documented; observed behaviour only |
| Timezone via coordinate lookup | Adequate for the 8 hubs; boundary hubs need a polygon check |

Licensing and terms:
- **FEMA:** planning purposes only; the attribution above is required; no FEMA or DHS logos.
- **Open-Meteo:** non-commercial free tier, CC BY 4.0 (D12).

## 10. Recommendations (reflected in D1–D14)

1. ALRB and the 10-hazard index are labelled "building-loss prioritization index (% of county building value per year), FEMA NRI v1.20". Always show the dominant hazard, its share, and per-hazard values.
2. National context comes only from our documented building-only percentile, never from FEMA `_ALR_NPCTL`, `_RISKS`, `_EALR` or `ALR_VALB`.
3. Frequency appears only as per-hazard context with its v1.20 unit and period, and only in the Disruption Exposure dimension (D8). It is never summed across hazards.
4. Open-Meteo requests are always explicit: `models=era5`, a hub timezone, coverage reported, and results phrased as "modelled".
5. FIPS codes are 5-character strings. Cite `NRI_VER` and the access time with every answer.

## 11. Owner decisions

All approved on 2026-12-02. See [docs/decisions.md](../../docs/decisions.md) (D1–D14).

## 12. Acceptance gates (updated at closeout)

| Gate | Result | Evidence / change at closeout |
|---|---|---|
| G1 FEMA live API connectivity | **PASS** | 66 requests: 56 HTTP 200 (including deliberate error-object tests), 10 HTML 404s from long GET URLs, all fixed with POST |
| G2 All 8 FEMA hub records | **PASS** | 8/8, version-consistent, FIPS unique |
| G3 Geographic mappings | **PASS** | Census and TIGERweb 8/8, no mismatches; timezone caveat in §3 |
| G4 Hazard fields, units, version | **PASS** (was INCONCLUSIVE) | Frequency units now verified against the v1.20 Technical Documentation (Table 5, hazard equations, Appendix B). WNTW unit corrected. Two documentation inconsistencies recorded |
| G5 ALRB methodology | **PASS** | Data 73/73 exact **plus** FEMA Eq. 15. `ALR_VALB` anomaly recorded, field not used |
| G6 Aggregate methodology and limitations | **PASS** | Re-evaluated with the peril mapping. `ALR_NPCTL` misuse corrected (C3). Overlap limitation kept |
| G7 Open-Meteo connectivity | **PASS** | 13 × 200; 3 expected 400s |
| G8 Denver 2025 snowfall | **PASS** | 34/365 = 9.32%, 100% coverage |
| G9 8-hub historical weather | **PASS** | 8 × 7 × 365, 0 nulls |
| G10 Missing-data semantics | **PASS** | Observed nationally; FEMA applicability rule documented (Tech Doc §5.6.1) |
| G11 Four example questions | **PASS** | Dallas answer corrected (C5) |
| G12 Evidence and reproducibility | **PASS** | Raw evidence preserved; offline re-run verified at closeout |
