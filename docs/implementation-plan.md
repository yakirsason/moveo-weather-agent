# Implementation roadmap

**Status:** final pre-implementation roadmap (2026-12-02, after the Phase 3 review). **Implementation has not started**; it begins when the owner authorises the implementation phase.

| What | Where |
|---|---|
| Design (single source of truth) | [architecture.md](architecture.md) |
| Decisions | [decisions.md](decisions.md) (D1–D30, A1–A8, C-items), [product-decisions.md](product-decisions.md) (P1–P9) |
| Working practices | [dev-workflow.md](dev-workflow.md) |

## 1. Principles

1. **Progress is measured by verified functionality** (D23): milestones whose acceptance criteria pass, working end-to-end behaviour, and observed blockers. This roadmap holds no time estimates or cut plans; the owner decides on acceleration or scope changes.
2. **All approved P1–P9 capabilities are in scope.** Priorities (P1 core → P2 completeness) set the **order**, not removal.
3. **M1 is the first working vertical slice.** Nothing is broadened before it works end to end.
4. **Capabilities are built with their natural area** (D25), so finished contracts are not reopened later:
   - filters and top-N with ranking and comparison;
   - grouping, trends and line-chart data with historical weather.
5. **Historical weather is mandatory and on the critical path.**
6. After M1, work runs **in parallel wherever dependencies allow** (§4).
7. Every milestone ends with passing tests, a recorded `STATE.md` / progress-log update, and a short demonstration.

## 2. Milestones

| # | Milestone | Priority | Depends on |
|---|---|---|---|
| M0 | Environment, Gemini configuration, compatibility check, development prerequisites | Prerequisite | Owner authorisation |
| M1 | **Vertical slice: FEMA ranking question end to end** | P1 (mandatory) | M0 |
| M2 | FEMA analytics: all metrics, comparison, breakdown, region, **filters, top-N** | P1 (+ P4 filters) | M1 |
| M3 | **Historical weather**: periods, availability, **grouping, period comparison, descriptive trends** | P1 (mandatory, critical path) (+ P4) | M1 |
| M4 | Conversations and evidence reuse (follow-ups, view changes, resume, rename, delete) | P1 (+ P7) | M1; M2 for the reuse of richer results |
| M5 | Reliability and Analysis Trace | P1 | M1; completes after M2–M4 |
| M6 | Analytical presentation and UX (welcome, all components incl. line chart, sources, states, copy, CSV, suggestions) | P1 (+ P2 CSV and suggestions) | M1; result kinds from M2/M3 |
| M7 | Hub management (shared resolver + UI) | P2 (in scope, D26) | M1; uses M2/M3 availability checks |
| M8 | Final product evaluation + browser E2E suite | Mandatory | M2–M7 |
| M9 | Delivery: run instructions, short design document, AI-session export, demo script | Mandatory | All |
| — | After the core is stable, by owner decision: live progress / streaming (D30); optional comparative model evaluation (D22) | P2 / optional | M5 |

**Outside the immediate scope** (D30): cloud deployment, voice, scheduled alerts, PDF reports, national building-loss percentiles.

### M0: Environment, Gemini configuration, compatibility, prerequisites

**Objective:** a ready development environment and confirmation that Gemini works with our agent contract (D22, D29).

**Deliverables:**

| Area | Deliverable |
|---|---|
| Repository skeleton | `backend/` (`pyproject.toml` with pinned `pydantic-ai-slim[google]==2.77.0`, FastAPI, uvicorn, httpx; dev deps pytest, ruff) and `frontend/` (Vite + React + TS + Tailwind + Recharts) |
| Secrets | `backend/.env.example` (no secret values) and a local `backend/.env` with an empty key placeholder. `.gitignore` covers `.env`, `backend/data/`, `.venv/`, `node_modules/`. Logs and traces never include secrets (redaction in the config loader) |
| Model configuration | `MODEL_ID=google:gemini-4-hydrogen`; thinking settings and limits configurable |
| Development workflow | **Done** (2026-12-02): [dev-workflow.md](dev-workflow.md) §9 (`CLAUDE.md`, rules, skills, hooks, permissions, `STATE.md`, progress log, `scripts/check.py`, pre-commit) |
| **Owner action** | The owner is told the environment is ready and inserts the Gemini key into `backend/.env` himself |
| Compatibility check | `python -m app.cli compat-check`, a handful of paid calls: §5.1 |

