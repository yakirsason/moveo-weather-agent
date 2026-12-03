# Decision record

| Block | Status |
|---|---|
| D1–D14: data, methodology and scope | **Approved** 2026-12-02 (Phase 1 closeout) |
| D15–D21: agent design | **Approved** 2026-12-02. D17 approach **superseded by A1** (Pydantic AI); D17 model **resolved by D22** (Gemini) |
| A1–A8: Phase 2 architecture amendments | **Approved** 2026-12-02 (Phase 3). A4, A5 and A6 carry owner conditions, recorded below |
| P1–P9: product decisions | **Approved** 2026-12-02. See [product-decisions.md](product-decisions.md) |
| D22–D30: Phase 3 review owner decisions | **Approved** 2026-12-02 (Gemini, progress policy, unified results, engine capabilities, hub UI, evidence reuse, E2E, roadmap, optional scope) |
| D31–D36: wave 2 (M2/M3) owner decisions | **Approved** 2026-12-02; D34 approved as revised (comparability policy) |
| D37–D43: wave 2 implementation decisions | **Approved** 2026-12-02 (D40, D42, D43 with conditions) |
| D44: scope additions (bar labels, hub restore, hide cost) | **Approved** 2026-12-02 |
| D45–D55: wave 3 implementation decisions | **Approved** 2026-12-02 |
| D56: restore into an occupied county is refused (409) | **Approved** 2026-12-02 |
| D57–D60: M5b implementation decisions | **Approved** 2026-12-02 |
| D61: D43 revision (≥95 % or identical observed days) | **Approved** 2026-12-02 |
| D62: development/evaluation model gemini-3.5-flash-lite; product stays hydrogen | **Approved** 2026-12-02 |
| D63: eval rules aligned to D42/D50; final acceptance 16 cases × 1 on hydrogen | **Approved** 2026-12-02 (hydrogen part superseded by D65) |
| D64: E13/E15 rules aligned to QA-12/QA-05 | **Approved** 2026-12-02 |
| D65: default model gemini-3.5-flash-lite; no hydrogen without explicit approval | **Approved** 2026-12-02 (model choice superseded by D66) |
| D66: default model gemini-3.8-flash, thinking MEDIUM, no routing/fallback | **Approved** 2026-12-02 |
| D67: Anthropic provider for evaluation runs only; Gemini stays default | **Approved** 2026-12-02 |
| C1–C12: consolidation and workflow proposals | **C1 approved** (D24). **C4/C5 approved in direction** (D25, D27). **C7 superseded** (D26). **C9 obsolete** (D22). The rest are listed under *Open owner decisions* or treated as implementation details of approved decisions |

**Superseded items** (kept below for history, marked ~~struck~~ or "superseded"):
- D17 "native provider SDK" → A1.
- D17 three-model Mini Evaluation → D22 / D29.
- `hazard_loss_rate_percentile` in D16 → A2.
- A5's fixed "four tables" → C2 (pending confirmation).
- A8's "not from runtime events" → refined by C3 (Pydantic AI `Hooks` capability).
- C7 "CLI first" → D26.
- A1's `[openai,anthropic,google]` extras → `[google]` only (D22).

## Phase 1 owner decisions (D1–D14)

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

## Agent design decisions (D15–D21)

**Status:** approved by the owner on 2026-12-02 after the owner and ChatGPT discussed the agent design.
- **D17** has two open parts: the implementation approach (native provider SDK vs Pydantic AI) is **reopened**, and the final model is **pending** a Mini Evaluation.
- The Phase 2 review of these decisions is in [architecture-review.md](architecture-review.md).

### D15: Controlled agent autonomy
- A single agent with flexible, iterative tool calling. It selects tools, decides their order, evaluates results and decides when it has enough evidence.
- No predefined execution sequence, no question-specific routing and no excessive if/else logic.
- Independent operations run concurrently. Reasonable execution boundaries apply (D21) without unnecessarily limiting analysis.
- An inspectable execution trace records the actual tool calls, parameters, results, errors and timings. It is shown as a collapsible **Analysis Trace** in the chat UI.
- Private model chain-of-thought is never exposed or relied on.

*Rationale:* the example questions and their follow-ups need different metrics, hubs and periods. Hard-coded routing would not generalise.

### D16: General-purpose tools and a Metric Registry
- **Initial tools:** `get_hubs`, `get_metrics`, `rank_hubs`, `compare_hubs`, `analyze_hub`.
- **The Metric Registry is the single source of truth** for metric IDs and definitions, supported parameters, units, data sources, methodological limitations, validation rules and calculation functions.
- **Initial proposed metrics:** `building_loss_rate`, `aggregate_building_loss_rate`, `building_expected_annual_loss`, `building_exposure`, `hazard_frequency`, ~~`hazard_loss_rate_percentile`~~ (superseded by A2), `snowfall_days`, `snowfall_percentage`, `total_snowfall`, `freezing_days`, `total_precipitation`, `maximum_wind_gust`. These are reviewed against Phase 1 in [architecture-review.md](architecture-review.md) §5.2.
- **One calculation path:** analytical tools share the same calculation logic, with no duplicated calculations between ranking, comparison and analysis.
- **No repeated fetching:** data requests that share source, location, period and compatible model parameters are consolidated. Identical data is not retrieved twice in one request.
- **Discovery tools** stay available but are not mandatory for every question. A concise, dynamically generated catalog may be exposed to the agent.
- **Dynamic historical periods**, not hard-coded to 2025.
- **Separate dimensions:** Physical Asset Risk and Disruption Exposure stay separate (D8).

*Rationale:* implements D9. A small set of general tools over a registry avoids per-question code.

### D17: LLM architecture (approach → A1; model → D22)
- **Approved goals:**
  - One provider implemented in the product.
  - Independent agent orchestration.
  - A small modular provider boundary.
  - A configurable model ID and reasoning settings.
  - No dynamic model routing.
  - No unnecessary framework or infrastructure.
- **Implementation approach:** ~~native provider SDK + custom orchestration~~. **Superseded by A1 (approved):** Pydantic AI.
- **Model:** ~~pending a three-model Mini Evaluation (GPT-6.2 Sol, Claude Sonnet 5.5, Gemini 4 Hydrogen)~~. **Superseded by D22:** Google Gemini, starting with Gemini 4 Hydrogen. The Mini Evaluation is cancelled; a comparative evaluation may happen after the product works.

*Rationale:* keeps provider coupling small and the model choice evidence-based.

### D18: Hybrid conversation memory
- Local SQLite persistence for conversation messages, agent runs, tool executions and structured analysis results.
- Natural multi-turn conversations and follow-ups, with reuse of compatible, valid previous results.
- Relevant context is built without forwarding all raw source data.
- Conversations are isolated from each other, and successful partial results are preserved during execution.
- No vector databases, embeddings, RAG infrastructure or long-term personalised memory unless a concrete requirement justifies them.
- Local development and execution only.

*Rationale:* the assignment requires follow-up questions, and answers must be traceable to stored evidence.

### D19: Structured contracts
- Three logically separate contracts, defined as Pydantic models with JSON Schema: **tool requests**, **tool results** and **final responses**.
- **Validation:** structural validation, semantic validation, registry-based metric validation and validated evidence references.
- **Numbers:** numerical values and calculations come from deterministic application logic. The agent selects the relevant evidence and presentation components.
- **Presentation:** charts, tables, rankings, source metadata and numerical cards are built from validated results. The LLM is never asked to recreate numbers the application already has.
- No unnecessary duplication of schemas between the backend, the model integration and the frontend.

*Rationale:* the assignment requires a JSON-schema contract between the LLM and the code. This also prevents numeric hallucination in rendered data.

### D20: Evidence-grounded agent
- Analytical flexibility, with deterministic numerical calculations.
- **Evidence:** references and their conversation scope are validated.
- **Premises:** unsupported user assumptions are challenged.
- **Dimensions:** physical asset risk is kept distinct from disruption exposure.
- **No fabrication:** no invented missing data, operational losses or shutdown probabilities.
- **Metadata:** dataset versions, analysis periods, units, coverage and limitations are preserved.
- **Restrictions:** no additional LLM judge in the production request path; no unrestricted HTTP, arbitrary code execution or free-form SQL.
- **Evaluation:** narrative correctness is evaluated as well as schema validity. Structured output alone does not guarantee factual accuracy.

*Rationale:* Phase 1 showed that premises can be wrong (Dallas), and the source data has strict semantics (D10).

### D21: Performance, resilience and fallback
These initial limits are configurable. They are starting values, not measured performance targets.

| Limit | Initial value |
|---|---|
| Maximum tool rounds | 8 |
| Maximum tool executions per request | 24 |
| Maximum concurrency | 5 |
| Maximum retries for transient failures | 2 |
| Structured-output repair | 1 attempt per failed output, within the global budget |
| Same-provider fallback model | Optional, one switch maximum, **disabled by default** |
| External data request timeout | 10 s |
| Overall request deadline | 90 s |

Also required:
- **Retries:** retry only appropriate transient failures, respect provider rate limits and the remaining budget, and do not duplicate SDK and application retry policies.
- **Results and caching:** preserve successful partial results; reuse validated cached data where compatible; disclose cache freshness and stale data.
- **Efficiency:** consolidate data requests and parallelise independent operations.
- **Telemetry:** record timings, token usage, estimated cost, cache hits, retries and fallbacks.
- **Degradation:** return partial results gracefully when the full request cannot be completed.
- **Streaming** is optional and must not block the MVP.

*Rationale:* a live demo must not hang or fail without explanation.

## Architecture amendments A1–A8 (approved, Phase 3)

**Status: approved by the owner on 2026-12-02**, subject to the conditions in the table that follows the original proposals. The evidence is in [architecture-review.md](architecture-review.md) §7 (Phase 2) and §9 (Phase 3).

Original proposals, as approved:

