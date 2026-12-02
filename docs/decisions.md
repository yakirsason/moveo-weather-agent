# Decision record: Phase 1 owner decisions (D1–D14)

**Status:** approved by the owner on 2026-12-02 after the owner and ChatGPT reviewed the Phase 1 feasibility report. All decisions are subject to the evidence limitations recorded in [research/data-feasibility/findings.md](../research/data-feasibility/findings.md) §9 and §12.

| ID | Decision | Rationale (evidence) |
|---|---|---|
| D1 | **FEMA NRI and Open-Meteo are the two product data sources.** | Both are live, unauthenticated, and complete for all 8 hubs (FEMA NRI v1.20.0; Open-Meteo ERA5 365/365 days, 0 nulls). FEMA gives long-term, release-based hazard loss estimates; Open-Meteo gives user-selectable historical weather. |
| D2 | **Eight verified MVP hubs at county level. The hub count must not become an architectural limitation.** | All 8 coordinate→county FIPS mappings were verified (Census Geocoder, TIGERweb). NRI is published per county, and its key `STCOFIPS` is unique across 3,232 counties. Hubs must be added through data or configuration, not code. |
| D3 | **Building Expected Annual Loss Rate (ALRB) is the primary physical-asset risk metric.** | FEMA Eq. 15 (Tech Doc v1.20) defines it as hazard EAL ÷ full community building value. The API data match `EALB/BUILDVALUE` exactly in 73/73 cases. It is size-normalized, so counties of different size can be compared. |
| D4 | **Aggregate loss rate plus dominant hazard, with explicit limitations about potential overlapping losses.** | Expected values add, and FEMA's composite EAL is the exact sum of its hazard EALs. Each SHELDUS peril maps to one hazard, but storm surge and hurricane rain can feed different hazard models, so overlap cannot be ruled out. Inland flooding makes up 51–89% of most hubs' aggregate, so the dominant hazard and its share must always be shown. |
| D5 | **All ten selected hazards across the five approved categories** (Winter: WNTW, CWAV, ISTM; Flood: IFLD, CFLD; Hurricane: HRCN; Severe Storm: TRND, HAIL, SWND; Heat: HWAV). | All 10 prefixes and fields exist in v1.20. Together they cover 96.9–99.7% of each hub's all-hazard building EAL (St. Louis 76%, because earthquake is excluded). |
| D6 | **Explicit ERA5 model selection, hub-specific timezone, and "snowfall day" = reported daily snowfall > 0.** | The default `best_match` model gives a different Denver 2025 result (43 vs 34 days). Omitting `timezone` silently defaults to GMT. A threshold of > 0 avoids introducing an arbitrary threshold; answers must call these days modelled, not measured. |
| D7 | **Explicit missing-data handling, coverage, provenance and uncertainty in every answer.** | Both APIs signal failure inside HTTP 200 responses, return trailing nulls (ERA5 delay), and have model-specific nulls (ERA5-Land snowfall). FEMA terms require version and access-date citation. |
| D8 | **Two separate analytical dimensions, Physical Asset Risk and Disruption Exposure, never combined into an artificial composite score.** | Building-loss rates put Minneapolis last on winter even though it has the most winter event-days. Building damage and operational disruption are different quantities, with different units and periods. |
| D9 | **AI-driven metric selection within a validated Metric Registry; dynamic historical periods (not hardcoded to 2025); comparisons use consistent metrics, periods, models and units.** | FEMA frequency units and record periods differ by hazard (Tech Doc v1.20 Table 5 and Appendix B), so comparisons are only valid within one registered metric definition. Open-Meteo supports arbitrary date ranges from 1940, subject to a ~5-day delay. |
| D10 | **Preserve original missing-data statuses. Not Applicable contributes zero only to the aggregate and stays visibly flagged; Insufficient Data never silently becomes zero.** | Observed nationally: "Not Applicable" and "Insufficient Data" both come back as all-null numeric fields, and "No Expected Annual Losses" is a real 0. FEMA computes percentiles only among counties where a hazard is applicable (Tech Doc §5.6.1). |
| D11 | **St. Louis hub = St. Louis City, FIPS 29510.** | The proposed coordinate falls in the independent city (LSAD 25), not St. Louis County (29189). Both are separate NRI records. |
| D12 | **Open-Meteo free API for assignment evaluation and demonstration only, subject to its terms.** | The free tier is non-commercial only (<10k calls/day, 600/min) and data are CC BY 4.0. Production use for a logistics company would need a commercial plan. |
| D13 | **NOAA stays supplementary research evidence, not a product integration.** | NOAA GHCN-Daily was used once to show that modelled and measured snowfall differ (Denver 2025: 34 modelled vs 26 measured days). It is not in the approved product scope. |
| D14 | **The remaining FEMA documentation investigation is timeboxed to 15 minutes; unresolved limitations are documented rather than blocking the project.** | Closeout used ~10 minutes. The v1.20 Technical Documentation was obtained, and units, the ALRB definition, the `ALR_NPCTL` definition and peril mapping were verified. The `ALR_VALB` factor and cross-hazard double counting remain unresolved and are documented. |

## Design constraints (approved with D1–D14)

- The AI selects metrics from a registered catalog according to user intent, not from question-specific if/else routing.
- Calculations, rankings, validation and numerical evidence are deterministic.
- **Ranking tie policy (proposed in the closeout):** equal values receive equal ranks (competition ranking 1, 2, 2, 4), with a stable display order by hub identifier.
- Historical weather analysis supports user-selected date ranges, subject to data availability.
- FEMA release-based estimates are never presented as historical statistics for arbitrary user-selected years.
- Every data-driven answer includes sources, the analysis period or dataset version, numerical evidence and limitations.
- Strategic Risk and short-term Operational Risk stay separate. Operational alerts are outside the MVP scope.
- Future hubs and hazards can be added without rewriting core business logic.
- FEMA `_ALR_NPCTL`, `_RISKS`, `_RISKR`, `_EALR` and composite `ALR_VALB` are not used to compare hubs (see findings §6).