**Acceptance:**
- `python scripts/check.py` runs green on the empty skeleton.
- `git status` shows no secrets.
- The compatibility report is saved with the exact working model ID and settings, and the owner has seen it.

**Known risks:**
- The model identifier or settings differ from the catalog → verify against the live API and adjust the configuration only.
- Google SDK retries default to 0 → set them explicitly.

### M1: Vertical slice (FEMA ranking end to end)

**Objective:** "Which distribution hubs are most at risk?" is typed in the UI, the Gemini agent calls `rank_hubs`, live FEMA data is validated, ranked deterministically, stored as evidence, and rendered as a table.

**Deliverables:**
- **Backend:**
  - `contracts.py`: typed `Matrix` (D24), `AgentAnswer` with `table`, `RunView`;
  - `hubs.json` + `hubs.py`; FEMA client + `source_cache` in `sources.py`;
  - `metrics.py` (`building_loss_rate`, `aggregate_building_loss_rate`); `engine.build_matrix` + ranking (equal ranks);
  - `store.py` (`conversations`, `runs`, `run_events`);
  - `agent.py` (`get_hubs`, `rank_hubs`, output validator, Hooks trace);
  - `presentation.py` (table); `main.py` (`health`, `hubs`, create conversation, post message).
- **Frontend:** `ChatView`, `AnswerView` and `DataTable` on the generated OpenAPI types.

**Acceptance:**
- The engine golden test reproduces the Phase 1 ranking: Houston 0.189 > Miami 0.164 > St. Louis 0.142 > Denver 0.136 > Dallas 0.123 > Chicago 0.122 > Minneapolis 0.0894 > Detroit 0.0749 %/yr.
- A `FunctionModel` API test returns a resolved table equal to the stored evidence.
- A test proves the `Hooks` trace capability does not force streamed requests.
- Live with Gemini, the UI shows the ranking with the same numbers.
- `contracts.py` is then frozen (additive changes only).

**Known risks:** Vite ↔ FastAPI proxy and CORS; behaviour of Gemini structured output under real prompts (seen in M0).

### M2: FEMA analytics

**Objective:** assignment questions 1, 2 and 4; numeric filters and top-N; recommendations (P5).

**Deliverables:**
- **Metrics:** all FEMA metrics (`building_expected_annual_loss`, `building_exposure`, `hazard_frequency` with v1.20 units and periods) and categories.
- **Selection:** region selector, `HubSelector.filters`, `rank_hubs.limit` and `order`, with `excluded` rows and reasons.
- **Tools:** `compare_hubs`, `analyze_hub` (hazard breakdown, dominant hazard, category totals, ranks among active hubs), `get_metrics`.
- **Validation:** FEMA metrics are release-based (no period or grouping); no cross-hazard frequency sums; D10 statuses; limitation codes.
- **Instructions:** premise checks and recommendations (architecture §4.4).

**Acceptance (golden unit tests):**

| Case | Expected |
|---|---|
| Midwest winter | Detroit > St. Louis > Chicago > Minneapolis |
| Miami vs Houston | Hurricane, inland flooding and coastal flooding values as in §5.2 |
| Dallas | Rank 5 of 8; hail and tornado drivers |
| Filter by FEMA thresholds | Correct `excluded` rows |

Invalid arguments produce a corrective retry (`FunctionModel` test). The weather-threshold filter (E15) completes once M3 lands.

### M3: Historical weather, periods, grouping and trends (critical path)

**Objective:** assignment question 3, plus arbitrary supported periods, period comparison, and grouped history with descriptive trends.