| ID | Affects | Original | Proposed change | Phase 2 approval column |
|---|---|---|---|---|
| A1 | D17 | Native provider SDK + custom orchestration | Use **Pydantic AI** (`pydantic-ai-slim[openai,anthropic,google]`, exact version pin) as the agent runtime and provider boundary. Keep domain logic, evidence, persistence and presentation in the application. All D17 goals still hold | **Required** |
| A2 | D16 | `hazard_loss_rate_percentile` in the initial metrics | **Remove it from the MVP.** It would expose FEMA `_ALR_NPCTL`, which blends building, population and agriculture percentiles (Tech Doc v1.20 Eq. 17–19). **Defer** the building-only national percentile to an optional milestone | **Required** |
| A3 | D16 | Separate rank / compare / analyse logic implied | Keep all five approved tool names, but back the three analytical tools with **one** engine function that builds a hub × metric matrix | Recommended |
| A4 | D18 | Dedicated Context Builder | **Replace** it with Pydantic AI message history persisted per conversation, plus compact tool returns that carry evidence IDs. History trimming is deferred until measured | **Required** |
| A5 | D18 | Separate stores for messages, runs, tool executions and structured results | **Three tables** (`conversations`, `runs`, `tool_calls`) plus `source_cache`. A tool-call row is both the evidence record and the trace entry | Recommended |
| A6 | D21 | Abstract limits | Map them onto the runtime: 8 tool rounds → `request_limit=10` (8 tool rounds + final answer + 1 repair); `tool_calls_limit=24`; `run(timeout=90)`. Concurrency 5 is enforced at the data-source layer. Model retries happen only in the provider SDK (`max_retries=2`); data-source retries happen only in the application HTTP client | **Required** (redefines "tool round") |
| A7 | D16 / D9 | Dynamic periods | **Add** deterministic period resolution: explicit ISO dates **or** relative tokens (`last_calendar_year`, `year_to_date`), resolved on the server against an injected clock | Recommended |
| A8 | D15 / D21 | Trace and streaming | Build the Analysis Trace from application-recorded tool executions plus per-request model usage, not from runtime event streams or Logfire. Streaming stays deferred | Recommended |

### Owner conditions attached to the approval (Phase 3)

| ID | Condition | How the consolidated design meets it |
|---|---|---|
| A1 | Core capabilities only; pinned stable version; no duplicated library functionality; no LangChain, LangGraph or other orchestration framework; domain logic independent of Pydantic AI; one active provider; no dynamic routing | `pydantic-ai-slim[google]==2.77.0` (Google only, per D22). Only `agent.py` imports it ([architecture.md](architecture.md) §3) |
| A2 | Remove `hazard_loss_rate_percentile`; defer the building-only national percentile; keep the research evidence | Not in the registry. The Phase 1 evidence is untouched |
| A3 | One deterministic engine for ranking, comparison, filtering, historical analysis and detailed analysis; the Metric Registry is the single source of truth | One `Matrix` engine (C1) |
| A4 | Message history alone is not enough. Also needed: persistent structured results, references to them, reuse of compatible evidence, follow-ups, presentation changes without re-retrieval, partial results, isolation. No memory framework or summarisation pipeline | Message history **plus** an immutable evidence record per tool result, a request key for reuse, and a small evidence index in the dynamic instructions (C4) |
| A5 | The table count is not a requirement. Must cover conversations, messages, runs, actual model and tool calls, validated results, evidence references, partial results, errors, retries, fallbacks, timing, tokens, and runs that fail before any tool runs | 4 tables for the core, plus a 5th (`hubs`) only when P3 hub management is built (C2) |
| A6 | `request_limit=10` is an initial configurable value; verify how the library counts; keep the deadline and bounded recovery; no duplicated retries; keep multi-step flexibility | Counting verified in source ([architecture-review.md](architecture-review.md) §9.1); all limits come from configuration |
| A7 | Server reference date; dynamic periods; injectable clock; no regex or question-specific routing; the agent interprets intent and the application validates and normalises; respect coverage, availability, timezone and freshness | `PeriodSpec` + `resolve_period(clock)` + availability rules ([architecture.md](architecture.md) §5.2, §7) |
| A8 | Trace built from real execution records; use Pydantic AI events and hooks where practical; no fictional traces or chain-of-thought; streaming deferred | Pydantic AI `Hooks` capability (non-streaming) + tool records (C3) |

## Phase 3 consolidation proposals (C1–C9)

These make the approved decisions concrete. Detail and alternatives are in [architecture-review.md](architecture-review.md) §9–§10.

| ID | Proposal | Supports | Approval |
|---|---|---|---|
| C1 | **One result shape, `Matrix`, for all analytical evidence** (ranking, comparison, filtered ranking, time series, hub breakdown). Tables, bar and line charts, metric cards, CSV export, follow-ups and view changes all read the same evidence | A3, A4, P4, P6, P7 | Recommended (implementation detail) |
| C2 | **Persistence:** `conversations`, `runs`, `run_events` (model requests, tool calls, validation and output repairs, fallbacks, errors; successful tool events carry the evidence), `source_cache`; plus `hubs` when P3 is built. *Supersedes the fixed "four tables" of A5* | A5, P3, P7 | Recommended |
| C3 | **Trace via the Pydantic AI `Hooks` capability** (before, after and error hooks for model requests, tool validation and execution, output validation, and runs), written to `run_events` | A8, D15, D21 | Recommended |
| C4 | **Evidence reuse:** each evidence record has a deterministic `request_key` (tool + normalised arguments + resolved periods + hub revisions + dataset versions). An identical request in the same conversation returns the existing evidence ID. Dynamic instructions list the conversation's latest evidence (ID, kind, metrics, hubs, period) | A4, P6 | Recommended |
| C5 | **Tool contract extensions, no new tools:** `HubSelector.filters` (numeric thresholds), `rank_hubs.limit`, `compare_hubs.group_by` (`year` / `month`), relative `last_n_years`, and several periods per comparison | P4 | Recommended |
| C6 | **Weather cache by hub × calendar year:** one Open-Meteo request per missing contiguous range, split into year chunks, so overlapping periods (2025, then 2021–2025) reuse data. **Timing:** built with Q2 (grouping and trends); Priority 1 caches by requested range | D16, D21, P4 | Recommended |
| C7 | **Hub onboarding resolver** (P3): Open-Meteo Geocoding or Census address search → user picks a candidate → Census county FIPS → FEMA record check → Open-Meteo availability and timezone → region from the official Census state→region table. ~~Exposed first as a backend function plus CLI (`add-hub`); the UI is a Priority 2 item~~ | P3 | **Superseded by D26** (UI over the shared mechanism; no CLI-first) |
| C8 | **API is synchronous first:** `POST …/messages` returns a completed `RunView`. Live progress (Priority 2) adds background execution plus `GET /api/runs/{id}` polling of `run_events`, using the same `RunView` contract. No SSE | P9, D21 | Recommended |
| C9 | ~~**The early Mini Evaluation reuses the product agent** with a fixture-backed toolset~~ | D17 | **Obsolete** (D22 cancels the Mini Evaluation) |

### Status of C1–C12 after the Phase 3 review

C10–C12 come from [dev-workflow.md](dev-workflow.md).

| ID | Status |
|---|---|
| C1 unified `Matrix` results | **Approved (D24)** |
| C2 persistence tables | **Approved** (2026-12-02) |
| C3 trace via Pydantic AI `Hooks` | Implementation of approved A8 ("use hooks where practical"); no further approval needed |
| C4 evidence reuse (request key + evidence index) | **Approved in direction (D27)**; mechanism is an implementation detail |
| C5 filters, top-N, grouping, period comparison in the tool contracts | **Approved in direction (D25)** |
| C6 weather cache by hub × year | Implementation detail of the approved D21 caching. Built with M3 grouping |
| C7 hub onboarding CLI-first | **Superseded by D26** (UI over a shared backend mechanism) |
| C8 synchronous API first; live progress later via polling | Consistent with D30 (progress after the core is stable); no further approval needed |
| C9 Mini Evaluation harness | **Obsolete** (D22 cancels the Mini Evaluation) |
| C10 `run_events.summary` + indexes | **Approved** (2026-12-02) |
| C11 `PRAGMA user_version` migrations | **Approved** (2026-12-02) |
| C12 deploy-ready conventions (env config, relative `/api`, FastAPI can serve the built frontend) | Zero-cost good practice; no deployment work. No further approval needed |

## Phase 3 review owner decisions (D22–D30)

**Status:** approved by the owner on 2026-12-02 after reviewing the consolidated architecture and roadmap.

| ID | Decision | Effect on the design |
|---|---|---|
| D22 | **Google Gemini is the sole LLM provider**, starting with **Gemini 4 Hydrogen** (subject to actual API availability and compatibility), via Pydantic AI. Model identifier and reasoning settings configurable. No other provider adapters, no routing, no multi-provider infrastructure. **The three-provider Mini Evaluation is cancelled**; comparative evaluation may follow once the product works. The owner holds the Gemini API key and inserts it into the local `.env` himself | `pydantic-ai-slim[google]`; M0 = environment + minimal live compatibility check (tool calling, structured output). **Verified live 2026-12-02:** `models/gemini-4-hydrogen` exists (1M input / 65,536 output tokens); 4/4 compat scenarios passed (`backend/reports/compat-20261202T115243Z.json`) |
| D23 | **Progress is managed by verified functionality**: completed milestones, working end-to-end behaviour, observed blockers and dependencies. No development-hour estimates, capacity calculations or speculative cut plans. Approved features are not deferred automatically; the owner decides on acceleration or scope | Roadmap keeps milestones, dependencies, deliverables, acceptance, parallelism and blockers only |
| D24 | **Unified analytical results (C1) approved.** The same validated results feed tables, charts, cards, rankings, time series, breakdowns, CSV, follow-ups and presentation changes. They preserve metric IDs, units, hub identities and snapshots, periods, source metadata and versions, coverage and statuses, exclusions with reasons, limitations, and evidence IDs. The structure stays **simple, strongly typed, validated and extensible**, not a generic weakly typed container | Typed Pydantic `Matrix` models with enums and per-kind context ([architecture.md](architecture.md) §5.3) |
| D25 | **Analytical capabilities live in the shared engine and are built with their natural area:** numeric filtering, ranking and top-N with ranking and comparison; historical grouping, period comparison and descriptive trends with historical weather; line charts through the same result structure. The five tools stay the starting point; no question-specific workflows | Filters land in M2, grouping and trends in M3 |
| D26 | **Hub management through the UI**, over **one shared backend location-resolution and validation mechanism**. Explicit selection for ambiguous matches; verified FIPS, coordinates and timezone; source-availability checks; safe archival; preserved evidence and snapshots. No separate CLI-first workflow, GIS infrastructure, geographic service or duplicated logic. Built after the vertical slice, within the intended scope | Supersedes C7 |
| D27 | **Conversation and evidence reuse** via Pydantic AI message history plus persistent evidence. Compatible results are reused; presentation-only changes need no source retrieval; reuse stays identifiable and traceable; cache reuse respects source versions, freshness, metric semantics and parameters; hub edits or archiving never change historical results; conversations stay isolated. No separate memory framework | C4 mechanism |
| D28 | **All four test categories are kept, including a small, focused browser E2E suite** that verifies the real user experience. Meaningful tests over volume; deterministic fixtures for routine runs; live external API and model checks kept separate | Playwright suite in the final evaluation milestone |
| D29 | **Roadmap corrections.** M0 = environment setup, Gemini configuration, minimal model compatibility validation, development prerequisites. M1 stays the earliest working vertical slice. Historical weather is mandatory and on the critical path. After M1, parallelise by real dependencies, shared files and integration risk, with no arbitrary track limit. One coherent roadmap | [implementation-plan.md](implementation-plan.md) rewritten |
| D30 | **Optional features stay outside the immediate scope:** cloud deployment, voice, scheduled alerts, PDF reports, national building-loss percentiles. Streaming and live execution progress may be considered once the core is stable | Deployment planning postponed until the product works |

