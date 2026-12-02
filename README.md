# AI Weather Risk Analyst (MOVEO home assignment)

A conversational analytical workspace for logistics resilience planning. Analysts investigate which US distribution hubs are most exposed to weather. An LLM agent selects general-purpose tools; deterministic code computes every number from FEMA National Risk Index data and Open-Meteo historical weather; answers combine explanations with validated tables, charts, sources, limitations and an Analysis Trace.

## Status

| Phase | State | Where |
|---|---|---|
| 1. Data feasibility and risk methodology validation | **Closed out (2026-12-02). PASS: all 12 gates pass; remaining documentation limitations recorded** | [findings.md](research/data-feasibility/findings.md) |
| Owner decisions D1–D30 | **Approved.** LLM: **Google Gemini only** (Gemini 4 Hydrogen to start, D22); three-model Mini Evaluation cancelled | [decisions.md](docs/decisions.md) |
| Architecture amendments A1–A8 (Pydantic AI and others) | **Approved with conditions** | [decisions.md](docs/decisions.md) |
| Product decisions P1–P9 | **Approved**, with Phase 3 review clarifications | [product-decisions.md](docs/product-decisions.md) |
| 3. Architecture and roadmap | **Approved** (Phase 3 review). Still awaiting the owner: persistence-schema confirmation and optional CI/PR practices. The development workflow is active | [architecture.md](docs/architecture.md), [implementation-plan.md](docs/implementation-plan.md) |
| Implementation | **In progress.** M0 done (Gemini 4 Hydrogen verified live). M1 vertical slice done: a FEMA ranking question goes end to end, UI → agent → live data → deterministic ranking → table. Eval cases (16) are ready. Next: wave 2 (M2, M3, M6, M7 in parallel). Live status: [STATE.md](STATE.md) | [implementation-plan.md](docs/implementation-plan.md) |

## Documentation map (one source of truth per topic)

| Topic | Document |
|---|---|
| Decisions (D1–D21, A1–A8 with conditions, C1–C9, open items, superseded items) | [docs/decisions.md](docs/decisions.md) |
| Product decisions (P1–P9) | [docs/product-decisions.md](docs/product-decisions.md) |
| **Current design** (components, repo structure, contracts, SQLite schema, lifecycle, UX) | [docs/architecture.md](docs/architecture.md) |
| Research and rationale (Pydantic AI verification, options, simplification, P1–P9 reconciliation) | [docs/architecture-review.md](docs/architecture-review.md) |
| Roadmap (milestones, effort, critical path, evaluations, journeys, traceability, deliverables) | [docs/implementation-plan.md](docs/implementation-plan.md) |
| Development workflow (Claude Code rules, branches, DB discipline, deploy readiness): **active** | [docs/dev-workflow.md](docs/dev-workflow.md), [CLAUDE.md](CLAUDE.md), [STATE.md](STATE.md), [progress log](docs/progress-log.md) |
| Hub onboarding feasibility (P3) | [research/hub-onboarding-feasibility/](research/hub-onboarding-feasibility/) |

At delivery (M8), a short design document for the assignment (`docs/design.md`, ≤ 2 pages) will be derived from `architecture.md`.

## Phase 1 research

- [Feasibility report](research/data-feasibility/findings.md). §0 lists the closeout corrections. §9 lists the remaining evidence gaps.
- [Feasibility report](research/data-feasibility/findings.md). §0 lists the closeout corrections. §9 lists the remaining evidence gaps.
- [FEMA v1.20 Technical Documentation check](research/data-feasibility/evidence/docs/fema_v1.20_techdoc_findings.md), with page citations.
- [Results tables](research/data-feasibility/results/tables.md), [machine-readable results](research/data-feasibility/results/), [raw evidence](research/data-feasibility/evidence/) and the [request log](research/data-feasibility/evidence/request_log.jsonl).
- [How to reproduce](research/data-feasibility/README.md) (Python standard library only).

## Key points from Phase 1

- The **primary metric** is FEMA building Expected Annual Loss Rate (ALRB). The 10-hazard sum is a **building-loss prioritization index**. It is not a logistics-disruption probability or a company loss forecast.
- **Physical Asset Risk** and **Disruption Exposure** are separate dimensions with no composite score (D8).
- Do **not** use FEMA `_ALR_NPCTL`, `_RISKS`, `_EALR` or composite `ALR_VALB` to compare hubs. `_ALR_NPCTL` blends building, population and agriculture percentiles.
- FEMA frequency units differ by hazard (events vs event-days, different record periods). Never sum them across hazards.

## Bonus: alerts (M11, D70)

<!-- Section owned by the M11 alerts track; kept separate for the README rewrite (M9b). -->
Deterministic alerts with no AI model: each rule in `backend/alerts.json` watches one metric over a set of hubs
(never a merged score) and reports changes in displayed value, rank, data status or hub revision against the
last good snapshot. A failed source never alerts; a weather coverage change is reported as coverage, not risk.
- In the app: **Alerts** view → **Check now** (`POST /api/alerts/check`; `GET /api/alerts` lists them).
- From a scheduler (Task Scheduler, cron): `python -m app.cli check-alerts` from `backend/` (exit code 1 when a
  rule could not be compared).
- Demo: Check now (baseline) → archive Minneapolis in **Hubs** → Check now → "Detroit, MI: rank #8 → #7".
- Design: [docs/architecture.md](docs/architecture.md) §12.

## Attribution

This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s).
- Source: National Risk Index Counties, version December 2025 (1.20.0).
- Endpoint: https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0
- Accessed 2026-12-02, 09:39–10:18 UTC.

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change Service.