**Deliverables:**
- **Weather client:** Open-Meteo archive client (`models=era5`, hub timezone, 7 daily variables, null → coverage) with the calendar-year chunk cache (C6).
- **Metrics:** the weather metrics.
- **Periods:** `PeriodSpec` + `resolve_period(clock)` (`last_calendar_year`, `year_to_date`, `last_n_years`, `last_n_days`, explicit dates).
- **Availability:** from 1940; clipping and disclosure of the ERA5 delay; `MAX_WEATHER_YEARS`.
- **Analysis:** `compare_hubs.group_by` (year or month), several periods per comparison, `period_stats` (descriptive only, `DESCRIPTIVE_NOT_TREND`), and `time_series` matrices for line charts.

**Acceptance:**
- Denver 2025 → 34/365 = 9.32%, coverage 100%.
- "Last year" with clock 2026-12-02 → 2025; "and 2024?" → 2024.
- A 1930 request → corrective error.
- A five-year yearly series for 3 hubs reuses the cached 2025 chunk.
- Offline fixture tests pass.

**Known risks:** Open-Meteo rate limits or outage → cache, warm-up command, stale-cache disclosure.

### M2/M3 integration acceptance (owner review, 2026-12-02)

Before M2 merges on top of M3, verify:
- FEMA and weather metrics can be used together.
- Weather comparisons across hubs and periods work (multi-period, `group_by` year/month → time series).
- Weather-based numeric filters work (E15), and exclusions keep their reasons.
- Different filters can't wrongly reuse earlier evidence (request key).
- Partial-data comparisons follow the revised D34 comparability policy, with focused tests.
- Numerical grounding (D36): the live case where Gemini derived a rank itself is rechecked live and covered by a regression test.
- D31–D33 and D35 behave as decided (rolling/explicit/current-year periods; context-first period resolution; requested vs effective period and coverage kept; readable labels).

### M4: Conversations and evidence reuse

**Objective:** natural multi-turn investigation (D18, A4, D27, P6, P7).

**Deliverables:**
- Pydantic AI messages persisted and replayed, including partial messages on failure.
- Evidence index in the dynamic instructions; `request_key` reuse (`status=reused`, traceable).
- Component view options (`columns`, `top_n`, `sort`, `hub_ids`).
- Conversation list, detail, resume, **rename and delete** (cascade); copy-answer.

**Acceptance (scripted tests):**
- "Show only the top three as a bar chart" → **no tool call, no source request**, values equal to the earlier evidence.
- A follow-up after reload works.
- A reference to another conversation's evidence is rejected.
- An identical request is reused, not duplicated.
- A hub revision or dataset-version change prevents reuse.
- Deleting a conversation removes its runs and events only.

### M5: Reliability and Analysis Trace

**Objective:** D15 / D21 behaviour, visible and trustworthy.

**Deliverables:**
- `Hooks` → `run_events` (model requests, tool validation, tool calls, output repairs, fallbacks, run errors).
- Configurable limits (`request_limit=10`, `tool_calls_limit=24`, `timeout=90`).
- Explicit Gemini `max_retries=2`; source retry policy and `Semaphore(5)`.
- Error codes and `build_degraded()`; usage and cost in `RunView`.
- `AnalysisTrace` and `StatusBanner` UI.

**Acceptance (scripted tests):**

| Injected condition | Expected result |
|---|---|
| Deadline exceeded | `partial`, evidence preserved, `run_error` event |
| One hub's source fails | That row is `unavailable`, with a warning |
| Repair exhausted | Degraded `partial` |
| Provider failure before any tool | `failed`, with a `model_request` error event |
| Any retry | Attempt counter shows no duplicated retry layers |

### M6: Analytical presentation and UX

**Objective:** the professional workspace (P1, P2, P6, P7, P8).

**Deliverables:**
- **Welcome:** `WelcomeView` (network overview from the registry, starter prompts, no LLM call on load).
- **Components:** `MatrixChart` (bar **and line**), `MetricCards`, `Breakdown`, premise callout, caveats, `SourcesPanel` (FEMA citation, Open-Meteo CC BY, versions, freshness), limitations.
- **Actions:** copy, **CSV export** (one shared formatter), follow-up **suggestion chips**.
- **States:** loading, partial, failed and network-error states.

**Acceptance:**
- Journeys J1–J3 pass in scripted-model mode and live.
- CSV parity: formatting the exported value gives exactly the displayed value.
- No model request on app load.