## Wave 2 owner decisions (D31–D36)

**Status:** proposed by the M3 agent, decided by the owner on 2026-12-02 (owner review of M2/M3).

| ID | Decision | Effect on the design |
|---|---|---|
| D31 | **"Last N years" defaults to the last N complete calendar years** (2021–2025 on 2026-12-02). Users can also ask for rolling periods, explicit date ranges, or periods that include the current year; the agent maps the user's intent to the right `PeriodSpec` instead of enforcing wording | `periods.py` + instructions |
| D32 | **Every weather analysis has a defined period.** Resolve it from the conversation context first; if it is still genuinely ambiguous, ask the user. Never assume one silently, and don't ask when the period is already established | Missing `period` is a corrective `ModelRetry`; instructions cover context and clarification |
| D33 | **Historical availability.** Reject periods that start before the supported range (1940-01-01). Clip end dates past availability and disclose it. Respect ERA5 availability, including the publication delay. Keep the requested period, the effective period and coverage metadata. Unavailable recent days are never zero, and incomplete periods are never presented as complete. If nothing supported remains after clipping, explain that the data is unavailable | `periods.py`, weather engine, Matrix metadata |
| D34 | **Partial-data ranking (revised by the owner).** Partial results stay visible with coverage, but ranking requires comparability. A deterministic, metric-aware policy in the engine and metric registry (not only the prompt) separates *valid* values from values *eligible for ranking*. Cumulative metrics (counts, totals) need complete, equal observation periods; normalized metrics consider coverage and comparability, since normalization alone does not fix missing data. Non-comparable hubs are excluded from the ranking, with their values and reasons shown separately. No extrapolation or imputation without an approved method; no single arbitrary coverage threshold across all metrics. Focused tests show that insufficient or unequal coverage cannot produce a misleading ranking | Replaces "rank every hub with some data" from the M3 proposal |
| D35 | **Structured metric–period identifiers** (`<metric_id>:<period label>`) for multi-period comparisons. Metric IDs and period metadata stay machine-readable internally; the UI shows readable labels (e.g. "Snowfall days — 2025") | Column keys + labels; M6 display |
| D36 | **Numerical grounding is enforced, not only instructed.** Every number, ranking, aggregation and comparison comes from deterministic code. The agent interprets and explains, but never calculates new rankings or numbers. Enforced through the existing structured-output and evidence validation (no extra LLM judge or infrastructure); the live case where Gemini derived a rank itself is rechecked and covered by a regression test | Output validator + regression test (M2 integration) |

### Wave 2 implementation decisions (D37–D43)

**Status:** approved by the owner on 2026-12-02, with the conditions noted in each row.

| ID | Decision | Source and conditions |
|---|---|---|
| D37 | **A hub rename also creates revision n+1** (architecture §4.3 said a rename changes only the display name). The evidence reuse key carries `(hub_id, revision)`; without the bump, a renamed hub could reuse evidence that shows its old name. Earlier evidence keeps its own snapshot either way. Implemented; reverting is one line in `HubService.update` | M7 agent. **Approved** |
| D38 | **Display precision per unit:** 3 significant digits for `%/yr` loss rates (e.g. 0.189, 0.00508), registry decimals otherwise; set by the backend (`ResolvedColumn.significant_digits`); stored evidence and CSV keep full precision | M6 agent (QA-07). **Approved** |
| D39 | **CSV in long format:** one line per row × metric, readable labels in rows, machine keys only in `# Column` header lines | M6 agent (J8). **Approved** |
| D40 | **Deleting a conversation during an in-flight run:** keep the delete; the agent tolerates the missing run (option b) rather than returning 409, which a crashed `running` run would block forever | M4a agent. **Approved, with safe handling of the in-flight run** (no 500, no orphaned writes; implemented in M4b) |
| D41 | **`ErrorCode.SOURCE`** only if M5b finds a path where a source failure ends a whole run; otherwise source failures stay row-level (§5.6) | M5a agent. **Approved** (add the code only if needed) |
| D42 | **Eval readiness:** a case needing an unmerged tool/metric/component is `not_ready` and not run (no cost) unless `--force`; M8 acceptance needs zero `not_ready`. Plus question: may E03/E06/E14 also accept `rank_hubs` (it already produces the correct Denver evidence)? | M8a agent. **Approved on condition that each case still verifies its original intent:** a case accepts any tool that produces correct, suitable evidence (so E03/E06/E14 may also accept `rank_hubs`), while its evidence rules keep checking the intended metric, hubs, period and values. Applied in M8 |
| D43 | **`snowfall_percentage` minimum coverage = 95 %** under D34 (normalized metric rule; per metric in the registry, not universal). Value chosen by the agent; owner to confirm or set | M2 agent. **Approved with a reservation:** the 95 % value is provisional. Keep the rationale next to the registry entry, report how many hubs it excludes in the full live evaluation (M8), and revisit it if it excludes hubs whose coverage is analytically adequate |

### D44: Scope additions after the pre-evaluation QA

**Approved** by the owner on 2026-12-02. These are the only additions beyond the original roadmap; anything else is proposed first.

| Addition | Milestone |
|---|---|
| Direct value labels on short bar charts (shared formatter; identical to table and tooltip) | M6b |
| Restore an archived hub (API + Hubs UI; earlier evidence unchanged; restore follows the D37 revision rules) | M7b (after M6b) |
| Model cost and tokens hidden from the end-user view; still available in the trace details | M5b |

### Wave 3 implementation decisions (D45–D55)

**Status:** approved by the owner on 2026-12-02. D50 and D51 are implemented in M5b.

| ID | Decision | Source |
|---|---|---|
| D45 | **Scope of the QA-10 identifier check (deterministic):** rejected in answer, premise check, caveats, component titles and suggestions: known snake_case identifiers anywhere (metric ids, hub ids with `_`, period tokens, tool names, matrix kinds, cell statuses, hence column keys), any snake_case or `key:value` token in inline code, a known identifier in inline code, a bare hub id in parentheses/brackets, FEMA hazard codes (HRCN) and evidence ids (E1) anywhere (live QA: evidence is linked through components, not cited in prose). Not rejected: lowercase single-word hub ids in plain prose (a user-added hub such as "reading" or "mobile" is also an English word). The QA-12 recency check applies to every answer (live QA 7a had no weather evidence) | M4b agent |
| D46 | **History replay:** the latest 20 runs are replayed (no token-based trimming yet); stored messages stay as recorded and are repaired on load (`repair_messages`); a run that ended without an answer gets a short synthetic model note ("ended without a final answer"), so the next question is not read as its continuation | M4b agent |
| D47 | **Evidence index content:** hub ids (model-facing, needed for `hub_ids` view options) in row order, readable labels, effective period and coverage, computed when the evidence is written (`run_events.summary`). Evidence stored before M4b keeps its shorter summary (no backfill) | M4b agent |
| D48 | **Comparison check (D36 gap) kept narrow:** only sentences naming exactly two hubs with one "a vs b" pair are checked (values attributed to the wrong hub, or a comparative word contradicting the values). Free-form comparisons are instructed, not parsed; residual risk reported | M4b agent |
| D49 | **Display text for the model:** compact tool results carry `shown` per cell (Python mirror of the UI formatter: 3 significant digits for `%/yr`, metric decimals otherwise, en-US grouping) so narrative = table; the UI formatter stays the source of truth for rendering | M4b agent |
| D50 | **Breakdown context visible:** add an additive `ResolvedTable.breakdown` (hub index cell + index rank; per hazard share and rank among active hubs) so ranks and shares cited from `HubBreakdownContext` are shown and verifiable (QA-16); contract + §5 + OpenAPI | M6b agent (implementation → M5b) |
| D51 | **Readable period labels:** `period_label` reads "1 Jan–1 Dec 2026" instead of `2026-01-01..2026-12-01`, and exclusion reasons use readable statuses, so copied text and CSV match the UI | M6b agent (→ M5b with QA-18) |
| D52 | **No risk-severity colour ramp** until the engine supplies a classification (FEMA `_RISKR` stays forbidden); warm colours are reserved for data-quality and failure states | M6b agent |
| D53 | **Chart orientation:** category bar charts horizontal (full hub names), period bar charts vertical | M6b agent |
| D54 | **`scripts/check.py --e2e`:** an opt-in flag that runs the Playwright suite after the frontend steps; used before merging milestones that touch the UI or agent, and before delivery (not in the default gate) | M8b agent |
| D55 | **E2E asserts only recorded source values;** unrecorded archive days are served synthetic data in the E2E launcher and never asserted | M8b agent |

### D56: Restore into an occupied county

**Approved** by the owner on 2026-12-02: keep the refusal.

| ID | Decision | Source |
|---|---|---|
| D56 | **Restoring an archived hub into a county that another active hub already uses is refused (409)**, while onboarding and relocation only warn about a duplicate county (§4.3). Reason: restore is one click with no review step, so a silent second hub with identical FEMA values would be easy to create. The response names the other hub and the FIPS code; restore works once that hub is archived or relocated | M7b agent; owner decision |

### M5b implementation decisions (D57–D60)

**Status:** approved by the owner on 2026-12-02.

| ID | Proposal | Source |
|---|---|---|
| D57 | **Evidence from a failed source is not reused.** A tool whose source failed for some or all hubs stores its evidence as `partial` / `failed` (still citable, shown with `unavailable` cells); a later identical request fetches again instead of reusing it, so "try again later" can succeed. Implemented as an implementation detail of D27 ("compatible results are reused", freshness) | M5b agent |
| D58 | **Run errors are fixed readable texts per code** (`agent.RUN_ERROR_TEXT`, e.g. "The AI model service did not respond successfully."); raw exception and validation text appears only in the Analysis trace (`run_error`, `model_request`, `output_repair` events) and in the eval report's `error_events`. Degraded components are titled "Partial result: <metric labels>" | M5b agent |
| D59 | **CSV and period details (QA-18/D39/D51):** data rows drop `hub_id` (the `hub_name` column stays); machine hub ids move to `# Hub <id>: <name>` header lines next to the `# Column` lines; statuses are readable words; monthly buckets read "Mar 2025" like the UI (column keys keep their machine token) | M5b agent |
| D60 | **A tiny positive share reads "<1%"** in the shared formatter (`formatShare`), never "0%" (a real 0 stays "0%"); applies to breakdown shares and the ranking's main-driver share | M5b agent |

### D61: D43 revision (comparability of normalized weather metrics)

**Approved** by the owner on 2026-12-02.

