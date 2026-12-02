# Weather Risk Intelligence Agent (MOVEO home assignment)

This agent helps a US logistics company decide which distribution hubs to prioritize for long-term weather-resilience investment. It uses FEMA National Risk Index data, with Open-Meteo historical weather for context.

## Status

| Phase | State | Where |
|---|---|---|
| 1. Data feasibility and risk methodology validation | **Closed out (2026-12-02). PASS: all 12 gates pass; remaining documentation limitations recorded** | [findings.md](research/data-feasibility/findings.md) |
| Owner decisions D1–D14 | **Approved** (2026-12-02) | [docs/decisions.md](docs/decisions.md) |
| 2. Product planning, architecture and implementation | **Not started. Needs explicit approval** | — |

## Start here

- [Decision record D1–D14](docs/decisions.md): approved product and methodology decisions, with rationale and design constraints.
- [Feasibility report](research/data-feasibility/findings.md). §0 lists the closeout corrections. §9 lists the remaining evidence gaps.
- [FEMA v1.20 Technical Documentation check](research/data-feasibility/evidence/docs/fema_v1.20_techdoc_findings.md), with page citations.
- [Results tables](research/data-feasibility/results/tables.md), [machine-readable results](research/data-feasibility/results/), [raw evidence](research/data-feasibility/evidence/) and the [request log](research/data-feasibility/evidence/request_log.jsonl).
- [How to reproduce](research/data-feasibility/README.md) (Python standard library only).

## Key points for the next phase

- The **primary metric** is FEMA building Expected Annual Loss Rate (ALRB). The 10-hazard sum is a **building-loss prioritization index**. It is not a logistics-disruption probability or a company loss forecast.
- **Physical Asset Risk** and **Disruption Exposure** are separate dimensions with no composite score (D8).
- Do **not** use FEMA `_ALR_NPCTL`, `_RISKS`, `_EALR` or composite `ALR_VALB` to compare hubs. `_ALR_NPCTL` blends building, population and agriculture percentiles.
- FEMA frequency units differ by hazard (events vs event-days, different record periods). Never sum them across hazards.

## Attribution

This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s).
- Source: National Risk Index Counties, version December 2025 (1.20.0).
- Endpoint: https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0
- Accessed 2026-12-02, 09:39–10:18 UTC.

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change Service.