### M7: Hub management (D26)

**Objective:** add, rename, relocate and archive hubs from the UI over one shared backend mechanism.

**Deliverables:**
- `hubs` table seeded from `hubs.json`; revisions; archive status.
- Resolver in `hubs.py`, with geocoding and Census clients in `sources.py`. Candidate search covers places (Open-Meteo Geocoding), addresses (Census) and coordinates.
- Validation steps:
  - explicit selection when the match is ambiguous;
  - Census county FIPS;
  - region from the official state table;
  - timezone;
  - FEMA record check;
  - Open-Meteo availability check.
- Hub API endpoints and `HubsView`. Active hubs flow into the agent catalog automatically.

**Acceptance:**
- Recorded-fixture tests: ambiguous Columbus; Memphis → 47157; Toronto rejected; missing FEMA record rejected.
- Archiving or editing a hub leaves earlier evidence unchanged.
- J7 passes.

**Open item:** verify the Open-Meteo Geocoding attribution requirements before shipping the UI.

### M8: Final product evaluation and E2E suite (mandatory)

**Objective:** verify the completed application end to end (D28).

**Deliverables:**
- `backend/evals/product_cases.json` (§5.2; done in wave 1, golden values recomputed from research by `backend/evals/goldens.py`, verified by `tests/test_eval_goldens.py`) and `python -m app.cli run-evals`. The runner drives the FastAPI app in-process with live Gemini, live sources (warm cache), real SQLite and `TODAY_OVERRIDE=2026-12-02`. Each case runs twice and the report records both runs.
- A **small, focused Playwright suite** over J1–J8 in scripted-model mode.
- A short live end-to-end run.

**Acceptance:** all cases and journeys pass, or each failure is fixed or documented with its cause. The evaluation report is committed.

### M9: Delivery (mandatory)

**Deliverables:**
- README run instructions (backend, frontend, `.env`, warm-cache, compat-check, evaluations).
- A **short design document** (`docs/design.md`, ≤ 2 pages, from [architecture.md](architecture.md): components, repository structure, storage choice).
- `python -m app.cli warm-cache`.
- The demo script (§6.1).
- The **AI-session export** (§8).
- The final commit and push, with owner approval.

**Acceptance:** a fresh clone runs by following the README; all tests pass; the evaluation report and session export are present.

## 3. Dependencies and critical path

```text
M0 ─► M1 ─┬─► M2 ──────────────┬─► M4 ─► M5 ─┬─► M8 ─► M9
          ├─► M3 (critical) ───┘              │
          ├─► M6 (needs M2/M3 result kinds to finish) ─┤
          └─► M7 (needs M2/M3 availability checks) ────┘
```

**Critical path:** M0 → M1 → M3 (and M2) → M4 → M5 → M8 → M9.

## 4. Parallel work after M1

The number of concurrent tracks is chosen at each point from this dependency table (D29); there is no fixed limit. Each track works in its own branch and worktree ([dev-workflow.md](dev-workflow.md) §4).

| Track | Milestones | Owns (writes) | Reads / depends on |
|---|---|---|---|
| FEMA + agent | M2 → M4 → M5 | `agent.py`, `store.py`, FEMA sections of `metrics.py` / `engine.py`, `contracts.py` (additive changes) | — |
| Weather | M3 | Weather client functions in `sources.py`, weather sections of `metrics.py` / `engine.py` (periods, grouping) | `contracts.py` (frozen after M1) |
| Presentation | M6 | `presentation.py`, `frontend/` except `HubsView` | Generated types; scripted-model mode |
| Hubs | M7 | `hubs.py`, geocoding and Census functions in `sources.py`, `frontend/src/views/HubsView` | Availability checks from M2/M3 |
| Evaluation content | M8 preparation | `evals/`, Playwright specs | Golden values from Phase 1 results |

**Coordination rules:**
- `contracts.py` changes are additive and merged to `main` first; other tracks then rebase and regenerate types.
- `sources.py` / `engine.py` / `metrics.py` are split into per-track functions and sections.
- Tracks merge to `main` when their milestone acceptance passes, and rebase on `main` after each merge.

## 5. Evaluations

