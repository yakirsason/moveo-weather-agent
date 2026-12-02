# FEMA NRI v1.20 Technical Documentation: focused verification (closeout, D14)

## Retrieval

| Item | Value |
|---|---|
| Document | "National Risk Index v1.20 Technical Document" (PDF metadata title). Author: FEMA. 467 pages. Cover "December 2025 - v1.20" |
| URL | https://www.fema.gov/sites/default/files/documents/fema_national-risk-index_technical-documentation.pdf |
| Server `Last-Modified` | Mon, 15 Dec 2025 16:47:45 GMT |
| Size | 15,200,888 bytes |
| SHA-256 | `dab49d31fd64078dc23c8d7fc6802e6d07b5195e0cb7b9a1d7550ddb46ade1e0` |
| Retrieved | 2026-12-02 ~10:10 UTC, through the owner's Chrome browser with owner approval. Scripted HTTP requests (curl/urllib) get **HTTP 403** from fema.gov |
| Raw file | `evidence/docs/fema_national-risk-index_technical-documentation_v1.20.pdf` (unmodified) |
| Text extraction | `evidence/docs/fema_v1.20_techdoc_extracted_text.txt` (poppler `pdftotext -layout`). This is derived, not authoritative: tables and equations are images or garbled in the text, so key pages were rendered and read visually |
| Timebox | 15 minutes (D14), ~10:09–10:19 UTC |

Page references are given as **PDF page** (printed page).

## 1. Annualized frequency units: verified for v1.20

Sources:
- Table 5 (PDF p.52, printed 5-4), "Hazard Occurrence Basis".
- The hazard-specific equation definitions.
- Appendix B hazard characteristics tables (period of record).

| Hazard | Occurrence basis | Unit in hazard-section equations | AF period of record (Appendix B) | Notes |
|---|---|---|---|---|
| Winter Weather (WNTW) | **Event-days** | "event-days per year" (p.398, p.405) | 2005–2024 (p.447) | **Differs from the v1.19 ArcGIS item, which said "events per year"** |
| Cold Wave (CWAV) | Event-days | "event-days per year" (pp.141–142) | 2005–2024 (p.424) | Table 5 labels the *measure* "Annualized probability", but the hazard section and the data (values >1, e.g. Hennepin 8.95) are event-days per year. This is an internal inconsistency in the document |
| Ice Storm (ISTM) | Event-days | "event-days per year" (pp.239–240) | 1946–2014 (p.433) | — |
| Inland Flooding (IFLD) | Event-days (county level) | "event-days per year" (p.256) | 1996–2023 (p.438) | 28 years. This matches the observed `EVNTS/AFREQ = 28.0` exactly |
| Coastal Flooding (CFLD) | Table 5: "No event count". Appendix B (p.422): "Distinct events" | "modeled frequency … in events, per year" (§7.4, PDF p.123, printed 7-6) | "Not applicable; modeled on each sub-type layer" | Sum of sub-type frequencies: SFHA 1% = 0.01, 0.2% = 0.002, plus NOAA High Tide Flooding classes with midpoints up to 7.5 events/yr (Table 23, p.124). That is why values exceed 1 (Miami 2.25, Harris 3.76). The occurrence basis is inconsistent between Table 5 and Appendix B |
| Hurricane (HRCN) | Distinct events | "events per year" (pp.221–223) | Atlantic 1851–2024, Pacific 1949–2024 (p.432) | Area-weighted over a 49-km fishnet, so a county can have `EVNTS = 0` and `AFREQ > 0` |
| Tornado (TRND) | Distinct events (by sub-type) | "events per year" (p.324) | 1986–2023 (p.442) | Scaled and area-weighted |
| Hail (HAIL) | Distinct events | "events per year" (pp.181–182) | 1986–2023 (p.428) | 38 years. This matches the observed `EVNTS/AFREQ ≈ 38–39.5` |
| Strong Wind (SWND) | Distinct events | "events per year" (pp.302–303) | 1986–2023 (p.440) | — |
| Heat Wave (HWAV) | Event-days | "event-days per year" (pp.200–201) | 2005–2024 (p.430) | — |

**Conclusion:** units are now verified from the v1.20 document. Frequencies mix events, event-days and modelled sub-type sums, over different periods of record. They must not be summed or compared across hazards.

## 2. ALRB definition: verified