| ID | Decision | Source |
|---|---|---|
| D61 | **D43 revision (the owner's reservation confirmed on real data):** for the "last 30 days" and "last 90 days" periods, every hub has only 80 % / 93 % ERA5 coverage on 2026-12-02 (the same ~6 days missing for all hubs because of the publication delay), so `snowfall_percentage` at ≥95 % ranks nothing. A year or year to date is 98 % and ranks normally. Proposal: a normalized metric is rankable when coverage ≥ 95 % **or** every compared hub has exactly the same observed days (equal coverage, as for cumulative metrics), with the coverage still shown and disclosed. No imputation | Orchestrator (M8 D43 review) |

### D62: Development and evaluation model

**Approved** by the owner on 2026-12-02 (cost).

| ID | Decision | Effect |
|---|---|---|
| D62 | **Development, QA and regression evaluation runs use `google:gemini-3.5-flash-lite`** ($0.30 / $2.50 per 1M tokens, about 3–5× cheaper), passed as `MODEL_ID` to the test process only (`.env` untouched). **The product default stays `google:gemini-4-hydrogen` (D22).** Before delivery, one short confirmation run on hydrogen (5–6 key cases) | `config.MODEL_PRICES` has both models; evaluation reports state the model used |

### D63: Eval cases aligned to later decisions; final acceptance on hydrogen

**Approved** by the owner on 2026-12-02 after the flash-lite evaluation.

| ID | Decision | Effect |
|---|---|---|
| D63 | **Eval matching rules follow the decisions approved after they were written:** E11 allows hazard shares that are present in the evidence (D50); E03/E06 require the percentage, while the snow-day count is checked only when it appears (D42 intent); E15 checks that Dallas and 29 appear together, not a fixed phrase. Prompts and golden values are unchanged. **The final acceptance evaluation runs all 16 cases once on `gemini-4-hydrogen`** (the product model; amends D62's "5–6 key cases"); development and regression runs stay on flash-lite | `backend/evals/product_cases.json` rules; final run with `--repeats 1` on hydrogen |

### D64 and D65: final evaluation rules and the default model

**Approved** by the owner on 2026-12-02.

| ID | Decision | Source |
|---|---|---|
| D64 | **Two eval rules conflict with approved behaviour; align them:** E13's forbidden "N days" pattern must not match the ERA5 publication-lag disclosure (forbid only a snow-day count for the requested 1930 period); E15's "29 next to Dallas" narrative check becomes optional when a component shows Dallas as not ranked with a reason containing 29 (QA-05: no restating component content). Then rerun only E13 and E15 on hydrogen (about $0.10) | Orchestrator (final acceptance) |
| D65 | **The application default model is `google:gemini-3.5-flash-lite`** (owner, cost). It supersedes D22's model choice and the hydrogen parts of D62/D63: development, QA, evaluation and the product all use flash-lite. **No switch back to `gemini-4-hydrogen` without the owner's explicit approval.** Before any live call, the runtime model id is verified (`/api/health` and the model name in model_request events). M9 stays on hold | Owner |

### D66: Default model Gemini 3.8 Flash with MEDIUM thinking

**Approved** by the owner on 2026-12-02. Supersedes D65's model choice.

| ID | Decision | Effect |
|---|---|---|
| D66 | **The application default is `google:gemini-3.8-flash` with `THINKING_LEVEL=MEDIUM`.** No model routing and no fallback. No switch to another model without the owner's explicit approval. Prices from the official Gemini API pricing page, through 2026-12-31: $0.75 input, $3.75 output (including thinking), $0.075 cache per 1M tokens; **they double from 2027-01-01**. M9 stays on hold | `config.py` defaults + `MODEL_PRICES`; `.env.example`; runtime verified (provider model name and thinking tokens) |

### D67: Anthropic provider for evaluation runs only

**Approved** by the owner on 2026-12-02 (amends D22's "Gemini only" for evaluation; the application default stays Gemini, D66).

| ID | Decision | Effect |
|---|---|---|
| D67 | **Minimal Anthropic support through the existing Pydantic AI integration, for evaluation runs only.** `MODEL_ID=anthropic:<model>` selects `AnthropicModel`; `THINKING_LEVEL` LOW/MEDIUM/HIGH maps to adaptive thinking + `effort` low/medium/high (`budget_tokens` is rejected on the 5.x models); instructions and tool definitions use explicit prompt caching (the counterpart of Gemini's implicit caching). New dependency extra `pydantic-ai-slim[anthropic]==2.77.0` (owner request). `ANTHROPIC_API_KEY` is a secret: masked in `redacted()`/reports, never printed; the secrets scan covers `sk-ant-` keys. Prices for Claude Haiku/Sonnet/Opus 5.5 incl. cache writes (1.25× input) in `MODEL_PRICES`, drift-tested against genai-prices. **No routing, no fallback; Gemini stays the application default** | `agent.build_model`, `build_model_settings`, `describe_model`; `config`, `usage` (cache-write cost); tests `test_anthropic_provider.py`, `test_usage.py` |

### D68 and D69: confirmed evaluation fixes, general instructions, repeated-call guard (M8f)

**Implemented, pending owner review** (2026-12-02). Source: the independent audit `docs/audit/eval-audit-2026-12-02.md` (column A only, S1–S3, R1, R2, R4; I1–I5; P3, P4). Not implemented: R3, R5, R1b, R6 (disputed, they could weaken acceptance); their issues are addressed through I1/I2 instead. No prompt or golden-value changes; every new expected value comes from `goldens.py`. Offline only ($0).

| ID | Decision | Negative evidence (still fails) | Tests |
|---|---|---|---|
| D68 S1 | Narrative numbers are matched after removing Markdown emphasis (`*` runs; `_` only outside words, so FEMA field names keep it). Required/forbidden patterns still use the raw text | `**112**` / `**1130**` freezing days, `**113** snow days`, no number; `**HRCN_EALR**` still hits the global forbidden pattern | `test_d68_s1_*` |
| D68 S2 | Reports keep rejected output repairs with their reason, each component's view options (`top_n`, `hub_ids`, columns, sort) and shown rows/exclusions, every evidence cell (all columns, all rows, excluded cells), the run's model-message count and the tools asked for per model response | — (report content) | `test_d68_s2_*` |
| D68 S3 | A category the registry defines as exactly one hazard (Hurricane = HRCN, Heat = HWAV) is equivalent to that hazard in values, orderings, pairwise and ranks (index ↔ building loss rate; EAL by category ↔ by hazard), only for cells with a real value | Flood (IFLD + CFLD) never matches IFLD/CFLD (C2, X1 E02 still fail); a category total of 0 (possible Not Applicable) is not the hazard; Winter never matches WNTW; wrong values/order fail | `test_d68_s3_*` |
| D68 R1 | E03's modelled-data disclosure accepts `modell?ed|reanalysis`; `ERA5` stays required | C7 and C10 E03 setups ("had snowfall", "measurable snowfall") fail both; C15's "modelled" without ERA5 still fails ERA5 (R1b not done) | `test_d68_r1_*` |
| D68 R2 | New case key `mention_alternatives` (D64 style): E10's "minneapolis" is also satisfied by a displayed component whose evidence orders the hubs by the case's `ordered_by` metric with Minneapolis within the top 3, the order down to it equal to the goldens and every hub above it visible | Not displayed; `top_n` 2; only Minneapolis shown; Minneapolis 4th; another metric; Denver/Dallas still required in prose; C2's blank partial run | `test_d68_r2_*` |
| D68 R4 | E01 accepts 2025 freezing days (Minneapolis 134 > Detroit 113 > Chicago 104 > St. Louis 82), order and values from `goldens.py`, recounted from the raw ERA5 days in a test. **Multi-year windows are not accepted:** research holds no verified 2021–2025 goldens, and a structural check would loosen the order check | Swapped order fails; a 2021–2025 window still fails "none of the expected metrics" (C4 E01 stays failed); the physical/asset mention stays required | `test_d68_r4_*`, `test_d68_e01_freezing_days_order_is_recounted_from_the_raw_era5_days` |
| D68 runner | `run-evals --cases-file PATH` (default `evals/product_cases.json`); the report and the dry run record the file used | — | `test_d68_cases_file_is_run_and_recorded`, `test_d68_cli_dry_run_with_a_cases_file` |
| D69 I1 | Instructions: for a category that combines hazards, also report each hazard's value and say when they diverge. Corrective tool messages name the category's hazards from the registry and ask for one metric per hazard (single-hazard categories name their hazard; an aggregate with a hazard points to `building_loss_rate`) | — | `test_d69_category_requests_are_corrected_per_hazard_from_the_registry` |
| D69 I2 | Components carry full lists; prose names every hub the answer hinges on (the hubs answering a "which hubs" question, excluded or near-threshold hubs that change the answer, with the deciding value). Resolves the QA-05 vs "name the excluded hubs" conflict | — | `test_d69_instructions_point_at_existing_evidence_and_per_hazard_values` |
| D69 I3 | `premise_check` is required whenever the premise is unsupported or only partly supported | — | same |
| D69 I4 | When one dimension answers, cross-check the other briefly and say when they diverge | — | same |
| D69 I5 | Ranks/values already held are cited (this run or the evidence index); never re-call a tool with the same arguments. The grounding repair now says to cite held evidence first and call `rank_hubs` once only if nothing holds it (it said "call rank_hubs" unconditionally) | — | `test_d69_grounding_hint_cites_held_evidence_before_calling_rank_hubs` |
| D69 P3 | **Repeated-call guard** (provider-neutral, `agent._run_tool`): an identical call (same tool, args, hub revisions, periods, datasets) repeated within one run returns the evidence plus a notice ("Already retrieved as E1 in this run…"); the 2nd repeat gets a corrective `ModelRetry` asking for the final answer, only while the tool still has a retry left, so the guard never turns a loop into a failed run. Cross-run reuse unchanged; `request_limit` and the deadline unchanged | A model that ignores every notice still completes (retry/notice alternate) | `test_d69_sonnet_loop_*`, `test_d69_a_model_that_ignores_the_guard_*`, `test_d69_reuse_in_a_follow_up_run_is_unchanged` |
| D69 P4 | A final answer that cites no evidence and announces a retrieval ("I need to pull…") gets one corrective retry (`grounding.fetch_promises`) | Refusals, unregistered hubs, clarification questions ("Let me know…", "I can check…") pass first time | `test_d69_fetch_promise_*`, `test_d69_answers_without_evidence_*` |

**Sonnet loop root cause (C13/C14 E04, E16):** a harness/instruction interaction. (1) An identical tool call returned the identical payload with no signal that the run already held it (`_run_tool` reuse branch); (2) the rank instruction ("Otherwise call rank_hubs first") and the grounding repair ("call rank_hubs") push a literal model to re-call `rank_hubs` for every superlative instead of citing the ranking it holds; (3) with about one tool call per response, `request_limit` 10 ended the run (`UsageLimitExceeded`). Output repairs cannot drive the loop by themselves (one output retry). Reproduced offline: the C14 E16 pattern (4 distinct calls, then the same call 6×) needs 11 requests without the guard and ends partial; with it the run completes in 7.

**Offline rescore** of the saved reports with the repo scorer (text rules recomputed; evidence rebuilt from saved summaries): C1 16, C2 12, C3 14, C4 14, C5 15, C6 16, C7 15, C10 15, C11 13, C12 16, C13 12, C14 13, C15 14 (identical to the audit's column A); no saved pass flips to fail (C1–C15, X1, X2). The instruction and harness changes need a live rerun to be measured.

### D70: Bonus features Voice and Alerts (amends D30)

**Approved** by the owner on 2026-12-02. Streaming stays deferred.

| ID | Decision | Effect |
|---|---|---|
| D70 | **Voice (V1):** browser speech recognition dictates into the question box; the user reviews and presses Ask (never auto-sends); hidden where unsupported; disclosure that Chrome/Edge send audio to their speech service; no new dependency, frontend only. **Alerts (A1):** deterministic alert rules (one metric over a set of hubs, never a merged score, D8) recomputed by the engine with no LLM; alert on a change in displayed value, rank, status or hub revision; a failed source never alerts and never overwrites the last good snapshot (D10); triggers `POST /api/alerts/check` and `python -m app.cli check-alerts`; delivery via `GET /api/alerts` and an Alerts panel. Prerequisite: move source-data loading out of `agent.py` into a pydantic-ai-free module with no behaviour change. **Streaming: not built** (token streaming would show numbers before D36 grounding). *[M12, D74 U21] Live progress is built instead: the UI polls the running run's recorded steps (no model text, no values) and reveals the validated answer; token streaming stays not built.* | Plan: bonus assessment 2026-12-02 |

### D71: Default model `gemini-3.6-flash`, thinking LOW (supersedes D66)

**Approved** by the owner on 2026-12-02.

| ID | Decision | Evidence |
|---|---|---|
| D71 | Application default `MODEL_ID=google:gemini-3.6-flash`, `THINKING_LEVEL=LOW` (`config.py`, `.env.example`, `render.yaml`). Gemini stays the only application provider; Anthropic stays evaluation-only (D67); no routing or fallback. The owner's own `backend/.env` is unchanged | Compat check 4/4; evaluation round 3 32/32; holdout 30/32; live UI check 6/6 complete, median about 13 s. D66's `gemini-3.8-flash` MEDIUM had a median of 56.5 s and timed out at the 90 s deadline on E04/E07 |

### D72: Security hardening for the deployment (M9c)

**Approved** under the owner's instruction of 2026-12-02 (security fixes plus a Render deployment). Source: the final review (items 6, 7 and 9; S-7, S-13 and S-14).

| ID | Decision | Tests |
|---|---|---|
| D72 S1 | **Hub names are untrusted text.** Create and rename accept only one printable line of at most 80 characters (no line breaks, tabs, control or format characters such as bidi overrides): `hubs.check_hub_name`, 422. In the model instructions every hub name is reduced to one line, capped at 80 characters and quoted as a JSON string (`agent.hub_catalog_text`), under a header saying names are data, never instructions (`HUB_CATALOG_HEADER`). County and state text is single-lined as well. Tool results carry names inside JSON | `test_crafted_hub_name_cannot_break_out_of_its_instruction_line`, `test_hub_names_are_capped_and_stripped_of_control_and_format_characters`, `test_the_instructions_say_hub_names_are_data`, `test_check_hub_name_*`, `test_create_and_rename_reject_crafted_names_with_422` |
| D72 S2 | **CSV formula injection (OWASP).** Text cells starting with `= + - @`, tab or CR get a `'` prefix, and line breaks inside them become spaces; numeric cells are unchanged. Untrusted text in `#` lines (hub names, exclusion reasons) is single-line, and a comma-separated part starting with a formula character (also inside quotes) gets the same prefix. CSV parity is unchanged | `test_csv_text_cells_starting_with_formula_characters_are_escaped`, `test_csv_numeric_cells_are_not_altered`, `test_csv_comment_lines_stay_single_line_and_formula_free`, `test_csv_export_endpoint_escapes_a_formula_hub_name` |
| D72 S3 | **Interrupted runs.** At startup (lifespan, after `init_db`), `store.fail_interrupted_runs` (one `UPDATE`) marks runs still `running` as `failed`: `ErrorCode.INTERNAL` (no contract change), `retryable: true`, "The analysis was interrupted because the server restarted before it finished. Ask again." The UI then shows the failure banner with Retry instead of "still running". Assumes one process per database | `test_fail_interrupted_runs_is_one_statement`, `test_startup_marks_runs_left_running_as_failed` |
| D72 S4 | **Fail-closed access.** `REQUIRE_ACCESS_TOKEN` (default false; `render.yaml` sets true): without `ACCESS_TOKEN`, every route except `/api/health` returns 503 "Access token not configured". `HealthResponse.access` (additive): `open`, `token_required` or `token_not_configured`; never the token | `test_require_access_token_*`, `test_health_without_key` |
| D72 S5 | **Cross-site state-changing requests (always on).** Browsers resend Basic credentials on cross-site form posts, so the token alone does not stop CSRF (the body-less `POST /api/hubs/{id}/restore` was a "simple request"). `RequestGuard` refuses POST/PUT/PATCH/DELETE with 403 when `Sec-Fetch-Site` is not `same-origin`/`none`, or, without that header, when `Origin` names a different host than `Host`; and with 415 for form content types (`application/x-www-form-urlencoded`, `multipart/form-data`, `text/plain`). The frontend already sends same-origin JSON; scripts and tests send neither header | `test_body_less_restore_is_refused_cross_site_even_with_browser_credentials`, `test_same_origin_and_non_browser_requests_pass` |
| D72 S6 | `.gitattributes`: `Dockerfile` and `*.sh` keep LF. `render.yaml` (Render Blueprint): one Docker web service, plan `0.5c-512mb` (the Starter-size paid instance), region `frankfurt` (owner, for browser latency), auto-deploy off, health check `/api/health`, a 1 GB disk at `/data`, `REQUIRE_ACCESS_TOKEN=true`; `GOOGLE_API_KEY` and `ACCESS_TOKEN` with `sync: false` (entered by the owner) | `test_render_blueprint_declares_the_service_and_no_secret_values` |

### D73: Analytical correctness fixes (M12a)

**Implemented, pending owner review** (2026-12-03). Sources: live UI QA on gemini-3.6-flash (Dallas "0.0493 %/yr", Nashville relocation), the UI review (M3) and the eval audit §7.4 (P5, P6). No contract, dependency or eval-rule change; offline only ($0; live free Census, Open-Meteo Geocoding and FEMA calls only to record fixtures).

| ID | Decision | Negative evidence (still fails) | Tests |
|---|---|---|---|
| D73 H1 | **Memphis = Memphis, Tennessee.** Place candidates are ordered eligible first, then by population (unknown last), never auto-selected; labels name the state ("Memphis, Tennessee (TN), United States"). "Memphis TN" / "Memphis Tennessee" (no comma) is retried as place + state only when the whole text finds nothing; a 4+ letter state prefix ("Tenn.") qualifies. The proposed hub name carries the Census state of the point (never the candidate's text), and a candidate whose state differs from the Census state gets a `warning` on the county check. Root cause of a non-Tennessee Memphis: every one of the ten US "Memphis" places validates (each has a county, FEMA record and weather), the list was in source order with the state only at the end of the label, and the stored name came from the client's candidate text | Ten matches still require a choice; a mislabelled candidate is flagged, not silently stored | `test_m12_memphis_candidates_*`, `test_m12_a_state_after_the_place_*`, `test_m12_the_place_text_is_searched_as_typed_first`, `test_m12_the_proposed_name_carries_the_census_state_of_the_point`, `test_m12_memphis_search_lists_tennessee_first_with_explicit_states` |
| D73 H2 | **Nashville by coordinates.** Root cause: the Census place at 36.1627, -86.7816 is "Nashville-Davidson metropolitan government (balance)", which GeoNames does not know, so the timezone check failed (and the weather check was skipped). The resolver now also searches the name without the "(balance)" note and government descriptor, then each part ("Nashville-Davidson" → "Nashville"), stopping at the first GeoNames place in the same state within 75 km (`hubs.place_hints`) | A place of that name in another state or farther than 75 km still gives no timezone | `test_m12_census_place_hints_for_consolidated_city_counties`, `test_m12_nashville_by_coordinates_validates_to_davidson_county`, `test_m12_relocate_and_add_a_hub_by_nashville_coordinates` (recorded Census, GeoNames and FEMA 47037 fixtures) |
| D73 G1 | **Arithmetic claims (D36).** A number written as a sum ("combined", "together", "a total of"), a difference ("N more/fewer … than", "higher by", "a gap/difference of") or a ratio ("N times", "Nx", "-fold", "N% higher", "twice as", "double <Hub>") must be a value the evidence holds as such: aggregate and category totals, weather totals and counts, series changes, shares, coverage, or a number from the question. It is rejected even when it happens to equal another evidence value | "0.0489" (Hail + Tornado), "0.0749 higher than" (equals Detroit's index), "5 fewer snowfall days" (34 − 29), "2.5x", "150% higher", "twice as high" | `test_m12_computed_sums_differences_and_ratios_are_rejected`, `test_m12_values_held_by_the_evidence_still_pass`, `test_m12_differences_and_totals_the_evidence_holds_pass` |
| D73 G2 | **Category totals** (`HubBreakdownContext.category_totals`) are context-only: cited, they must name their category, not list only part of its hazards before the number, and be shown by a component of their evidence (the breakdown carries them in `ResolvedTable.breakdown.category_totals`; its CSV now lists them). The live "Severe Storm … 0.0493 %/yr" sentence passes when the breakdown is shown | "Hail and Tornado together contribute 0.0493", "Severe Storm (Hail and Tornado): 0.0493", the total with no breakdown component | `test_m12_category_total_*`, `test_m12_breakdown_csv_lists_the_category_totals_it_shows` |
| D73 G3 | **P5 pronoun rank claims.** A rank claim with no hub named before it, or with a pronoun subject ("It/Its/This hub"), may also belong to the hubs of the previous hub-naming sentence and the focus hub of a cited breakdown; this only widens the hubs the sentence names. Hints quote the sentence the claim failed in | "Its index ranks 3rd of 8" (St. Louis's rank) after a Dallas sentence; "Houston leads, and Miami ranks 5th of 8"; "Dallas ranks 4th of 8" | `test_m12_p5_*` |
| D73 G4 | **P6 display-only keys** (`hub_id`, `hub_name`, `rank`, `tied_with`, `dominant_hazard`, `dominant_share`, `hazard`, `period_label`) in a component's `columns` or `sort` are dropped before validation instead of rejecting the answer (only display keys = every metric column) | Unknown keys ("loss_index") are still rejected with the valid keys listed | `test_m12_p6_*` |
| D73 P1 | **Charts.** A chart title names only plotted columns (the model's title is kept unless it names a left-out column). Left out of one axis, with a note: a different unit or measure, another hazard's FEMA frequency, or a column whose largest value differs from the first column's by more than 50×. The note says "Their values are in the table." when the answer shows a table with those columns, otherwise "…in the CSV export." | — | `test_m12_chart_title_*`, `test_m12_notes_*`, `test_m12_run_view_*`, `test_m12_chart_axes_never_mix_scales_or_hazard_frequencies` |
| D73 P2 | **FEMA frequency vs ERA5 history.** Subtitles say what each source's numbers are ("FEMA NRI December 2025 (long-term estimate, not a specific year; long-run annualized frequency over each hazard's record period)", "Open-Meteo ERA5 (modelled reanalysis history for this period)"); the registry label is "FEMA annualized frequency"; descriptions and the FREQUENCY_BASIS_DIFFERS text say long-run average over the record period vs ERA5 history for the requested period. Metric ids unchanged | — | `test_m12_subtitles_*`, `test_m12_registry_text_separates_fema_long_run_frequency_from_era5_history` |

**False-positive check:** the new grounding was run over every stored final answer in three local databases (owner dev DB copy, live UI QA, the audit's p38 database: 77 answers). One verdict changed: "Denver experienced 5 fewer snowfall days in 2024 than in 2025", a model-computed difference (true positive). A first draft also rejected "Winter hazards total 0.000695 %/yr (led by Ice Storm …)"; the subset rule was narrowed to two or more of the category's hazards listed before the number, and that answer is now a passing test case.

**Frontend follow-up (M12b):** the breakdown component does not yet render `breakdown.category_totals` (the backend has exposed it since D50). *Done in M12b: D74 U13.*

### D74: UI round (M12b): mobile, auto-scroll, selected state, icons, trace wording, composer, navigation

**Approved** by the owner on 2026-12-03 (scope frozen to the items below), including the one new frontend dependency. U8–U12 were added by the owner after review on a real iPhone; U13 is the M12a (D73) correctness follow-up, relayed by the orchestrator; U14–U18 come from the owner's local preview (desktop Chrome on Windows), relayed by the orchestrator; U19–U26 come from the owner's phone and desktop review of the deployed build (a76d516), relayed by the orchestrator (U21 chosen by the owner over token streaming).

| ID | Decision | Evidence |
|---|---|---|
| D74 U1 | **Dependency: `lucide-react` 1.86.0**, pinned exactly (`npm install --save-exact`), owner-approved. Used only through `components/Icon.tsx`: 16 px (navigation, primary actions) or 14 px (small buttons, trace rows), one absolute 1.5 px stroke, always `aria-hidden`; every control keeps its visible or accessible text name. Icons replace the hand-drawn SVGs and the text glyphs of banners, notices, trace steps and disclosure chevrons. Data-level text glyphs stay (◐ coverage chips; ✓/✗/! hub validation checks) | E2E selectors unchanged (names, roles) |
| D74 U2 | **No iOS focus zoom.** Every input, textarea and select uses the `text-field` utility (`index.css`): 16 px, or the 14 px body size only on screens >= 48rem with a fine pointer. The viewport meta keeps user zoom | J11a: every rendered field >= 16 px at 390 px (question, conversation name, hub search, hub rename, checkbox) |
| D74 U3 | **Auto-scroll.** A submitted question is scrolled into view. When its answer arrives the view follows only if the reader is still following (no upward scroll since sending, or back within 160 px of the end); otherwise a "New answer" pill (in a polite live region) jumps to it. Instant scrolling under `prefers-reduced-motion` | J12 (held answer, scrolled up: no move + pill; at the end: no pill; scrolling down dismisses the pill) |
| D74 U4 | **Hubs table follows its panel width** (container query, 50rem): wide = five fixed columns (actions column widened so the icon buttons fit); compact = one column with county, region, timezone, revision and the actions under the hub name. Hub names wrap, never truncate; no sideways scroll. Welcome region grid has three columns only from `lg`, and the hub name never gives way to the county (UI review M1/M2) | J11a/J11b at 390, 768, 1440 px (names not truncated, actions inside their cell and the viewport, no page or table overflow) |
| D74 U5 | **One selected state in the navigation:** a soft neutral fill and medium weight for the current view and the open conversation; the conversation is marked (and `aria-current`) only on the Analyst view. On touch screens the conversation rename/delete buttons are always shown | J11c |
| D74 U6 | **Self-correction in the Analysis trace**, derived on the frontend (`src/trace.ts`, no backend field): a rejected `output_repair` in a run that completed, or a rejected `tool_call`/`tool_validation` followed by a successful tool call in a run that completed, reads "self-correction" in a neutral tone with "Rejected, then corrected within the run: <reason>"; the summary counts self-corrections apart from issues. A rejection nothing fixed (e.g. a future period the model then explained), any rejection in a partial or failed run, and every error or failure stay issues. Nothing is hidden | `src/test/trace.test.ts`; J13 (injected repaired answer; real unfixed rejection; partial run) |
| D74 U7 | **Accessibility quick wins (UI review):** the "Analyzing…" live region no longer announces the seconds counter (M4); a single-hub line chart shows a one-entry legend naming the hub (M5); the follow-up suggestions are a `role="group"` (m5); "New analysis" focuses the question box (m10) | J3 legend assertion; J11c focus |
| D74 U8 | **Composer** (owner, Claude-app reference): one rounded box pinned to the bottom (sticky, `100dvh` page, safe-area padding; no jump when the keyboard opens). The question box grows to `min(40dvh, 10rem)` then scrolls; collapsed (one line) the mic and send buttons sit beside the text, expanded they sit on a row below; the fit is measured from the box and the buttons, and a collapsed box is never measured (a one-frame zero-width layout once left an empty box at full height). Enter sends, Shift+Enter adds a line; on touch keyboards return adds a line. Send is a round ArrowUp button named "Ask": disabled when empty, a spinner while pending (no cancel API). Label "Question", 16 px and dictation unchanged | J14a (pinned when fresh, pending, long and scrolled; grows, caps, buttons below; back to one line beside the buttons when shortened; one line after sending and after the answer; mutation-checked), J14c (Enter / Shift+Enter) |
| D74 U9 | **Phone navigation:** a push drawer (the workspace slides right as a rounded card that stays partly visible; tapping it or Escape closes; focus moves into the drawer and back to the menu button; closed it is `inert` and hidden from assistive technology; transform-only, instant under reduced motion) with the product name, view icons, "Recents" (icon, truncated title, time on the right, soft-fill selection) and a dark "New analysis" pill at the bottom; the desktop column uses the same styling. A floating header: a round menu button ("Open navigation") and a title pill ("AI Weather Risk Analyst" over the open conversation's title, else "Distribution network risk"), translucent with blur, under the top safe area; the content is padded below it | J11d (header, push, card edge closes, focus return), J11a/J11c (navigation through the drawer) |
| D74 U10 | **Direction and question bubbles:** `dir="auto"` on user bubbles, answer prose (paragraphs, list items, headings), suggestions, caveats, conversation titles and the question box; numbers, tables and charts stay left to right. The user's question is a right-aligned solid accent bubble (white, medium weight, one tighter bottom-right corner; white on accent is 6.9:1, AA); answers stay plain prose; a hairline separates turns. Physical right alignment, so a right-to-left question still sits on the user's side | J11d (Hebrew question: computed `rtl`, bubble at the right edge, `dir="auto"` on the box) |
| D74 U11 | **Rounder radius tokens** (`index.css`): `chip` pill, `control` 12, `panel` 18, `composer` 24; buttons, chips, suggestions and icon buttons are pills or circles. Calm, not bubbly: borders and the single accent unchanged | Screenshots at 390 and 1440 |
| D74 U12 | **Chart tooltip on phones:** contained in the chart (`allowEscapeViewBox` off, max width of the chart, pinned to the left edge on charts under 480 px, labels wrap and values never do) and dismissed by a tap outside the chart | J14b (4-series Miami vs Houston bar chart at 390 px: inside the chart, hidden after a tap outside) |
| D74 U13 | **Category totals in the breakdown** (D73 follow-up): under the loss-rate list, each category's total with the hazards it covers ("Severe Storm · Tornado + Hail + Strong Wind 0.00814"), copied from `breakdown.category_totals` in the backend's fixed category order and formatted with the loss-rate column's display rule (`format.categoryTotals`; a missing total keeps its status, D10). Not shown when the view leaves out the building-loss-rate column (no display rule to follow; the backend's "shown" check does not know this case) | `src/test/csv-parity.test.ts` (fixture totals equal the CSV '#' lines: names, hazards, order, full precision, formatted text; copy-not-compute unit test); J8 (live breakdown: displayed totals equal its CSV export). The backend parity fixture (`tests/test_presentation.py`, test only) now carries category totals |
| D74 U14 | **Enter sends on every machine with a mouse or trackpad.** The rule asked whether the *primary* pointer is coarse, which a touch-capable Windows laptop reports, so Enter added a line there. Now return adds a line only when there is no fine pointer at all (`!matchMedia('(any-pointer: fine)')`, a phone); Shift+Enter and IME composition unchanged. The decision is the pure `composer.enterSends` | `src/test/composer.test.ts` (coarse primary + fine pointer sends; no fine pointer adds a line; Shift, IME, other keys); J14c (desktop Enter / Shift+Enter) |
| D74 U15 | **Hand cursor on clickable things** (Tailwind 4's preflight leaves the arrow): base rule for enabled buttons, `[role=button]`, `summary`, links, `label[for]`, selects, checkboxes and radios; `:disabled` shows "not allowed" | J11c (New analysis `pointer`, empty Ask `not-allowed`) |
| D74 U16 | **Compact network card on Welcome:** the title with one summary line ("8 active hubs · Midwest 4 · South 3 · West 1", counts of the registry), the hubs as small pills (display name; county, state and region in the tooltip), and one line naming the two dimensions and their sources ("Physical asset risk: FEMA NRI v1.20 · Disruption exposure: Open-Meteo ERA5 (1940–present)", full names in tooltips). The model line is dropped; only a missing API key still shows, as a small warning. Loading, empty and error states kept; no model call on load | J1 (summary, pills, sources line), J7 (9 hubs after Memphis), J11a (card ≤ a third of the 844 px phone screen: 210 px), J11b (names not truncated) |
| D74 U17 | **Readable tool calls in the Analysis trace:** each tool step shows one line of what was asked ("Chicago, Detroit, Minneapolis, St. Louis · Total precipitation · last 5 years · by year"), built from the event's own arguments with the hub names and metric labels of the run's components and the shared hazard labels (an id the run does not name is made readable, never shown raw); the JSON arguments stay one click away under "Details" (QA-05/QA-09). Evidence id, cache chips, timings and status unchanged. No backend field added | `src/test/trace-summary.test.ts` (compare, rank with region/filter/limit/order, mixed periods, analyze, catalog, cut or unknown arguments); J1 (summary line, "→ E…", JSON hidden until Details) |
| D74 U18 | **Period-grouped tables pivoted for display:** a table whose rows are a plain hub × period series with one metric column (no hazards, no ranks, no repeated pair, at most 12 periods) shows one row per hub and one column per period, the metric and unit above the table (and as its caption). Cells are the component's own cells through the shared formatter (status and coverage markers kept; a missing hub-period pair shows "—", never 0); hubs and periods keep the evidence order. On phones the period columns scroll inside the card with the hub column sticky. More metrics, hazards or periods keep the long layout. The CSV stays long format, unchanged | `src/test/pivot.test.ts` (pivot, same cell objects, missing cell keeps its status, missing pair "—", every fallback); `csv-parity.test.ts` unchanged and green; J3 (Denver five years: `Hub, 2021…2025`, one row, 7.92 and 9.32) |
| D74 U19 | **Compact breakdowns by default.** A hub breakdown shows its first 4 hazards with a value (the evidence order, which is largest loss rate first), then a "Show all 10 hazards" toggle (`aria-expanded`; "Show top 4" to collapse). Not-applicable, insufficient and missing rows only appear in the full list. Nothing is recomputed: the rows are the component's own points, sliced (`display.breakdownRows`), the bar scale still spans every hazard, and the formatter is the shared one. The category totals sit under a "Category totals" disclosure, closed by default. They stay in the DOM, so the grounding "shown by a component" check is unaffected. Chart and table notes are muted; the coverage note is shorter ("Full coverage: N of each period."). The note text the backend writes (D73) is unchanged | `src/test/breakdown.test.ts` (collapsed = first 4 valued rows in evidence order, the same objects; expanded = all; short lists whole); `csv-parity.test.ts` unchanged and green; J1 (4 rows, toggle to 10, back to 4); J8 (opens the disclosure, then totals equal the CSV) |
| D74 U20 | **Nothing reads through the floating header.** Below `md` a fixed band behind the menu button and title pill fades the page colour to transparent (solid to 75 %, then fading; the height is the top safe area plus the pill; `pointer-events: none`, `aria-hidden`; it moves with the push drawer). The pill and the button are 95 % opaque | Screenshots at 390 px: text and a table scrolled under the header |
| D74 U21 | **Live progress and a gradual reveal** (owner's choice over token streaming; D70 unchanged: nothing unvalidated is shown). Backend, additive and read-only: `GET /api/conversations/{id}/progress` → `ProgressView {running, run_id?, elapsed_ms?, steps: [ProgressStep {seq, kind, status, name?, arguments?, sources[], tool_calls[], wrote_answer, duration_ms?}], hub_names, metric_labels}`, built from the conversation's latest `running` run's `run_events` (2 statements). It carries no model text, no result values or evidence ids, and no error or repair text; the POST stays synchronous and non-streamed. This amends C8's planned form (`GET /api/runs/{id}` with background execution): the UI does not know the run id while the POST is pending, and the run itself is not changed. Frontend: while pending, the question polls every 800 ms (stopping when the answer arrives, on unmount and on a failed poll) and lists the latest 4 steps (`progress.liveSteps`: "Reading the question", one line per tool call with its source and what was asked through `traceSummary`, "Writing the answer", "Checking the numbers"; a repair reads "Correcting the answer", since a repair is not always about a number); the elapsed seconds stay; a polite live region holds only the current step. A live answer reveals at paragraph level within about 1.2 s (direct answer, explanation, components, then caveats, follow-ups and panels; opacity and a 6 px rise only, so layout and auto-scroll are unaffected; instant under reduced motion); answers loaded from history render at once | `tests/test_progress.py` (steps of a FunctionModel run held at a barrier, idle, other conversation idle, 404, no answer, value, evidence id or repair text); `src/test/progress.test.ts`; J15 (`[slow]` scripted question in the E2E server only: steps before the answer, reveal, polling stops, history without reveal); the Hooks/no-stream tests unchanged and green |
| D74 U22 | **Title pill centred on phones:** the menu button is pinned left and the pill is centred on the viewport (equal side margins), at most the row width minus a button and gap on each side, so it never overlaps the button; the title and subtitle truncate | J11d (centre within 4 px of the viewport centre, clear of the button, also with a far-too-long title that truncates) |
| D74 U23 | **Floating composer:** no band behind the composer; the box is frosted (85 % surface, strong blur, soft shadow) and floats over the conversation, which shows faintly through it; only the box and its buttons take taps. It stays sticky in the flow, so at the end the last answer and its actions sit fully above it whatever height the box grows to (no padding to keep in sync). A round "Scroll to the end" button (ArrowDown, frosted) sits above it while the reader is not near the end; when an answer arrived out of view it is the "New answer" pill instead (a polite region announces it). U8 behaviour, 16 px and keyboard behaviour unchanged | J12 (Copy answer of the last answer is the element under its own centre at the end; the scroll button appears when scrolled up and returns to the end); J14a unchanged and green; keyboard-open screenshot (390 × 508) |
| D74 U24 | **In-cell bars in tables:** each value cell has a thin, faint accent bar under its number, its value relative to the largest in the same displayed column (`display.barWidths`; the pivot scales each period column on its own). Missing, insufficient-data, not-applicable, zero and negative values get no bar; rank, hub, hazard and period columns get none; never across columns (D8/D61). Decorative (`aria-hidden`); cell text, status chips and the CSV unchanged; independent of units and labels | `src/test/readability.test.ts` (widths, every D10 case, no positive value); screenshots of a comparison, a ranking and the pivot at 390 and 1440 |
| D74 U25 | **Breakdown and chart wording in words:** ranks read "3rd of 9 hubs" ("tied 3rd of 9 hubs") with a sentence in the tooltip ("Chicago ranks 3rd highest of the 9 active hubs with a value for Inland Flooding"); the header reads "Ranks 6th of 9 hubs overall"; shares read "89% of this hub's total" ("under 1% …") and only for a hazard with a value (not applicable or missing rows show their status only); one muted line explains the bars. Chart tooltips show coverage only when partial ("partial: 83 of 90 days"). Same rank and share fields, numbers unchanged; the CSV and the backend notes are untouched | `src/test/readability.test.ts` (ordinals, rank sentence and ties, shares and D10, partial coverage); `display.test.ts`; `csv-parity.test.ts` unchanged and green; before (`390-13a`) and after (`390-16`, `1440-16`) screenshots |
| D74 U26 | **Modal backdrops cover the whole window:** while an element with `aria-modal="true"` or a `:modal` dialog is open, the page is locked and the reserved scrollbar gutter dropped (`index.css`), so a fixed backdrop no longer leaves a ~15 px strip on the right; the shift happens only behind the backdrop | Measured at 1440 px with a fixed overlay: 1425 px before, 1440 px after (screenshots `1440-20a/20b`) |

### D75: Answer-quality instruction changes (M12c)

**Implemented, pending owner review.** Source: live UI QA on `gemini-3.6-flash` LOW (cloud), 2026-12-02. Only the instruction text changed (`agent.SYSTEM_RULES`); no code path, model, contract or dependency changed. The rules were merged or replaced rather than appended: 10,446 → 10,813 characters (+3.5%), 118 → 119 lines.

| ID | Decision | Tests |
|---|---|---|
| D75 | **Answer shape:** concise and decision-oriented for logistics managers. (1) The direct answer in one or two sentences as the first paragraph. (2) Components carry the data, with no row-by-row restatement; the D69 I2 "hubs the answer hinges on" rule is kept, and the duplicate threshold-section wording is merged into it. (3) Two to four insights: drivers, agreement or divergence of the two dimensions, what it means for a logistics decision. Every part of the question is answered; a recommendation question still needs every Recommendations item. (4) Up to three follow-ups in `suggestions`, not in the prose. **Repetition:** limitations go only in `caveats`, never in a caveats section of the answer; the premise check is not repeated. **Positional words:** "below", "above" and "following" are forbidden. **Precision:** never more decimals than the components show (`shown`, D49); shares as whole percentages. **FEMA vs ERA5:** FEMA frequency is labelled a modelled long-run average and ERA5 is history for a specific period; when both appear, each gets a short label and their numbers are never compared as the same measure. **Removed as duplicates:** "Show results with components… Do not repeat full tables", the closing "Answer length adapts…" paragraph (now inside the shape rules), the Recommendations "at most one extra check" (the reuse rule keeps "Proactive analysis stays welcome"), "say so when the dimensions disagree" (I4 keeps it), and the second "checked" sentence. **Examples neutralised:** eval-derived values in the edited examples (an index value, a snow-day pair, the direct-answer sentence) became placeholders or non-golden numbers. **Not done:** a deterministic "caveats header in the answer" check (it would spend the single output repair on a style issue, P1); inline citations (assessment in `docs/plans/inline-citations-assessment.md`, deferred) | `tests/test_answer_quality.py`: `test_d75_instructions_reach_the_model_with_the_answer_quality_principles` (FunctionModel run), `test_d75_existing_rules_are_preserved`, `test_d75_overlapping_rules_were_merged_not_appended` (≤ +5% length), `test_d75_instructions_contain_no_eval_specific_content` (no case ids, no golden value at display rounding, no hub names in the shape and numbers rules); the existing D69 and QA-06 instruction tests unchanged |

### D76: Evidence-only drivers and shorter answers (M12d)

**Owner-approved** (2026-12-03, from the local preview). An answer on Midwest precipitation explained values with meteorology the tools don't report ("Gulf of Mexico air masses", "jet-stream anomalies in 2024"), restated table values in prose, and added two headed sections of generic engineering advice. Numeric grounding (D36) can't catch non-numeric causal claims. Instruction text only: 10,813 → 11,056 characters (+2.2%; the D75 size bound becomes ≤ +8% of the pre-D75 text).

| ID | Decision | Tests |
|---|---|---|
| D76 | (1) Insights: **two or three** (was two to four). (2) **Drivers come only from evidence** (dominant hazard, shares, metrics); never explain values with weather mechanisms or events the tools don't report. (3) **Recommend actions only when asked what to do**; a recommendation question still needs every Recommendations item. (4) Headed sections only for a multi-part question. (5) Weather answers name "modelled ERA5 history" in a short phrase in the answer, not only in caveats: the D75 "limitations only in caveats" rule otherwise moved it out of the answer (E03 failed once). (6) As few components as answer the question (usually one, at most two); a hub breakdown only when the question is about that hub (owner phone QA: "most at risk?" showed a ranking plus two full breakdowns); targeted eval E01/E04/E05/E07/E10: 5/5, $0.12. Display-side companions: compact breakdowns (D74 U19); grouped tables are pivoted (hub × period), D74 U18. **Eval (gemini-3.6-flash LOW):** 16 cases ×1 with (1)–(4): 14/16, $0.27 (E03 ERA5 mention, E02 coastal flood); after (5): E03 2/2, E02 1/2 (the known metric-choice variance, aggregate Flood instead of per-hazard; also seen before D76), $0.05 | `tests/test_answer_quality.py` (principles reach the model; size bound ≤ +8%) |

### D77: Hubs page and US-only autocomplete search (M12e)

**Implemented, pending owner review** (2026-12-03). Source: the owner's request for the Hubs page and location search, and phone QA ("AS" / "Ar" listed Malaysia, Czechia, Mauritania, Sweden, India, each "Outside the United States"; nine hubs as tall cards with three full-width buttons each; a pre-D73 "Memphis, MI" hub in the deployed data). No contract, dependency, paid service or AI call; existing `/api/hubs/resolve` and `/api/hubs/validate` only. Free Open-Meteo Geocoding calls only to record fixtures.

| ID | Decision | Negative evidence (still not done) | Tests |
|---|---|---|---|
| D77 S1 | **US places only.** The resolver asks Open-Meteo Geocoding with `countryCode=US` (`GeocodingClient.geocode_place(..., country_code=)`, outbound HTTP still only in `sources/`), 20 results. Ranking: eligible first, populated places (GeoNames `PPL*`/`ADM*`) before airports, parks, dams and peaks, names starting with the typed text (accent-, case- and "Saint"/"St."-insensitive) before alternate-name matches, then population (D73 H1 order kept within each group). The D73 place + state retry and the Nashville place hints are unchanged. A non-US candidate posted by a client still fails the country check | Toronto, Ontario is no longer offered at all (test uses the M7 recording as a posted candidate) | `test_m12e_the_search_asks_for_us_places_only`, `test_m12e_two_letters_with_no_us_place_is_an_empty_list`, `test_m12e_a_partial_name_lists_us_places_eligible_populated_and_largest_first`, `test_m12e_memphis_and_nashville_stay_first_with_the_us_only_search`; D73 tests unchanged and green |
| D77 S2 | **Common misspellings.** Open-Meteo matches name prefixes only (recorded: "nashvile", "chicgo", "cincinatti", "pheonix" return nothing; "dalas" returns only "Dalasuga Island"). When the whole name (after the D73 state split) finds no populated place starting with the text, the resolver searches at most two shorter prefixes (the first half of the text, then the first three letters; 100 results) and keeps places within an optimal-string-alignment distance of 1 (≤ 5 letters), 2 (≤ 9) or 3, plus the original results that start with the text (e.g. an airport), ordered by distance then population; if no near spelling exists the original results stay. Verified live through the resolver: memphs, houstn, denvr, seatle, atlnta, dalas, miama, clevland, tuscon, albuquerqe, new yrok, kansas cty, sacremento, nashvile, chicgo, cincinatti all list the intended city first | A mistake in the first three letters is not corrected ("pheonix" → only the real places named Phenix); nicknames ("Philly" → Philby, IA) are not matched; "saint louis" lists Saint Louis Park, MN first (GeoNames names the city "St Louis"; "St. Louis" and "st louis" work); a misspelled city that is not among the 100 largest matches of its prefix is missed | `test_m12e_common_misspellings_find_the_city_through_a_shorter_prefix` (nashvile, chicgo, cincinatti, dalas), `test_m12e_a_misspelling_and_a_state_combine`, `test_m12e_a_mistake_in_the_first_letters_is_not_corrected`, `test_m12e_no_near_spelling_gives_an_empty_list_after_two_retries_at_most`, `test_m12e_spelling_helpers` |
| D77 U1 | **One search dialog for Add and Relocate** (`HubLocationDialog.tsx`, native modal `<dialog>`; full-height sheet below 640 px with the input at the top, results scrolling under it and the attribution small at the bottom; compact panel above). Popular US cities before typing (a static list of 8 that runs the normal search). Place names autocomplete from 3 characters after 350 ms; the previous request is aborted and a sequence number drops any stale response (`src/hubSearch.ts`). 6 results, then "Show N more". Each result shows only "City, ST · County". Text starting with a digit (addresses, coordinates, ZIP codes) is searched only with Enter or Search. Loading (spinner, previous results dimmed), empty and error (Try again) states. ARIA combobox + listbox; arrows, Enter, Escape (leaves the list first, then closes). Choosing a result runs the seven checks; nothing is stored before Activate / Apply | — | `src/test/hubSearch.test.ts` (debounce, stale response, aborted error, explicit search, 6 + more, result text; 10 tests); J7, J7c, J7c-m |
| D77 U2 | **Hubs table:** Location (name, "County, ST" muted), Region, a "⋯" menu (Rename, Relocate, Archive; Restore for archived hubs; Archive disabled with its reason on the last active hub). The menu is a button with `aria-haspopup="menu"`; focus moves into it, arrows/Home/End move, Escape and choosing return focus, an outside click, scroll or resize close it; it is drawn in a portal and kept inside the viewport (flips up near the bottom). Coordinates, county FIPS, timezone and revision open in a details row (`aria-expanded`). Header: title + Add hub, then the count + Show archived. Below a 32rem panel the Region column collapses to zero width (not `display: none`, so the full-width rows keep three columns) and the region joins the muted line | — | J7b (Restore from the menu), J7c (headers, details, menu keyboard), J7c-m (390 px: row ≤ 72 px, bottom menu inside the viewport, no sideways scroll), J11a/J11b (menus inside their cells at 390/768/1440) |

**Deployed "Memphis, MI" hub:** the new search lists "Memphis, TN · Shelby County" first for both "mem" and "memphis" (recorded US-only responses; J7 and J7c assert it), so the owner can relocate that hub from its "⋯" menu. The deployed data was not touched.

### D78: Alerts page UX (M12f)

**Implemented, pending owner review** (2026-12-03). Source: the owner's request to make the Alerts page a risk monitoring dashboard rather than a diagnostic screen. Focused UI/UX change on the existing monitoring engine: no new alert rule, notification channel, AI call, dependency or infrastructure; detection logic, thresholds, alert history and coverage warnings unchanged.

| ID | Decision | Tests |
|---|---|---|
| D78 A1 | **Summary strip:** monitored hubs (distinct hubs in the rules' current rankings), active rules (with "N not compared"), new alerts (the alerts of the latest check: same stamp as the latest `last_checked_at`) and last checked. Only counts of what `GET /api/alerts` returns; no acknowledgement state is invented (none exists) | `src/test/alerts.test.ts`; J10a |
| D78 A2 | **One headline per state** (`role="status"`): not started, "Monitoring started" (baseline: changes appear after the next check), "No changes", "N changes in the last check" with counts by kind, "Nothing could be compared"; notes for rules not compared (source failure: last good data kept, no alert), rules that could not be checked, and partial data. A failed check request shows "The check failed" (`role="alert"`) and keeps the last good data on screen | `src/test/alerts.test.ts` (one test per state); J10a, J10b |
| D78 A3 | **Recent changes** lead the page: the latest check with changes in full (risk changes first), each with the kind, hub, metric, previous → new value through the shared formatter (`CellText`), rank "8th of 8 → 9th of 9", a plain reason and the time; "New" marks the latest check; older checks behind "N earlier changes" (nothing dropped). Kinds: risk change (own value), data change (status or coverage: never a risk change), ranking change (other hubs' values moved it), network change (hubs added or removed), hub updated (revision only) | J10a |
| D78 A4 | **Network vs risk (backend, additive):** a `rank` alert whose own value and status did not change carries `rank_cause` (`hub_set` when the hub keeps its place among the hubs ranked in both snapshots and no hub above it gained or lost its rank, i.e. only hubs joining/leaving moved it; `other_hubs` when the hub set is unchanged; `mixed` when both) and the names of the hubs that joined or left (`hubs_joined`, `hubs_left`). Derived after detection in `alerts.compare_snapshots`; which alerts are raised is unchanged. Events stored before D78 load with no cause and read "Rank moved … Its own value did not change." | `test_d78_*` (6 backend tests); J10a ("Rank moved from 8th to 9th because Memphis, TN was added") |
| D78 A5 | **Plain wording:** "Baseline set" → "Monitoring started"; "Last good snapshot" → "Current ranking", collapsed by default ("Show current ranking (8 hubs)"); each rule has a one-line `description` in `backend/alerts.json` (additive `AlertRule.description`; not part of the fingerprint, so no new baseline); not-compared and error reasons lead with a plain sentence, then the source's reason; partial coverage reads "All 8 hubs have data for 83 of 90 days. ERA5 weather history is published about 5 days late, or some days are missing; missing days are left out, never counted as 0." (counts copied, no arithmetic), and the 83/90 chips stay in the ranking | `src/test/alerts.test.ts`; J10b |
| D78 A6 | **Monitoring mode stated from the configuration:** "Manual checks. Checks run when you press Check now. No automatic schedule is set up in this app; an external scheduler can trigger the same check." The app has no internal timer (architecture §12 "Not built"); `POST /api/alerts/check` stays the webhook for an external scheduler | J10a |
| D78 A7 | **Layout:** D74 tokens (panel radius, pill chips and buttons, lucide icons through `Icon.tsx`); summary tiles in two columns on phones and four from `sm`; change rows stack on phones; no sideways scroll at 390 px | J10c (390 px: tiles and Check now inside the screen, both rankings opened, no overflow); screenshots at 390 and 1440 |

## Open owner decisions

These are the only items that still need the owner:

1. ~~**Authorise the implementation phase**~~: **approved by the owner on 2026-12-02**, including the minimal paid Gemini calls in M0 and during development.
2. ~~**Development-workflow setup**~~: **approved and done (2026-12-02).** See [dev-workflow.md](dev-workflow.md) and `docs/progress-log.md`.
3. ~~**Persistence schema confirmation (C2 + C10 + C11).**~~ **Approved by the owner on 2026-12-02.**
   - Tables: `conversations`, `runs`, `run_events` (one table for trace events and evidence), `source_cache`, and `hubs` (needed by D26).
   - Additions: a `summary` column and the listed indexes on `run_events`.
   - Schema evolution through `PRAGMA user_version` migrations; no ORM and no Alembic.

   Full detail is in [architecture.md](architecture.md) §6 and [dev-workflow.md](dev-workflow.md) §6.
4. **Optional working practices:** a small GitHub Actions check (Linux compatibility) and a pull request per milestone for ChatGPT review. Both are the owner's choice.