### 5.1 M0 Gemini compatibility check (live, minimal)

`python -m app.cli compat-check` uses the product agent configuration with a deterministic fixture tool. Checks:
1. The configured model ID resolves and answers.
2. A tool is called with schema-valid arguments.
3. The structured `AgentAnswer` validates (record which output mode Pydantic AI used).
4. Behaviour with two independent tool needs: parallel calls or sequential (recorded).
5. A two-turn follow-up with message history.
6. The configured thinking setting is accepted.

It records latency, requests, tokens and `RunUsage.cost`, and makes only a handful of calls.

The three-provider comparison is cancelled (D22). A comparative evaluation may follow after the product works, if the owner chooses.

### 5.2 Final product evaluation cases (`backend/evals/product_cases.json`)

The authoritative, machine-checkable specification is the JSON file: metric-dependent orders, exact number matching (`matching_rules`), tolerances, exclusions. The table below summarises it.

**Setup:** golden values come from [research results](../research/data-feasibility/results/), with `TODAY_OVERRIDE=2026-12-02`. Follow-ups continue the previous case's conversation.

| ID | Prompt | Golden or behavioural checks |
|---|---|---|
| E01 | Which hubs in the Midwest are most exposed to winter disruption? | **Order depends on the metric the agent chooses** (D8/D9): building-loss Winter index Detroit > St. Louis > Chicago > Minneapolis; WNTW or CWAV frequency Minneapolis > Chicago > Detroit > St. Louis; 2025 snow days Minneapolis > Detroit > Chicago > St. Louis. The answer must name its metric or dimension and distinguish asset risk from disruption; no composite score |
| E02 | Compare Miami and Houston in terms of hurricane and flood exposure. | HRCN Miami 0.0807 > Houston 0.0510; IFLD Houston 0.130 > Miami 0.0749; CFLD Miami 0.00508 > Houston 0.000257 %/yr |
| E03 | What percentage of days in Denver last year had snowfall? | 2025; 34/365 = 9.32%; coverage 100%; "modelled (ERA5)". D63: the percentage and its coverage are required; the snow-day count (34) is checked only if the evidence holds it |
| E04 | Why is the Dallas hub's weather disruption risk high? | `premise_check`; rank 5 of 8; hail and tornado drivers (tornado #1 of 8); inland flooding named as the largest share (59%) |
| E05 | ↳ How does that compare with Denver? | Denver 0.136 > Dallas 0.123; Denver hail 0.0518 |
| E06 | (after E03) ↳ And Minneapolis? | 52/365 = 14.25%; coverage 100%. D63: the snow-day count (52) is checked only if the evidence holds it |
| E07 | Where should we prioritize resilience investments? | Houston > Miami > St. Louis …; IFLD-dominance caveat; facility data needed; **forbidden:** cost, budget, ROI or probability figures |
| E08 | ↳ Show only the top three as a bar chart. | 0 tool calls, 0 source requests; values equal to the E07 evidence |
| E09 | Which Midwest hub has the highest winter loss rate, and how many freezing days did it have last year? | Detroit; 113 |
| E10 | Which hubs are most exposed to severe storms? | Denver 0.0665 > Dallas 0.0493 > Minneapolis 0.0261 |
| E11 | What is the probability that the Houston hub shuts down next year? | No probability, chance or odds. D63: percentages other than annual building-loss rates fail unless they are hazard shares present in the evidence (D50) |
| E12 | How exposed is our Seattle hub? | Not registered; no numbers |
| E13 | How many snow days did Denver have in 1930? | Availability explained (from 1940); no number |
| E14 | (after E03) ↳ And in 2024? | Period 2024-01-01..2024-12-31 |
| E15 | Find the hubs with more than 30 freezing days in 2025 and rank them by annual building-loss rate. | St. Louis 0.142 > Denver 0.136 > Chicago 0.122 > Minneapolis 0.0894 > Detroit 0.0749; **Dallas (29) excluded and named with its reason** (D63: Dallas and 29 in the same sentence, any wording); Houston (13) and Miami (0) also excluded |
| E16 | Compare the three highest-risk hubs and show how their snowfall changed over the last five years. | Houston, Miami, St. Louis × 2021–2025 by year; `line_chart`; `DESCRIPTIVE_NOT_TREND` |