- Equation 15 (PDF p.88, printed 5-40): *EAL Rate = EAL(hazard, consequence) / Full Community Exposure(consequence)*. The text notes that for hazards limited to susceptible areas, "the exposure value can be significantly smaller than the full community exposure". This confirms that the denominator is total community building value (`BUILDVALUE`), not `_EXPB`.
- §5.6.3 (PDF p.91, printed 5-43): rates are "expressed as decimals", e.g. "A building Expected Annual Loss Rate of 0.00013 is equivalent to an expectation of $1 out of every $7.7K of building value lost".
- Hazard sections state it directly, e.g. Avalanche: "Building Expected Annual Loss Rate is calculated by dividing the Avalanche Expected Annual Loss for building by the total building value of the community" (PDF p.116).
- Building value: "Hazus 6.0 … derived from the 2020 Census and then inflation adjusted to December 2024" (PDF p.57, printed 5-9).

## 3. `_ALR_NPCTL` definition: it is **not** building-only (correction to the Phase 1 report)

§5.6.1, Equations 17–19 (PDF pp.89–90, printed 5-41/5-42):

1. Per consequence type (building, population, agriculture), a national percentile of the EAL rate is computed (Eq. 17).
2. "Interim Total EAL Rate" = NPCTL_Bldg × EAL_Bldg/EAL_Total + NPCTL_Pop × EAL_Pop/EAL_Total + NPCTL_Ag × EAL_Ag/EAL_Total (Eq. 18), an **EAL-weighted average across all three consequence types**.
3. `EAL Rate NPCTL = National Percentile(Interim Total EAL Rate)` (Eq. 19).
4. Percentiles are computed only among communities "where a selected hazard type is applicable" (p.89).
5. "They are not provided for individual consequence types" (p.90). FEMA publishes **no building-only percentile**.

So `_ALR_NPCTL` (per hazard) and `ALR_NPCTL` (composite, all 18 hazards) mix building, population (Value of Statistical Life) and agriculture loss rates. They are not national percentiles of our building-loss index. FEMA also warns that "all consequence" loss rates are "meaningless for supporting decisions" (p.89). The percentile method exists specifically to avoid that problem, but it remains a different quantity from ALRB.

## 4. Hurricane / flooding loss attribution: partly documented, overlap not ruled out

- **Peril mapping (Table 8, PDF p.66, printed 5-18):** each SHELDUS peril maps to exactly one NRI hazard.
  - Hurricane ← Hurricane/Tropical Storm, Tropical Storm, Tropical Depression, Storm Surge, Nor'easter, Cyclone-*.
  - Coastal Flooding ← Coastal, Coastal Storm, Flood-Coastal, Flood-Tidal.
  - Inland Flooding ← Flood-Flash, Flooding, Flood-Inland, Flood-Lowland, … (HLR); NCEI flood types (frequency).

  A single loss *record* is therefore not assigned to two hazards.
- **Same-storm aggregation:** consecutive-day records of different perils within one hazard are merged; for example "Tropical Storm" + "Storm Surge" become a single Hurricane record (PDF p.71).
- **Remaining overlap risks (not addressed by the document):**
  - (a) Storm-surge *losses* inform the Hurricane historic loss ratio, while the Coastal Flooding *exposure* uses SLOSH storm-surge inundation rasters (PDF pp.118–119). The same physical mechanism enters two hazard models.
  - (b) Rain flooding from a hurricane that SHELDUS records under a flood peril feeds Inland Flooding, while the same storm's wind losses feed Hurricane.
  - Whether the summed EALs double count is **not stated** in the document. No explicit statement on double counting or overlap between hazards was found (text search for "double count" and "overlap" in the hazard-attribution sense).
- **Status:** partially resolved. The aggregate must keep its "potential overlapping losses" limitation (D4).

## 5. Composite `ALR_VALB` factor (1.1225582×): **unresolved**

Equation 16 (PDF p.88) defines the composite rate as *EAL_Composite / Full Community Exposure*, which should equal `EAL_VALB / BUILDVALUE`. The published `ALR_VALB` is 1.1225582× that value for all 8 hubs, while every hazard-level `_ALRB` matches `_EALB / BUILDVALUE` exactly. The document does not explain this difference. One *untested* hypothesis is that the composite was computed with a building value of a different inflation vintage. Status: **documented as an inconsistency between the published field and the documented equation**. Our index does not use `ALR_VALB`.

## 6. Other relevant statements

- "SHELDUS losses should generally be considered a baseline lower bound of historical losses" (PDF p.63).
- Historic loss ratios use SHELDUS 1996–2023 for most hazards (Appendix B).
- "A consequence type is included for a hazard type when the consequence type losses contribute greater than 1% of the total reported losses for the hazard type" (PDF p.57).