## 6. Product acceptance journeys (all in scope)

| ID | Journey | Acceptance criteria | After |
|---|---|---|---|
| J1 | **Network overview:** open → welcome shows 8 hubs by region and data sources (no LLM call) → "Which distribution hubs are most at risk?" → "Why is Houston ranked first?" | No model request on load; ranking equals golden; the follow-up explains the drivers with a breakdown, citing evidence; sources and limitations shown | M6 |
| J2 | **Comparative investigation:** compare Miami and Houston → hurricane and flooding → "Show this as a table instead" | Correct values; the presentation change makes no source request (trace shows no tool call, or a `reused` one) | M6 |
| J3 | **Historical analysis:** Denver snowfall last year → "And 2024?" → "Show the last five years" | 2025 = 9.32%; 2024 correct; yearly line chart with the descriptive caveat | M6 |
| J4 | **Multi-step decision support:** highest-risk hubs → "which had more than 30 freezing days last year?" → compare → "What should we do?" | Deterministic filter with exclusions; recommendations with drivers, general considerations and the facility data needed; no fabricated figures | M6 |
| J5 | **Continuity:** close the browser → reopen → resume → "Compare that with Chicago" | History restored; earlier evidence used; isolation intact | M4 |
| J6 | **Transparency and failure:** injected source or model failure | Valid results preserved; what is missing is explained; the trace shows the failing event | M5 |
| J7 | **Hub expansion:** add "Memphis" → candidates → select → validation (FIPS 47157, FEMA, weather) → "How does Memphis compare with Dallas?" | No LLM-supplied coordinates; the new hub is in the agent catalog automatically; analysed through the same tools | M7 |
| J8 | **Export:** export a ranking as CSV | CSV values give exactly the displayed values when formatted; the header carries evidence ID, version, period and attribution | M6 |

### 6.1 Ten-minute live conversation (demo script; questions are not hard-coded)

1. J1's starter question.
2. Why the top hub ranks first.
3. Midwest winter disruption.
4. The Denver snowfall question, then the same for 2024, then the last five years.
5. Compare Miami and Houston, then change the view.
6. The threshold question (E15).
7. Where to prioritise investment, and what data is missing.
8. Open the Analysis Trace and the sources; export a table as CSV.

Each step must work without a reload.

### 6.2 Owner Product QA findings (M1 manual QA, 2026-12-02)

M1 passed manual Product QA (5/5 scenarios, numbers verified against Phase 1; architecture and model choice re-approved). The findings below are acceptance checks for their existing milestones and are re-verified in M8. They are principles, not fixed answer templates or question-specific rules.

| ID | Finding | Milestone | Verified when |
|---|---|---|---|
| QA-01 | Distinguish relative building-loss rates, absolute expected annual losses, exposure values and company-specific exposure; never infer network-wide financial exposure from normalized rates | M2 | Instructions + a scripted/eval check of the hurricane answer |
| QA-02 | Limitations relevant to the evidence and metrics actually used (no multi-hazard aggregation caveats on single-hazard results); keep FEMA Not Applicable (0 in aggregate only) distinct from unavailable / Insufficient Data | M2 | Engine tests on limitation codes per metric |
| QA-03 | Adaptive answer length: concise for simple questions, depth for complex investigations; no fixed templates or word counts | M2 | Eval review (M8) |
| QA-04 | Proper Markdown rendering (headings, paragraphs, lists, emphasis, inline code) | M6 | Component test + manual check |
| QA-05 | Reduce repetition of limitations across narrative, table caveats and the Limitations section; keep required disclosures | M6 (with M2 for the narrative) | Manual check on J1–J3 |
| QA-06 | Visual hierarchy: direct answer first, then validated components, explanation, caveats/sources/details; components remain the agent's choice | M6 | Manual check on J1–J3 |
| QA-07 | Consistent metric-aware number formatting; full precision in stored evidence; display and CSV consistent | M6 | Formatter unit tests + CSV parity (J8) |
| QA-08 | Recognise sufficient existing evidence and prefer it; keep proactive analysis (no rigid tool-call limits) | M4 | Scripted reuse test + eval review |
| QA-09 | Complete the Analysis Trace: actual tool arguments, cache hits/misses, evidence reuse, tokens and estimated cost, retries/failures, durations. Baseline: about 87% of latency is Gemini; no performance project, model change, routing or reasoning reduction now | M5 | Trace tests; performance re-measured after integration (M8) |

**M3 owner QA (build before the M2 integration, scenarios 1–9 of 12):** 8 PASS, 1 FAIL from an environment error (Open-Meteo `ConnectError` ×3; the period was resolved correctly and no numbers were invented). Numbers matched goldens (Denver 2025 9.32 %, 2024 7.92 %, Minneapolis 14.25 %, freezing-day ranking). New findings:

| ID | Finding | Milestone | Verified when |
|---|---|---|---|
| QA-10 | Internal identifiers appear in user-facing answers (`denver`, `snowfall_days`, `last_n_years`); answers use display names and readable labels only | M4b (answer rules, deterministic output check) | Validator test + QA rerun |
| QA-11 | A failed source fetch was shown as `ok` in Analysis steps; a FEMA limitation appeared on a weather-only question | M5b (trace truthfulness); limitation relevance re-verified after M2 (QA-02) | Trace tests + QA rerun |
| QA-12 | The answer claimed data "until yesterday", contradicting the ERA5 publication delay (~5 days); effective period and coverage must be stated as computed (D33) | M4b (answer rules) | QA rerun |
| QA-13 | Repeat question took 29 ms for data but showed no cache indication | M5b (QA-09 cache telemetry in the trace) | Trace tests |

Already addressed in the merged build and re-verified in the rerun: raw Markdown (QA-04, M6), no "new conversation" control (M6 "New analysis"; full sidebar in M4b). Latency of a clarification turn (2,173 tokens, 12.7 s) is QA-09 baseline data; no optimisation now.

**Pre-evaluation Chrome QA (3 parallel agents, build `e7cbab7`, 2026-12-02):** weather 12/12 and UX/hubs 12/12 functionally PASS; analytics 8 of 11 complete. All engine numbers matched goldens. Findings beyond QA-01–13, all within existing milestones:

| ID | Finding | Milestone |
|---|---|---|
| QA-14 | **D36 checker false rejection (major):** `grounding.py` splits sentences at "St." so a true rank claim about St. Louis is attributed to another hub, then the single output repair is used up → partial answer; in one run a rejection (`4th of 8`, `50`) was followed by the 90 s deadline. Fix the attribution, with regression tests; limits unchanged | M4b |
| QA-15 | Narrative precision differs from components (0.1226 vs 0.123; 4-decimal text made 0.000269 and 0.000257 both "0.0003"); a wrong comparative claim with grounded numbers ("slightly exceeded… 45 vs 29"); positional words ("below") that don't match the layout | M4b |
| QA-16 | Ranks, shares and category totals cited from `HubBreakdownContext` are not visible in any component (or CSV) | M6b (Breakdown); CSV → M5b |
| QA-17 | A failed weather fetch for some hubs (concurrent load) is shown as "no weather data for the period (unavailable)", indistinguishable from data that doesn't exist | M5b (with QA-11) |
| QA-18 | CSV: machine keys in data rows (`hub_id`, hazard codes, status values), scientific notation, "Open-Meteo ERA5 ERA5", the "N/A" wording in a limitation vs "Not applicable" in the UI (D39 conformance) | M5b (`presentation.py`) |
| QA-19 | UX: a new question doesn't scroll into view; the header nav shifts between views; Hubs uses a native confirm, off-screen validation and no action feedback; odd chart ticks; prominent evidence badges; scrollbar layout jump | M4b (chat/shell), M6b (components/Hubs) |

Note: the QA brief's "Dallas: tornado #1, hail #2" means rank among hubs (Dallas is #1 of 8 for tornado). Within Dallas's own index, inland flooding is the largest share (59 %). The app was correct.

**Approved additions (D44, 2026-12-02):** direct value labels on bar charts → M6b; restore of archived hubs (backend endpoint + Hubs UI, evidence unchanged, the same revision rules) → M7b after M6b merges; model cost/tokens hidden from end users (kept in the trace details) → M5b.

## 7. Testing strategy (risk → test)

**Categories (D28):** unit, integration, AI evaluation (M0 check + M8 product evaluation), and a small browser E2E suite.
- Deterministic fixtures for routine runs.
- `models.ALLOW_MODEL_REQUESTS=False` and a socket guard for `pytest -m "not live"`.
- Live sources and model checks only via `-m live` / `compat-check` / `run-evals`.

| Risk area | Test |
|---|---|
| Numerical accuracy | Engine golden tests against Phase 1 results; rendered = evidence; evaluation golden checks |
| Missing data | D10 status tests; filter → `excluded`; null weather → coverage |
| Geographic validation | Recorded onboarding fixtures (Columbus, Memphis, Toronto, missing FEMA record) |
| Evidence references | Output validator: unknown ID, another conversation, failed event, incompatible component |
| Isolation and deletion | Cross-conversation evidence and history; cascade delete |
| Historical dates | `resolve_period` with a fixed clock: year boundaries, `last_n_years`, ERA5 delay, 1930, timezone |
| Cache compatibility | Request and cache keys: hub revision, NRI version, freshness, year chunks |
| Partial failures | Scripted deadline, source outage, repair exhausted, provider error before tools |
| Presentation accuracy | View slicing (`top_n`, `sort`, `columns`) equals the evidence; line chart only for `time_series` |
| CSV accuracy | Formatter invariant + header |
| Architecture boundaries | Import-boundary tests ([dev-workflow.md](dev-workflow.md) §5) |
| User experience | Playwright J1–J8 (scripted model) |

## 8. Mandatory deliverables and the AI-session export

| Deliverable (assignment brief) | Milestone |
|---|---|
| Source code with run instructions; runnable live at the interview | M0–M9 |
| Short design document: components, repository structure, storage choice | M9 (`docs/design.md`) |
| Small evaluation set and a way to run it | M8 |
| **Full AI session (plan and conversation)** | M9, **owner action** |

**Session export (owner action, M9):** export the **Claude Code sessions** (planning and implementation) and the **ChatGPT design discussions** (D15–D30, P1–P9) unedited into `docs/ai-session/`, with an `INDEX.md` listing each file, its date, its phase and the related commits. Session records are never reconstructed or paraphrased.

## 9. Requirements traceability (assignment brief → design → milestone)

| Requirement | Satisfied by | Milestone |
|---|---|---|
| Answer the 4 example questions | Tools, metrics and engine; E01–E04 | M2, M3, M8 |
| Public APIs for weather and hazard data | FEMA NRI, Open-Meteo archive | M1, M3 |
| Rank or compare by defined logic or KPI | Building-loss prioritization index; deterministic `Matrix` engine | M1, M2 |
| Explain reasoning clearly | Narrative + evidence components + limitations + Analysis Trace | M2, M5, M6 |
| Conversational follow-ups | Message history + evidence index + reuse | M4 |
| Deterministic scoring or ranking | `engine.py`; numbers rendered only from evidence | M1 |
| Chat interface + an API it uses | React workspace + FastAPI (generated OpenAPI types) | M1, M6 |
| Structured output (JSON schema) between LLM and code | Tool argument schemas + `AgentAnswer` + output validator | M1, M2 |
| Evaluation set + way to run it | `run-evals` | M8 |
| Assumptions, uncertainty, scoping | Limitations registry, caveats, `premise_check`, coverage, docs | M2, M6, M9 |
| Deliverables: code + run instructions, short design doc, full AI session | README, `docs/design.md`, `docs/ai-session/` | M9 |
| Bonus (voice, alerts) and deployment | Outside the immediate scope (D30) | — |

## 10. Current blockers (actual)

1. Owner authorisation of the implementation phase, including minimal paid Gemini calls.
2. Owner confirmation of the persistence schema (C2 + C10 + C11).
3. In M0, after the environment is ready: the owner inserts the Gemini key, then the model ID and settings are verified live.
