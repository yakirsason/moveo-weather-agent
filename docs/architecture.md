# Architecture: AI Weather Risk Analyst

**Status:** consolidated design (Phase 3, 2026-12-02), finalised for submission (M9, 2026-12-03). This is the **single source of truth** for the current design. The methodology, the decision summary and the assumptions, limitations and trade-offs are in §13–§15.

**Based on:**
- D1–D21 and approved amendments A1–A8 ([decisions.md](decisions.md));
- product decisions P1–P9 ([product-decisions.md](product-decisions.md));
- Phase 3 proposals C1–C9.

**Elsewhere:** rationale and research in [architecture-review.md](architecture-review.md); build order, effort and acceptance in [implementation-plan.md](implementation-plan.md).

**Priority tags:** **[P1]** core (must ship) · **[P2]** product completeness · **[P3]** optional bonus. They show product priority (P9). The implementation **order** is in the roadmap; all approved P1–P9 capabilities are in scope (D23). Filters and top-N are built with M2, grouping, trends and line charts with M3 (D25), and hub management after M1 (D26).

**Phase 3 review (D22–D30):**
- **Google Gemini is the application's provider** (D22). The model started as `google:gemini-4-hydrogen`; the current default is `google:gemini-3.6-flash` with `THINKING_LEVEL=LOW` (D71, superseding D66 `gemini-3.8-flash` MEDIUM). Anthropic models are selectable for evaluation runs only (D67). Evaluation results: [submission/evaluation-summary.md](submission/evaluation-summary.md).
- The unified `Matrix` result is approved (D24).
- Hub management is done through the UI (D26).

## 1. Product

An **AI Weather Risk Analyst** for logistics resilience planning (P1). Analysts, operations managers and decision-makers investigate the distribution network in a **conversational analytical workspace**. They ask natural questions, and each answer combines a clear explanation with tables, charts and cards built from validated data.

Every number shown comes from deterministic application code working on public data. The LLM decides **what to investigate and how to present it**, never **what the numbers are** (D19, D20).

The product reports two separate analytical dimensions and never merges them into one score (D8):

| Dimension | Question it answers | Data | KPI |
|---|---|---|---|
| **Physical Asset Risk** | Where is long-term weather damage to buildings highest? | FEMA National Risk Index v1.20 (county, release-based) | **Building-loss index**: expected annual building loss in USD per $1M of the county's building value (FEMA ALRB × 1,000,000, D79), summed over the 10 selected hazards. The dominant hazard and its share are always shown |
| **Disruption Exposure** | How often does disruptive weather occur? | FEMA hazard frequencies (per hazard, never summed) and Open-Meteo ERA5 history for any supported period | Per-metric values: snow days, freezing days, precipitation, maximum gusts, … |

Neither dimension is a shutdown probability, a shipment delay or a company financial loss.

## 2. Components

```mermaid
flowchart LR
  subgraph FE[Frontend: React · TS · Vite · Tailwind · Recharts]
    W[Welcome / network overview]
    C[Chat workspace + answer components]
    S[Conversation sidebar]
    H[Hub management P2]
    AV[Alerts view bonus]
  end
  subgraph BE[Backend: Python 3.11+, FastAPI, modular monolith]
    API[main.py<br/>REST + OpenAPI]
    AG[agent.py<br/>Pydantic AI agent · 5 tools ·<br/>instructions · output validator · Hooks trace]
    PR[presentation.py<br/>Matrix → components · CSV ·<br/>sources/limitations · degraded answer]
    EN[engine.py<br/>Matrix engine: select · filter ·<br/>compute · group · rank · analyze]
    MR[metrics.py<br/>Metric Registry]
    HR[hubs.py<br/>Hub Registry + onboarding resolver]
    SRC[sources/<br/>FEMA · Open-Meteo archive ·<br/>geocoding clients · cache · dedupe]
    ST[store.py<br/>SQLite]
    AL[alerts.py + loading.py<br/>alert rules, no LLM]
  end
  LLM[(LLM provider:<br/>one configured model)]
  EXT[(FEMA NRI · Open-Meteo archive &<br/>geocoding · US Census Geocoder)]
  W & C & S & H & AV -->|JSON| API
  API --> AL --> EN
  API --> AG --> LLM
  AG -->|tools| EN
  EN --> MR & HR & SRC
  HR --> SRC
  SRC --> EXT
  SRC & AG & PR & HR --> ST
  API --> PR
```

**Dependency rules:**
- `main → agent → engine → (metrics, hubs, sources) → store`.
- `presentation` reads `store` and `metrics`.
- **Only `agent.py` imports Pydantic AI** (A1 condition).
- [D70] `loading.py` (source-data loading shared by the tools and the alert check) and `alerts.py` sit below the agent: neither imports `agent`, `main` or Pydantic AI (enforced by `tests/test_architecture.py`).
- **Only modules under `app/sources/` make outbound HTTP calls** (enforced by `tests/test_architecture.py`).
- No module depends on the frontend.

## 3. Repository structure

```text
backend/
  pyproject.toml          # pydantic-ai-slim[google,anthropic]==2.77.0 (anthropic extra: evaluation runs only, D67),
                          # fastapi, uvicorn, httpx (all pinned)
  .env.example            # MODEL_ID=google:gemini-3.6-flash, THINKING_LEVEL=LOW (D71), GOOGLE_API_KEY (value set by
                          # owner), optional ANTHROPIC_API_KEY (evaluation only), limits, DB_PATH, TODAY_OVERRIDE
  app/
    main.py               # FastAPI app, routes, error mapping
    config.py             # settings (env); every limit configurable
    contracts.py          # ALL Pydantic contracts (tools, Matrix, AgentAnswer, RunView, API models)
    hubs.json             # 8 verified seed hubs (Phase 1)
    hubs.py               # Hub Registry; region table; [P2] onboarding resolver + SQLite-backed hubs
    metrics.py            # Metric Registry: definitions, params, units, sources, limitations, calc fns
    engine.py             # Matrix engine (pure, deterministic)
    periods.py            # [M3] period resolution against the clock, grouping buckets (pure)
    grounding.py          # [M2] D36 numerical grounding of the final answer (pure; used by the output validator)
    weather.py            # [M3] non-LLM weather orchestration: hubs + resolved periods -> cached fetch -> engine
    sources/              # the ONLY place that makes outbound HTTP (architecture test)
      __init__.py         # SourceError, SourceHttp, Transport, Deadline, record_source_telemetry
      http.py             # shared client: 10 s timeout, <=2 retries (timeout/429/5xx, Retry-After),
                          # run deadline, Semaphore(5), in-flight de-duplication, source-cache access,
                          # [M5] typed error codes + per-request telemetry
      fema.py             # FEMA NRI counties: consolidated POST, error-in-200, D10 mapping, cache
      openmeteo.py        # [M3] historical weather (archive API, ERA5), calendar-year chunk cache,
                          # availability probe for onboarding
      geocoding.py        # [M7] hub location resolution (Open-Meteo geocoding + Census)
    agent.py              # Pydantic AI agent, tools, dynamic instructions, output validator, Hooks → run_events
    loading.py            # [D70] weather-period resolution + per-source loading → engine.SourceData (no LLM)
    alerts.py             # [D70] alert rules, check (loader → engine → compare), single-flight checker
    presentation.py       # Matrix → render payloads; CSV; sources/attribution; limitations; degraded answer
    store.py              # SQLite schema + queries (stdlib sqlite3)
    usage.py              # [M5] token usage -> estimated USD cost from config.MODEL_PRICES (pure)
    cli.py                # compat-check (M0 live Gemini check) · export-openapi · [M8] warm-cache, run-evals
                          # · [D70] check-alerts
    warm_cache.py         # [M8] pre-fetch FEMA records + Open-Meteo year chunks into the source cache
  tests/                  # unit + integration; fixtures/ reuse research/ raw evidence
  evals/
    product_cases.json    # final product evaluation (16 cases; goldens recomputed by evals/goldens.py)
    scoring.py            # [M8] deterministic scorer: evidence rules first, narrative rules where required
    runner.py             # [M8] run-evals: in-process API, fresh temp DB + copied warm cache, readiness
                          # (not_ready until a needed tool/metric/component lands), reports/evals-<UTC>.*
frontend/
  package.json            # react, vite, typescript, tailwind; `gen:api` runs openapi-typescript 7.13.0 via npx
                          # (pinned, with typescript 5.9.3: TS 7 has no JS API); [M6] charts
  src/
    api/                  # generated OpenAPI types + thin fetch client
    views/                # WelcomeView, HubsView + HubLocationDialog + RowMenu [P2], AlertsView [D70]
    components/           # ChatView, ConversationSidebar, AnswerView, DataTable, MatrixChart (bar|line),
                          # MetricCards, Breakdown, SourcesPanel, AnalysisTrace, StatusBanner, Icon
    *.ts                  # format (the one number formatter), display, trace, progress, speech, alerts, …
  e2e/                    # Playwright journeys J1–J16
docs/                     # design, architecture, decisions, product-decisions, plan, deploy, demo script,
                          # progress log, audit/, submission/, ai-session/ (owner's export)
research/                 # Phase 1 + onboarding feasibility evidence (read-only)
```

| Module | Responsible for | Not responsible for | Public interface | Tested by |
|---|---|---|---|---|
| `contracts.py` | Every schema; single source for LLM tool schemas, API, OpenAPI and TypeScript | Logic | Pydantic models | Schema snapshot |
| `hubs.py` | Active hubs, region selection, snapshots; official state → region table; [P2] SQLite-backed registry, revisions, archive, onboarding resolver | Weather or risk numbers; outbound HTTP (through `sources/`) | `HubRegistry.list_active(region?)` / `list_all()` / `get(id)` / `snapshot(id)`; `HubResolver.resolve_candidates(q)` / `validate(candidate)`; `HubService.open/create/update/archive/restore`; `HubResolver.revalidate(hub)`; `WeatherAvailabilityCheck` (injected) | Unit + recorded geocoding fixtures |
| `metrics.py` | Metric definitions and calc functions; validation of metric requests | HTTP, persistence | `REGISTRY`, `catalog_text()`, `validate(MetricRequest)` | Unit |
| `engine.py` | `build_matrix(selector, metric_requests, group_by, sort, limit)` (M1: `build_ranking`, `build_hub_list`); filters; ranking with equal-rank ties; dominant hazard; descriptive period statistics | LLM, HTTP, persistence | Pure functions | Unit with fixtures + fixed clock |
| `sources/http.py` | Shared outbound HTTP: 10 s timeout; ≤2 retries on timeout/429/5xx (Retry-After honoured; a longer wait than `SOURCE_MAX_RETRY_WAIT_S` is not retried); retry on upstream errors reported inside HTTP 200 (callback, same attempt budget); [M5] optional run `Deadline` bounding every attempt and wait; `Semaphore(5)` held per attempt (not during waits); in-flight de-duplication; cache access; typed `SourceError.code` (§5.6); per-request telemetry collected by `record_source_telemetry()` | Source-specific parsing | `SourceHttp.post_json/get_json(url, …, retry_on_body, deadline=None, source=None)`, `dedupe(key, factory)`, `cache_get/put`, `record_cache(source, key, outcome)`; `Deadline.from_remaining(s)`; `record_source_telemetry() -> SourceTelemetry` | MockTransport + fake clock |
| `sources/fema.py` | FEMA NRI county records: one consolidated query; ArcGIS error-in-200; D10 status mapping; cache keyed county × NRI version, written only for COMPLETE validated responses (partial responses are returned, never cached) | Ranking | `FemaClient.counties(fips, *, deadline=None) -> (records, SourceRef)` | MockTransport + recorded fixture; `-m live` |
| `sources/openmeteo.py`, `sources/geocoding.py` | [M3/M7] Open-Meteo archive (strict validation, year-chunk cache, stale-on-outage); hub location resolution | Ranking | `OpenMeteoClient.daily(lat, lon, tz, start, end, *, today, deadline=None) -> (DailyWeather, SourceRef)`, `OpenMeteoClient.check_availability(lat, lon, tz, *, today, deadline=None) -> WeatherAvailability`, `GeocodingClient.geocode_place(q)` / `census_address(a)` / `census_county(lat, lon)` (geocoding not cached) | Recorded JSON + MockTransport; `-m live` |
| `periods.py` | [M3] `resolve_period(spec, today, max_years) -> ResolvedPeriod` (dates, label, clipping, disclosure notes); `group_buckets(start, end, group_by, max_months)` | HTTP, persistence | Pure functions; `PeriodError` = correction text | Unit with fixed clock |
| `weather.py` | [M3] Fetch every distinct period per hub (concurrently, cached), then `engine.build_weather_ranking` / `build_weather_comparison` / `build_time_series`; per-hub source failures become `unavailable` cells + warnings | LLM, HTTP details, persistence | `ranking(...)`, `comparison(...)`, `time_series(...)` → `(Matrix, warnings)` | MockTransport + fixtures |
| `loading.py`, `alerts.py` | [D70] Shared source loading (weather periods against the clock; one FEMA request, Open-Meteo year chunks; failures → typed per-hub codes) for the tools and the alert check · alert rules, check and comparison (§12) | LLM, HTTP details, SQL | `load_source_data(clients, hubs, requests, checked, deadline)`; `AlertChecker.check() -> AlertCheckResult`, `.view(limit) -> AlertsView` | Fake source clients + MockTransport, temp DB |
| `agent.py` | Agent configuration, tool wrappers (validate → engine → evidence), instructions, output validator, limits, Hooks trace, error → outcome | Numbers, rendering | `async run_question(conversation_id, text, …) -> run_id` (the RunView is built from the store) | `FunctionModel` / `TestModel` |
| `presentation.py` | `AgentAnswer` + evidence → `RunView` components; CSV; sources and attribution; limitations; degraded answer | LLM, HTTP | `build_run_view(db_path, run_id)`, [M6] `matrix_csv(evidence, view)` | Unit (rendered = CSV = evidence) |
| `store.py` | Schema and queries; cascade deletes; evidence lookup scoped to a conversation | Domain rules | Small functions per entity | Integration (temp DB) |

## 4. Agent

### 4.1 Runtime (Pydantic AI 2.77.0, A1)

```python
agent = Agent(
    settings.model_id,                         # default "google:gemini-3.6-flash" (D71); configurable
    deps_type=Deps,                            # store, sources, hub registry, clock, conversation_id, run_id
    output_type=AgentAnswer,
    retries={"tools": 1, "output": 1},         # A6: one corrective retry; one output repair
    capabilities=[trace_hooks, *reasoning],    # Hooks → run_events (C3); Gemini thinking setting (§10)
)
result = await agent.run(text, deps=deps, message_history=history,
                         usage_limits=UsageLimits(request_limit=cfg.REQUEST_LIMIT,      # 10
                                                  tool_calls_limit=cfg.TOOL_CALLS_LIMIT),  # 24
                         timeout=cfg.RUN_DEADLINE_S)                                      # 90
```

**Tools:** `get_hubs`, `get_metrics`, `rank_hubs`, `compare_hubs` and `analyze_hub` (D16). Contracts are in §5.2. Each wrapper:
1. validates the request against the registries (the corrective path is `ModelRetry`);
2. resolves periods with the injected clock (A7);
3. computes reuse: if the same `request_key` already exists in this conversation, it returns that evidence (C4);
4. otherwise calls `engine.build_matrix`;
5. stores an immutable evidence event;
6. returns a **compact** `Matrix` to the model (rows capped; full data stays stored).

**Execution:**
- The model may emit **parallel** tool calls; Pydantic AI runs them concurrently.
- Dependent steps happen across turns.
- Nothing forces a fixed sequence (D15).

### 4.2 Instructions and the evidence index (A4, C4)

Dynamic instructions are generated per run from the registries and the store. They are deterministic and short:
- **Reference date** (`clock.today`) and the supported data ranges.
- **Active hubs:** id, name, state, region, county. New hubs appear automatically (P3).
- **Metric catalog** from the registry: id, dimension, unit, params, key limitation.
- **Evidence index:** the latest ≤ 20 evidence items in *this* conversation. Each line gives `E#`, kind, metrics, hubs and period; for example `E4 time_series total_snowfall [denver] 2021–2025 by year`. [M4b] Implemented as `engine.summarize` (stored in `run_events.summary` when the evidence is written): `kind | column keys | N hubs | … | hubs <ids in row order, ≤ 10 + "+k more"> | excluded <ids> | labels <key> = "<readable label>" (<unit>); … | effective period <start>..<end> [(clipped; requested to <end>)] | partial coverage`. Row order is the rank order for rankings, so "the top three" needs no tool call; the readable labels let answers avoid internal ids (QA-10); the effective period and coverage are the computed ones (D33, QA-12).
- **Rules:**
  - Keep the two dimensions separate; never fabricate.
  - Challenge unsupported premises.
  - Reference evidence by ID. To change a presentation, reference existing evidence instead of calling tools again.
  - [M4b, QA-08] Check the evidence index before calling a tool; when existing evidence covers the question (same metric, hubs and period), answer from it; call tools only for data the conversation does not hold yet. No tool-call limit is imposed; proactive checks stay allowed.
  - [M4b, QA-10] User-facing text uses hub names, hazard names, readable metric labels and plain periods; never hub/metric ids, column keys, FEMA hazard codes, period tokens, tool names or evidence ids (evidence is linked through components and `evidence_ids`, not cited in prose).
  - [M4b, QA-06/QA-05; D75] Answer shape, concise and decision-oriented: the direct answer in one or two sentences as the first paragraph; components carry the data (no row-by-row restatement, but name the hubs the answer hinges on, D69 I2); two to four insights (drivers, agreement or divergence of the two dimensions, the logistics decision); every part of the question answered; limitations only in `caveats` (no caveats section in the prose); the premise check is not repeated in the answer; components are referred to by what they show, never by position ("below", "above"); follow-ups go in `suggestions`.
  - [M4b, QA-07/D36; D75] Quote values exactly as displayed, never with more decimals (each cell in a tool result carries `shown`, the UI text; shares as whole percentages); state hub comparisons only as the evidence gives them.
  - [D75] When FEMA hazard frequency (modelled long-run average) and ERA5 weather history (a specific period) both appear, each is labelled in a short phrase and their numbers are never compared as the same measure.
  - [M4b, QA-12] State the effective period from the evidence and its coverage; never "until today/yesterday/the present" or "up to date" (ERA5 lags about 5 days); for a future or clipped period give the latest requestable day and the delay.
  - At most one extra relevant check for proactive insight (P8).
  - Recommendations follow §4.4.

Message history (Pydantic AI `message_history`, serialised with `ModelMessagesTypeAdapter`) gives conversational continuity. [M4b] `agent._load_history` replays the latest 20 runs' stored messages (`store.load_history_runs`, one query) including partial and failed runs; each run's messages go through `pydantic_ai.messages.repair_messages` (a run stopped between a tool call and its result would otherwise make Pydantic AI refuse the next prompt), and a run that ended without a final answer gets a short model note saying so. Stored messages are kept unchanged (audit); the repair happens on load. The evidence index makes references robust even when the transcript is long. **There is no other memory mechanism** (no summaries, vectors or RAG).

### 4.3 Hub Registry and onboarding (P3)

- **[P1]** Hubs load from `hubs.json` (8 verified hubs) through `hubs.py`. Everything else uses `hubs.list_active()` / `get()` / `snapshot()`, so the backing store can change.
- **[P2]** The `hubs` table is seeded from `hubs.json` on first start. Onboarding (D26) is deterministic, uses no LLM, and is exposed **only through the UI and API**; there is no separate CLI. It is one shared backend mechanism in `hubs.py`:

```text
query (place | street address | lat,lon)
  → candidates: Open-Meteo Geocoding (place, US filter) | Census onelineaddress (address) | direct coordinates
  → user selects one candidate (never auto-selected when >1)
  → Census geographies/coordinates → county FIPS, county name, state (non-US / no county → reject)
  → region = official Census state→region table; timezone = candidate tz (GeoNames) or the GeoNames tz of the Census place at the point
  → FEMA NRI record exists for FIPS (else reject: "no FEMA data")
  → Open-Meteo availability probe (1 small archive request) → hub created (active, revision 1)
```

- **Implementation (M7):** `HubResolver` (search + validation) and `HubService` (stored changes) in `hubs.py`; the clients are in `sources/geocoding.py` (Open-Meteo Geocoding, Census `locations/onelineaddress` and `geographies/coordinates`) and `sources/fema.py`. Place search asks Open-Meteo Geocoding for US places only (`countryCode=US`, 20 results; D77, M12e), ranked eligible first, populated places before other features, names starting with the typed text first, then by population; when the whole name finds no populated place starting with it (after the D73 "Memphis TN" place + state retry), at most two shorter prefixes (half the text, then three letters; 100 results each) are searched and only near spellings are kept (optimal string alignment distance 1/2/3 by length). A non-US candidate posted by a client is still listed as ineligible and fails the country check. The server re-derives county, state, region and timezone after selection and never trusts client values. Checks: country → county FIPS → region → timezone + FEMA record + weather availability (concurrent) → duplicate county (warning only). A failed prerequisite marks later checks `skipped`.
- **[M12, D73] Candidates and names:** place candidates are listed eligible first, largest population first (unknown last), never auto-selected; each label names the state ("Memphis, Tennessee (TN), United States"). "Memphis TN" (no comma) is retried as place + state qualifier only when the whole text finds nothing; a qualifier may be the state name, its code or a 4+ letter prefix ("Tenn."). The proposed hub name carries the Census state of the point, never the candidate's text; a candidate whose state differs from the Census state gets a `warning` on the county check.
- **Timezone and weather availability:** the candidate's GeoNames timezone (place search); for addresses and coordinates, the timezone of the GeoNames place matching the Census incorporated place / CDP at the point (same state, nearest, within 75 km); never guessed from the state (several states span two zones). [M12, D73] Consolidated city-counties are looked up by the Census name, then without its "(balance)" note and government descriptor, then by each part ("Nashville-Davidson metropolitan government (balance)" → "Nashville-Davidson" → "Nashville"), stopping at the first match (`hubs.place_hints`). The weather check is M3's `OpenMeteoClient.check_availability(lat, lon, tz, today=…)` (one uncached request for a settled 7-day window), injected into the resolver as `WeatherAvailabilityCheck` (`hubs.availability_probe`), so tests can pass a double. Its outage or incomplete data fails the check; no timezone skips it.
- **Registry:** held in memory and reloaded with one query after each change (dev-workflow §6); the agent reads the same object, so active hubs reach its catalog without any agent change. `get()` excludes archived hubs, so the model cannot select them.
- **Edit:** renaming changes only the display name (no re-validation). A location change creates **revision n+1** after re-validation. *D37 (approved):* a rename also stores revision n+1, because the evidence reuse key carries `(hub_id, revision)`; without the bump a renamed hub could be reused under its old name. Every revision is kept in `hub_revisions`.
- **Remove:** archives the hub (the last active hub cannot be archived; archived ids are never reused). Evidence keeps its hub snapshot (id, revision, name, coordinates, FIPS), so past answers stay accurate.
- **Restore (M7b, D44):** reactivates an archived hub under the **same id** as **revision n+1** (D37 rules), so the evidence reuse key never mixes the archived and restored states. Before reactivating, `HubResolver.revalidate` re-checks the stored location (FEMA record + weather availability in the stored timezone, concurrently; county, region and timezone are not re-resolved); a failed check refuses the restore (422). It is also refused (409) while another active hub occupies the same county: unlike onboarding, where a duplicate county is a warning the user sees before activating, a restore is a one-click action with no review step, so it never silently creates a second hub with identical FEMA values. Restoring an active hub changes nothing. Earlier evidence, snapshots and revisions are unchanged.
- **The LLM never supplies** coordinates or FIPS; tools accept only hub IDs.

### 4.4 Decision support and proactive insight (P5, P8)

Recommendations are part of the narrative and grounded in referenced evidence:
- which hubs deserve a **resilience assessment** and why (index rank, dominant hazard, disruption indicators);
- the hazard drivers;
- **general mitigation and preparedness considerations** per driver, labelled as general guidance;
- the **facility-specific information** needed before investing (e.g. site elevation and floodplain position, construction and roof type, backup power, drainage, past incidents, operating criticality).

The agent must not output costs, returns, budget splits, shutdown probabilities or delay estimates. The final-product evaluation checks this. Optional `suggestions` (0–3 follow-up prompts) are rendered as chips **[P2]**.

## 5. Contracts

All contracts are defined once in `contracts.py` (D19). FastAPI publishes them in `/openapi.json`, and `openapi-typescript` generates the frontend types.

### 5.1 API

| Method and path | Purpose | Priority |
|---|---|---|
| `GET /api/health` | Status, version, active model ID, `api_key_configured` (never the key) since M0; NRI version and cache-warm status are added with the sources (M1/M3). [M9, D72] `access`: `open` · `token_required` · `token_not_configured` (the access gate; never the token) | P1 |
| `GET /api/hubs` | Active hubs (`?include_archived=true` adds archived ones); the welcome overview is computed from this | P1 |
| `GET /api/metrics` | Metric catalog | P1 |
| `POST /api/conversations` · `GET /api/conversations` · `GET /api/conversations/{id}` | Create · list (`ConversationSummary[]`: title, `last_activity_at`, `run_count`, `last_question` preview; newest activity first; `?limit=1..200` (default 50) `&offset`) · detail (`ConversationDetail`: the conversation + all `RunView`s by `seq`, for resume; 2 SQL statements whatever the run count) | P1 |
| `POST /api/conversations/{id}/messages` | Ask; returns a completed `RunView` (synchronous, ≤ deadline) | P1 |
| `PATCH /api/conversations/{id}` · `DELETE /api/conversations/{id}` | Rename (`RenameConversationRequest {title}` → `Conversation`; not counted as activity) · delete (204; cascades to its runs and run_events incl. evidence; `source_cache`, hubs and other conversations untouched). Unknown ids → 404 | P2 |
| `GET /api/conversations/{id}/evidence/{eid}.csv` | CSV of a `Matrix` (same view options as the component) | P2 |
| `POST /api/hubs/resolve` · `POST /api/hubs/validate` · `POST /api/hubs` · `PATCH /api/hubs/{id}` · `DELETE /api/hubs/{id}` · `POST /api/hubs/{id}/restore` | Onboarding candidates · validation report (stores nothing) · create (re-validated) · rename or relocate · archive · restore (M7b, D44: same id, revision n+1, stored location re-validated; → `Hub`). Errors: 422 rejected location or bad query, 404 unknown hub, 409 archived hub / last active hub / restore into a county occupied by another active hub, 503 search source unavailable | P2 |
| `GET /api/conversations/{id}/progress` | [M12, D74 U21; amends C8's planned `GET /api/runs/{id}`] The conversation's running run so far: `ProgressView {running, run_id?, elapsed_ms?, steps: [ProgressStep {seq, kind, status, name?, arguments?, sources[], tool_calls[], wrote_answer, duration_ms?}], hub_names, metric_labels}` from its `run_events`; idle → `running: false`, unknown conversation → 404. Read-only: no model text, result values, evidence ids or error/repair text; the POST stays synchronous and non-streamed | P2 |
| `POST /api/alerts/check` · `GET /api/alerts` | [D70, bonus A1] Run every alert rule now (single-flight; also the inbound webhook for an external scheduler) → `AlertCheckResult` · rules with their last check and last good snapshot + the latest alerts: checks newest first, each check in the checker's order (rule, new rank, then hubs that left); every alert of the latest check is always included, older checks fill up to `?limit=1..200` (default 50) → `AlertsView`. No model call (§12) | P3 |

Errors use HTTP 4xx only for bad API input. Agent and run failures are reported inside `RunView` (§5.6).

**Hub management contracts (M7):** `ResolveHubRequest{query}` → `ResolveHubResponse{query, kind, candidates: [HubCandidate], selection_required, attribution: [SourceRef]}`; `ValidateHubRequest{candidate, hub_id?}` → `HubValidation{ok, checks: [ValidationCheck{check, status: passed|failed|warning|skipped, detail}], proposed?: HubLocation, attribution}`; `CreateHubRequest{candidate, name?}` → `Hub`; `UpdateHubRequest{name?, candidate?}` (at least one) → `Hub`. `HubCandidate` carries `kind` (place | address | coordinates), label, suggested name, lat/lon, country, state, county, timezone, population, source and `eligible` / `ineligible_reason`.

**Alert contracts (D70, additive):** `AlertRule{id, label, description?, metric: MetricRequest, hub_ids?, order, conditions: [value|rank|status|revision]}` (exactly one metric: no merged score, D8); `AlertMetricView{metric_id, label, unit, dimension, decimals, significant_digits?, min_decimals?, display_floor?, period?, dataset_version?}` ([M12g, D79] additive: the unit's display rule); `AlertHubState{hub_id, hub_name, revision, cell: Cell, display, rank?, ranked_of, comparable, period?}` (`cell` copied from the engine's `Matrix`; `display` = `presentation.display_text`); `AlertEvent{id, rule_id, rule_label, checked_at, hub_id, hub_name, changes: [value|rank|status|revision|coverage|joined|left], previous?, current?, metric, message, rank_cause?: hub_set|other_hubs|mixed, hubs_joined: [str], hubs_left: [str], hubs_crossed?: [str]}` ([M12j, D82] additive: `hubs_crossed` names the hubs ranked in both snapshots that crossed the hub in the direction it moved, set with `rank_cause`, null for events stored before D82; since D82 `hubs_joined`/`hubs_left` list only the hubs added above it (a drop) or removed from above it (a rise); [M12f, D78] additive: `description` is one plain sentence for the Alerts view and not part of the rule fingerprint; `rank_cause` is set on a `rank` alert whose own value and status did not change, with the names of the hubs that joined or left the rule in that check when the cause involves the hub set; events stored earlier load with the defaults); `AlertRuleStatus{rule, last_checked_at?, last_status?: baseline|ok|incomplete|error, last_detail?, last_good_at?, metric?, hubs: [AlertHubState]}`; `AlertCheckResult{checked_at, rules, events}`; `AlertsView{rules, events}`.

### 5.2 Tool requests (LLM → app)

```text
PeriodSpec    = {start: date, end: date}
              | {relative: "last_calendar_year" | "year_to_date" | "last_n_years" | "last_n_years_to_date"
                           | "last_n_days", n?: int}
                # [M3] one flat model (start?, end?, relative?, n?) with a validator enforcing exactly one form;
                # last_n_years = the last n COMPLETE calendar years (2021–2025 on 2026-12-02; D31 default);
                # last_n_years_to_date = n calendar years ending with the current year so far (D31, M2);
                # last_n_days = the n days ending yesterday; explicit dates are inclusive
HubSelector   = {hub_ids?: [id], region?: "Midwest"|"Northeast"|"South"|"West",
                 filters?: [MetricFilter] (≤ 4; every filter must hold)}                       # [P2] filters (M2)
MetricFilter  = {metric: MetricRequest, op: "gt"|"gte"|"lt"|"lte", value: float (finite)}
MetricRequest = {metric_id, hazard?: HazardCode, category?: Category, period?: PeriodSpec [M3]}

get_hubs(region?)                                            → hub list (also stored as evidence for display)
get_metrics(metric_ids?)                                     → [MetricInfo]: definition, unit (per hazard for
                                                               hazard_frequency), params, release_based, limitations
                                                               (no evidence; traced as a tool_call event)
rank_hubs(metric: MetricRequest, hubs?: HubSelector, order?: "desc"|"asc", limit?: int)   → Matrix(kind=ranking)
compare_hubs(hubs: HubSelector, metrics: [MetricRequest] (1..6), group_by?: "year"|"month") → Matrix(comparison | time_series [P2, M3])
analyze_hub(hub_id, weather_period?: PeriodSpec [M3])        → Matrix(kind=hub_breakdown, rows = the 10 hazards)
```

**FEMA metrics (M2, all release-based):** `building_loss_rate` (hazard), `aggregate_building_loss_rate` (all 10 hazards or one category), `building_expected_annual_loss` (USD/yr; hazard, category or all 10), `building_exposure` (USD; hazard only), `hazard_frequency` (hazard only; the column unit and label carry the hazard's v1.20 unit and record period, e.g. WNTW days/yr 2005-2024, TRND events/yr 1986-2023; [D79] "days/yr" was "event-days/yr": FEMA counts days with at least one event). Aggregates follow D10; `hazard_frequency` and `building_exposure` never aggregate across hazards.
**[M12g, D79] Unit of the loss metrics:** `building_loss_rate` and `aggregate_building_loss_rate` are **expected annual building loss in USD per $1M of the county's building value** (`$ per $1M/yr` = FEMA ALRB × 1,000,000 = the earlier %/yr × 10,000), for comparing hubs; it is not the company's own loss and not a probability. Absolute USD (`building_expected_annual_loss`, `building_exposure`) only shows scale. The unit lives in the evidence value itself (engine cell, `Column.unit`), so `shown`, CSV, grounding, eval scorer and goldens all read the same number; evidence stored before D79 keeps `%/yr` and is shown as stored. The evidence-reuse key carries `metrics.EVIDENCE_UNITS_VERSION`, so old %/yr evidence is never reused for a new request. Each `MetricDefinition` also has `short_label` (header word), `title` (subtitle phrase) and `help` (one plain sentence, shown as the header tooltip).

**Filters:** evaluated by the engine before ranking or comparison. Each filter metric is added as a column. A hub whose value fails a filter, or has no value for it, goes to `excluded` with the reason `'<value> <metric words> [(<hazard or category>)], not <op> <threshold>'`, e.g. `29 freezing days, not > 30`; a missing value names its status instead of a number (`not applicable …`, `insufficient data …`, `unavailable …`) and is never treated as 0. `limit` (top-N) applies after filtering.

**Validation in the registry and engine** (the corrective message goes back to the model as `ModelRetry`):
- unknown hub, metric or hazard;
- a FEMA metric given a period or `group_by` (release-based);
- `hazard_frequency` summed across hazards (a `category` for a per-hazard-only metric is rejected), or both `hazard` and `category`;
- a period before 1940-01-01, after the clock date, or longer than `MAX_WEATHER_YEARS` (default 30);
- `group_by=month` over more than 60 months;
- matrix limits `MAX_MATRIX_HUBS` (default 50) and `MAX_METRIC_COLUMNS` (default 8, filter columns included), both configurable and never derived from the seed hub count (§10).

Each rejection is recorded as a `tool_call` event with status `rejected` and its message, and returned to the model as the corrective `ModelRetry` (schema-level errors, e.g. an unknown `op`, are `tool_validation` events).

Periods ending within the ERA5 delay are clipped and reported in coverage. They are never silently treated as complete.
[M3] Concretely: the latest requestable day is yesterday; a later explicit end is clipped to it and a note is returned to the model as a warning. Days within the ~5-day ERA5 delay stay in the period, so their nulls lower `coverage` (never zero); a disclosure note is added whenever the period ends within 7 days of the clock. A FEMA metric with a period, or a weather metric without one, is a corrective error.

**Weather metrics** (registry, `Disruption Exposure`, source `Open-Meteo ERA5`, limitation `MODELLED_WEATHER`): `snowfall_days` (days with snowfall > 0, D6), `snowfall_percentage` (snow days / valid days × 100), `total_snowfall` (cm), `freezing_days` (Tmin < 0 °C), `total_precipitation` (mm), `maximum_wind_gust` (km/h, with `Cell.value_date`). Each is computed over the valid (non-null) days of its own variable; `coverage` = valid / days in the period; no valid day → `unavailable`.

### 5.3 Evidence result: one `Matrix` shape (C1, approved as D24)

```text
Matrix = {
  evidence_id: "E7", kind: "ranking"|"comparison"|"time_series"|"hub_breakdown"|"hub_list",
  columns: [{key, metric_id, label, unit, dimension, hazard?, category?, period?: {start,end},
             group_by?, source, dataset_version, decimals}],
  rows: [{hub_id, hub_name, hazard?, period_label?, rank?, tied_with?,
          cells: {col_key: {value: float|null, status: "value"|"zero"|"not_applicable"|"insufficient_data"|"unavailable",
                            coverage?: {valid_days, expected_days}, value_date?: date}}}],   # [M3] value_date
  sort: {column, order}, filters_applied: [...], excluded: [{hub_id, reason}],      # filtered-out or missing data
  context: {dominant_hazard?, dominant_share?, category_totals?, period_stats?: {first, last, change, min, max}},
  limitation_codes: [...], hub_snapshots: [...], sources: [...], generated_at
}
```

- The model receives the compact form: no snapshots or sources, and rows capped at `MODEL_ROWS_CAP` (default 20; `rows_truncated` tells the model how many were left out). The full matrix is stored and rendered.
- The UI, CSV and follow-ups use the stored full form.
- **Filtering never drops data silently.** A hub whose filter value is `unavailable` goes to `excluded` with its reason.
- `period_stats` are descriptive only. Every time series carries the limitation `DESCRIPTIVE_NOT_TREND` (P4).
- [M3] **Weather columns** have key `<metric_id>:<period label>` (`snowfall_days:2025`, `total_snowfall:2021-2025`, `…:2025-03-01..2025-05-31`), `period` set and `dataset_version = "ERA5"`, so several periods of one metric fit in one comparison. A **time_series** has one row per hub × bucket (`period_label` `"2025"` or `"2025-03"`, buckets clipped to the period); its columns carry the whole period and `group_by`. `TimeSeriesContext = {group_by, period_labels, period_stats: [SeriesStats{hub_id, column, periods_with_value, first(_label), last(_label), change, min(_label), max(_label)}]}`. Weather results add `PARTIAL_COVERAGE` when a cell has 0 < valid < expected days, and `INCOMPLETE_DATA` when a cell is unavailable.
- [M2 integration] **One calculation path:** FEMA and weather metrics go through `engine.column_for` / `cell_for` (dispatch by the registry source) over `SourceData {fema, weather, periods, requested}`, so rankings, comparisons and filters mix FEMA and weather freely (e.g. E15: rank by the FEMA index after a weather threshold). `compare_hubs` without `group_by` gives a comparison (several metrics and periods side by side); with `group_by` (weather metrics sharing one period) a time series, after the filters.
- **Readable labels (D35):** keys stay `<metric_id>:<period label>`; `Column.label` reads e.g. "Snow days — 2025".
- **Requested vs effective period (D33):** `Column.period` is the effective (clipped) period, `Column.requested_period` the requested one when it was clipped; such results carry `PERIOD_CLIPPED`. Coverage stays per cell; missing days are never 0.
- **Comparability (D34):** each metric declares a rule in the Metric Registry (`MetricDefinition.comparability`): `always` (FEMA, release-based), `equal_coverage` (counts, totals, extremes: only hubs with as many observed days as the best-covered hub; equal partial coverage, e.g. year to date everywhere, is comparable), `min_coverage` (normalised shares; `snowfall_percentage` needs ≥ 95 % of the period's days, **or** (D61) every compared hub with a value has identical observed days, i.e. the same `(valid_days, expected_days)` over the same period, e.g. the ERA5 delay missing the same days everywhere; all-or-nothing, otherwise ≥ 95 % applies per hub; coverage stays shown with `PARTIAL_COVERAGE`). Non-comparable hubs are never ranked, never pass a filter and never appear in `ComparisonContext.highest`; they are listed in `excluded` (rankings, filters) with a reason and their cells (`Exclusion.cells`: value + coverage), or in `ComparisonContext.not_comparable` (comparisons, values still shown), with `NOT_COMPARABLE_COVERAGE`. No extrapolation or imputation. `RankingContext.ranked_count` is the number of ranked hubs before `limit`.
- [M3] Normalised source models (not part of the API): `DailyWeather` (grid lat/lon, elevation, timezone, model, dates, values per `WeatherVariable`, nulls kept as null) and `WeatherAvailability` (onboarding probe result).

**Typing rules (D24): typed, validated and extensible, never a generic bag.**
- **Typed Pydantic models in `contracts.py`:**
  - `Matrix`, `Column`, `Row`, `Cell`, `Exclusion`, `HubSnapshot`, `SourceRef`, `Coverage`, `PeriodRange`.
  - Enums for `kind`, `status`, `dimension`, `group_by` and `HazardCode`, and for limitation codes (defined in the Metric Registry; M2 adds `COUNTY_DOLLAR_SCALE`, `FREQUENCY_BASIS_DIFFERS`, `NOT_APPLICABLE_HAZARD`, `NOT_COMPARABLE_COVERAGE` and `PERIOD_CLIPPED`). The engine attaches codes from the metrics and cell statuses actually in the result: aggregate-only codes (`POTENTIAL_HAZARD_OVERLAP`, `NOT_APPLICABLE_COUNTED_AS_ZERO`, `IFLD_DOMINANT`) only to aggregates; `NOT_APPLICABLE_HAZARD` to per-hazard N/A cells; `INCOMPLETE_DATA` only for unavailable or Insufficient Data values (never for Not Applicable).
  - **No free-form `dict[str, Any]` fields.**
- **`context` is a discriminated union on `kind`:**
  - `RankingContext` (sort column, order, limit, dominant hazard per hub, filters);
  - `ComparisonContext` (filters; `highest`: hub ids with the highest value per column; `dominant`: per aggregate column and hub);
  - `TimeSeriesContext` (`group_by`, `period_stats` per series);
  - `HubBreakdownContext` (the hub's building-loss index cell; `index_rank` and per-hazard `hazard_ranks` among all active hubs as `RankAmongHubs {rank, of, tied_with}`, where `of` counts hubs with a comparable value; dominant hazard and share; `shares` of the index per hazard (Not Applicable → 0); `category_totals`; `peer_hub_ids`). Rows are the 10 hazards with `building_loss_rate` and `building_expected_annual_loss`, largest rate first;
  - `HubListContext`.
- **Model validators enforce the invariants:**
  - every cell key matches a column;
  - `rank` exists only for `ranking`;
  - `period_label` exists only for `time_series`;
  - the unit comes from the Metric Registry;
  - each exclusion has a reason.
- **Extension** means adding an enum value or a context variant, which is checked at validation time. Engine tests construct each kind.

### 5.4 Final response (LLM → app)

```text
AgentAnswer = {
  answer: str,                       # markdown narrative; recommendations per §4.4
  evidence_ids: [str],               # all evidence relied on (validated: exists, same conversation, succeeded)
  components: [Component] (≤ 4),     # references + view options only — no numbers
  caveats: [str] (≤ 5),
  premise_check?: str,               # when the user's assumption is not supported
  suggestions?: [str] (≤ 3)          # [P2] contextual follow-up prompts
}
Component = {type: "table"|"bar_chart"|"line_chart"|"metric_cards"|"breakdown", evidence_id,
             columns?: [col_key], top_n?: int, sort?: {column, order}, hub_ids?: [id], title?: str}
```

Implemented (M6) as **one** component model (`contracts.TableComponent`, name kept from M1 so the schema stays additive) whose `type` is the enum above; every type takes the same view options.

**The output validator** (`@agent.output_validator`) checks (including D36 numerical grounding, `app/grounding.py`: every number and rank claim in the answer, premise check, caveats and component titles must be derivable from the cited evidence; see the module docstring for the accepted forms):
- evidence IDs and their conversation scope;
- that component types are compatible: `line_chart` needs `time_series`; `breakdown` needs `hub_breakdown`; charts and cards need metric columns; `metric_cards` shows at most 12 values (`presentation.component_problem`, called by the validator);
- that referenced columns exist; [M12, P6] display-only keys (`hub_name`, `hub_id`, `rank`, `period_label`, `hazard`, …: `presentation.DISPLAY_KEYS`) in `columns` or `sort` are dropped first (`presentation.without_display_keys`), unknown keys are still rejected;
- size limits;
- [M4b] wording (`grounding.internal_identifiers`, `grounding.recency_claims`) over the answer, premise check, caveats, component titles and suggestions: **QA-10** rejects known snake_case identifiers anywhere (metric ids, hub ids such as `st_louis`, period tokens such as `last_n_years`, tool names, matrix kinds, cell statuses, and therefore column keys `metric:period`), any snake_case or `key:value` token in inline code, a known identifier in inline code (`` `denver` ``), a bare hub id in parentheses or brackets (`(denver)`), FEMA hazard codes (HRCN, IFLD) and evidence ids (E1) anywhere; hub and hazard names pass. **QA-12** rejects "until/through/up to/as of today|yesterday|now|the present" and "up to date" in any answer.
- [M4b] comparisons (`grounding.misattributed_comparisons`, D36 gap): a sentence naming exactly two hubs with one "a vs b" pair is rejected when a and b belong to the other hub (and not to the named one) or when "higher/more/exceeded" vs "lower/fewer" contradicts a and b. Other comparisons are not parsed (residual risk; instructed instead).
- [M4b] sentence splitting for D36 (`grounding.sentences`): periods in common abbreviations (St., Ft., Mt., U.S., e.g., vs., Inc., …) and in hub names never end a sentence, so a rank claim is checked against the hubs it names ("St. Louis, MO ranks 2nd" was split and wrongly rejected).
- [M12, P5] a rank claim with a pronoun or implicit subject ("Its index ranks 5th of 8, and Houston … have higher") may also belong to the hubs of the previous hub-naming sentence and the focus hub of a cited breakdown; this only widens the hubs the sentence names.
- [M12, D73] arithmetic claims (`grounding.check_claims`): a number written as a sum ("combined", "together", "a total of"), a difference ("N more … than", "higher by", "a gap of") or a ratio ("N times", "Nx", "N% higher", "twice as") must be a value the evidence holds as such (aggregate and category totals, weather totals and counts, series changes, shares, coverage), even if it happens to equal another value. A category total held only in a breakdown's context must name its category, not list only part of its hazards, and be shown by a component of its evidence.
- [M12g, D79] dollar amounts per $1M: `$` before an integer with trailing zeros is a rounding ("$1,400" for 1,419); "$1M" / "per $1 million" is part of the unit, never a claim; "<$0.01" passes only when a cited value is between 0 and $0.01; an old-unit value (0.189 for $1,895) is rejected as unsupported.
- [M12g, D79] after validation (no model call, no repair spent), `agent.at_shown_precision` rewrites a number in the answer, premise check or caveats that equals a cited cell's raw value at more decimals than its `shown` text to that text (`grounding.round_to_shown`: exact match at the written precision, exactly one candidate text; question numbers, dates and numbers glued to words are untouched; idempotent), so the stored answer, the display and copied text agree.

On failure it raises `ModelRetry`, allowing one repair. All text problems (wording and D36 grounding) are returned in **one** corrective message, because the output gets a single repair; each rejected number names the closest evidence values and each rejected rank the ranks of the hubs in its sentence (`grounding.claim_hints`), so one repair suffices. [M12] Each hint quotes the sentence the claim failed in.

[M4b] **Compact tool results** add, for the model only: `shown` on every row and exclusion cell (`presentation.display_text`: the value at the UI's display precision, or the status words) and `hazard_names` (code → display name) for the FEMA codes the result contains.

**"Show as a table" / "only the top three"** is answered with an `AgentAnswer` that references the earlier `E#` with new view options. It needs **no tool call and no source request** (P6).

### 5.5 Run view (app → UI)

```text
RunView = {
  run_id, conversation_id, seq, user_text, status: "running"|"complete"|"partial"|"failed",
  answer_markdown?, premise_check?, caveats, suggestions?,
  components: [{type, title, evidence_id, columns, rows, units, view, csv_url}],     # fully resolved from evidence
  sources: [{name, dataset_version|model, period?, accessed_at, attribution_text, url}],
  limitations: [{code, text}],
  trace: {events: [{seq, kind, name, status, started_at, duration_ms, detail, evidence_id?,          # from run_events
                    arguments?, input_tokens?, output_tokens?, source_requests[], cache?, warnings[]}],  # [M5b]
          usage: {model_id, requests, input_tokens, output_tokens, cost_usd?}, duration_ms},
  error?: {code: "DEADLINE"|"LIMIT"|"PROVIDER"|"OUTPUT_INVALID"|"INTERNAL", message, retryable},
  source_issues: [{source, code: SourceErrorCode, hubs, evidence_ids, retryable, message}]           # [M5b] QA-17
}
```

**[M5b] Analysis Trace (QA-09/11/13, D44):**
- `status` per event: `ok | rejected | error | reused | partial | failed`. A tool whose source failed for some hubs is `partial`; for every hub (nothing retrieved, every cell `unavailable`) `failed`; `detail` then gives the readable reason (QA-11). Such evidence is still stored and citable but never reused for a later identical request (it is fetched again).
- Tool events: `arguments` (the actual arguments as compact JSON, null fields omitted), `source_requests` (`SourceRequestTelemetry`: source, attempts, retries with reason and wait, duration, outcome, typed error code), `cache` (`TraceCache`: hits, misses, expired, stale served, de-duplicated; QA-13 "cached"), `warnings` (per-hub source failures, clipping, stale data). A `reused` event carries the reused `evidence_id`. Collected with `record_source_telemetry()` around each tool and stored in the tool event's `payload_json`.
- Model-request events: `input_tokens`, `output_tokens`; `detail` says what the response did ("called rank_hubs", "wrote the answer"). Errors keep their raw text in `detail` (never in the banner).
- `usage` is filled for every outcome (complete, partial, failed) from the model-request hook, with the cost estimate of `usage.usage_view` (`config.MODEL_PRICES`; `null` for unpriced models, never 0). D44: the UI shows tokens and cost only inside the trace's collapsed "Usage details".
- `error.message` is a fixed, user-readable text per code (e.g. "The analysis took longer than its time limit."); the raw failure is the `run_error` / `model_request` event in the trace. A deadline adds a `run_error` event "RunTimedOut: the analysis exceeded its 90 s deadline".

**Resolved component (M6, `contracts.ResolvedTable`, one shape for every type; built by `presentation.resolve_component`):**

```text
ResolvedTable = {type, title, subtitle?, evidence_id, matrix_kind, axis_label,
                 columns: [{key, label, unit, decimals, significant_digits?, min_decimals?, display_floor?,
                            help?, dimension?, period?}],   # [D79] label = short header; help = one sentence
                 rows: [{hub_id, hub_name, rank?, tied_with, dominant_hazard?, dominant_share?, hazard?, period_label?,
                         cells: {col_key: Cell}}],                 # the resolved view: what the table and CSV show
                 excluded: [{hub_id, reason}], hub_names: {hub_id: name},
                 series: [{key, label, column_key, hub_id?, points: [{label, cell}]}],   # bar_chart, line_chart, breakdown
                 cards: [{hub_id, hub_name, column_key, label, unit, decimals, hazard?, period_label?, cell}],  # metric_cards
                 notes: [str], csv_url,
                 breakdown?: {hub_id, index: Cell, index_rank: {rank, of, tied_with}, dominant,       # [D50, M5b]
                              hazards: {HAZARD: {share, rank: {rank, of, tied_with}}}, category_totals}}
```
- Every value is a `Cell` copied from the stored `Matrix`; the view only selects, orders and cuts rows and columns.
- Chart points are placed by hub (ranking, comparison), period (`time_series`, one series per hub) or hazard (`hub_breakdown`). One axis per chart: columns whose unit or dimension differs from the first are not plotted (listed in `notes`), so Physical Asset Risk and Disruption Exposure are never merged. [M12, D73] Also left out: another hazard's FEMA frequency, and a column whose largest value differs from the first column's by more than 50× (`MAX_AXIS_SCALE_RATIO`). A chart title names only plotted columns (the model's title is kept unless it names a left-out one); the note points to the answer's table when it shows those columns, otherwise to the CSV. The subtitle says what each source's numbers are: FEMA "long-term estimate, not a specific year" or "long-run annualized frequency over each hazard's record period"; ERA5 "modelled reanalysis history for this period". A breakdown CSV lists the category totals it shows. Missing values are gaps, never 0.
- Display precision (QA-07, [D79] `metrics.DISPLAY_RULES`): a unit's rule sets `significant_digits`, `min_decimals` and `display_floor`; places = max(places for the significant digits, `min_decimals`), and a value between 0 and the floor reads "<floor". `$ per $1M/yr`: 3 significant digits, whole dollars from $100, "<0.01" below a cent (1,895; 245; 2.69; 0.0123; <0.01). FEMA frequencies (`events/yr`, `days/yr`, `modelled events/yr`): 2 significant digits with at least 1 decimal (14.6; 2.0; 0.27). `%/yr` (old evidence): 3 significant digits. Other units (weather) use the metric's `decimals`, unchanged. `metrics.format_display` and the UI's single shared formatter (`format.ts`) implement the same steps; the CSV parity test checks them against each other.
- [D79] Plain labels: a column header is the hazard name, the category or "All hazards" ("Measure · Hazard" when one view mixes measures; a hub breakdown's columns are per hazard row and show their measure; weather keeps its label). The subtitle says the measure (e.g. "Expected annual building loss per $1M of building value", "FEMA annualized frequency (long-run average), 2005–2024 record"), the period, the grouping and the source basis; the unit sits under the header, on the axis and on cards. The default title is the hazard or category names ("Winter building-loss index" for a category's index; the registry label for an all-hazards total). Chart notes are one short sentence ("Winter Weather and Cold Wave frequencies aren't on this chart (different measure); see the table."; reasons: different measure, frequencies compare within one hazard only, very different scale). The CSV keeps each column's self-contained label.
- Caveats that restate a limitation already shown are dropped (QA-05, `presentation.dedupe_caveats`); the Limitations section is the canonical place for methodological limitations.
- `RunView.suggestions` carries `AgentAnswer.suggestions` (chips).
- [D50, M5b] `breakdown` is set for components of a `hub_breakdown` result: copied exactly from `HubBreakdownContext` (never recomputed), so the index rank and each hazard's share of the index and loss-rate rank among the active hubs are visible (QA-16). The breakdown list shows "share 68%" and "#1 of 8" per hazard; the subtitle shows "Index rank #1 of 8".
- [D51, M5b] Readable periods: a weather column label is "<metric> — <period>" with the period as the UI writes it (`periods.readable_period`, mirror of `display.ts periodText`: "2025", "2021–2025", "Mar 2025", "1 Jan – 1 Dec 2026"); monthly rows are "Mar 2025". Column keys keep the machine token (`snowfall_days:2026-01-01..2026-12-01`, D35), so evidence, components and reuse keys are unchanged. Exclusion reasons use readable statuses and hazard names ("insufficient data building loss rate (Tornado), not < 1"). The D36 check accepts the day numbers and years of a column's effective and requested period.

### 5.6 Partial results and errors

| Failure | Behaviour |
|---|---|
| A source fails for some hubs | Rows are marked `unavailable` with a warning. The rest of the evidence stays valid and the agent explains the gap. [M5b, QA-17] The cells carry `Cell.source_error` (the `SourceErrorCode`), an exclusion reads "unavailable: Open-Meteo did not respond in time; try again later" (a source that answered without data still reads "no weather data for the period"), `RunView.source_issues` gives the answer's warning, and the tool event is `partial` / `failed` (`engine.apply_source_failures`, pure, after the builder) |
| Run-level failure: `RunTimedOut`, `UsageLimitExceeded`, a provider error after SDK retries, or output repair exhausted | Status is `partial` if the run produced **or reused** evidence ([M5b] a run whose only tool call was `reused` is partial too). Components are built from that evidence by `presentation.build_degraded()` (titles "Partial result: <metric labels>"), with a fixed, readable status message and **no LLM text**. Otherwise status is `failed` with an error code |
| Messages on failure | Kept: `RunTimedOut.all_messages()` / `capture_run_messages()` are stored in `runs.model_messages_json`, so a follow-up can continue ([M4b] repaired on replay, §4.2) |
| [M9, D72] Process stopped mid-run (crash, restart, redeploy) | At startup, `store.fail_interrupted_runs` (one `UPDATE`) marks every run still `running` as `failed` with `ErrorCode.INTERNAL`, `retryable: true` and the message "The analysis was interrupted because the server restarted before it finished. Ask again." (`agent.INTERRUPTED_RUN_ERROR`). The resumed conversation shows the failure banner with Retry, never a pending answer. Assumes one process per database (single instance) |
| [M4b] Conversation deleted while its question runs (D40, approved option b) | The delete stands. Every run_events write checks, in its own transaction, that the run still exists (`store.RunMissingError`, nothing written); the agent marks the run gone, stops at that point and makes no further writes (no error events, no `finish_run`); `start_run` refuses a deleted conversation the same way. `POST …/messages` answers **404** "Conversation not found (deleted during the analysis)"; nothing of the conversation is recreated |

[M5] **Source error codes** (`contracts.SourceErrorCode`, carried by `SourceError.code`; not part of the HTTP API until M5b puts them in the trace):

| Code | Raised when | Retried by `sources/http.py` | Run-level `ErrorCode` |
|---|---|---|---|
| `SOURCE_TIMEOUT` | Every attempt timed out | Yes (≤2) | — (row `unavailable`) |
| `SOURCE_RATE_LIMITED` | HTTP 429 after the retries, or a `Retry-After` longer than `SOURCE_MAX_RETRY_WAIT_S` (never retried early) | Yes (≤2) | — (row `unavailable`) |
| `SOURCE_UNAVAILABLE` | 5xx, connection failure, upstream server error inside HTTP 200, or no data published yet | 500/502/503/504, connection failures and body errors: yes (≤2); other 5xx: no | — (row `unavailable`) |
| `SOURCE_REJECTED` | Non-retryable 4xx, or an upstream client error inside HTTP 200 | No | — (row `unavailable`) |
| `SOURCE_INVALID_RESPONSE` | Non-JSON, wrong shape, or failed validation (default code) | No | — (row `unavailable`) |
| `SOURCE_DEADLINE` | The run's remaining time cannot fit another attempt or wait (fail fast) | No | `DEADLINE` |

Source failures are row-level by design (`unavailable` + warning). [M5b, D41] No path was found where a source failure ends a whole run: every `SourceError` is caught per source (FEMA) or per hub (Open-Meteo) and becomes `unavailable` cells; a whole-source outage still completes the run (tested), so `ErrorCode.SOURCE` was not added. The run deadline reaches the sources as `Deadline.from_remaining(ctx.remaining_time())`. `SourceError.run_error_code` maps `SOURCE_DEADLINE` to `DEADLINE`; any other source error that escapes a tool is unexpected and maps to `INTERNAL`. `SourceError.retryable` is true for TIMEOUT, RATE_LIMITED, UNAVAILABLE and DEADLINE. Each failed request carries its `SourceRequestTelemetry`.

### 5.7 CSV export [P2]

`matrix_csv(evidence, view)` writes the **same resolved rows and columns** the component shows, using the same view options. Values are full precision with unit and status columns. The UI formats the same values with one shared formatter.
- **Test invariant:** formatting a CSV value gives exactly the displayed value.
- A header comment line carries the evidence ID, dataset version, period and FEMA/Open-Meteo attribution.

Implemented (M6, revised in M5b for QA-18/D39/D50): `GET /api/conversations/{id}/evidence/{eid}.csv?view=<component JSON>`; each component's `csv_url` carries its view. One line per (row, column): `rank, hub_name, hazard, period, metric, unit, value, status, valid_days, expected_days, value_date, share_of_index, rank_among_hubs`. Data rows are readable: hub names, hazard names, `metric` labels (D35), statuses `Value | Zero | Not applicable | Insufficient data | Unavailable` (a failed source adds ": source failed (...); try again later"). Machine keys appear only in the header lines: `# Column <key>: <label> [unit] | source <name and version, not repeated> | period | display precision` and `# Hub <hub_id>: <name>`. [M9, D72] Text cells are formula-safe: a leading `= + - @`, tab or CR gets a `'` prefix and line breaks become spaces (numeric cells are unchanged); untrusted text in `#` lines is single-line, and a comma-separated part starting with a formula character gets the same prefix. Values are plain decimals with the digits of `repr(float)` (shortest round-trip, never scientific notation). Hub breakdowns add `# Building-loss index of <hub>: <value> $ per $1M/yr | rank 1 of 8 among active hubs` (D79; the loss column's unit) and, on loss-rate lines, `share_of_index` (0..1, full precision) and `rank_among_hubs` ("1 of 8"). The parity test spans both languages: `backend/tests/test_presentation.py` writes/checks fixtures under `frontend/src/test/fixtures/`, and `frontend/src/test/csv-parity.test.ts` (`npm test`) formats CSV values and displayed cells with the shared formatter and requires identical text.

## 6. Persistence (SQLite, stdlib `sqlite3`; C2)

```sql
PRAGMA foreign_keys = ON;
CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT, updated_at TEXT);
CREATE TABLE runs (                         -- one user question + its outcome (UI messages are derived from runs)
  id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, user_text TEXT NOT NULL,
  status TEXT NOT NULL,                     -- running | complete | partial | failed
  answer_json TEXT,                         -- validated AgentAnswer (null on degraded/failed)
  model_messages_json TEXT,                 -- Pydantic AI messages of this run (incl. partial on failure)
  model_id TEXT, usage_json TEXT, error_json TEXT, started_at TEXT, finished_at TEXT,
  UNIQUE (conversation_id, seq));
CREATE TABLE run_events (                   -- trace + evidence store (C2/C3)
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  conversation_id TEXT NOT NULL, seq INTEGER NOT NULL,
  kind TEXT NOT NULL,                       -- model_request | tool_call | tool_validation | output_repair | fallback | run_error
  name TEXT, status TEXT NOT NULL,          -- ok | rejected | error | reused | [M5b] partial | failed
  started_at TEXT, duration_ms INTEGER, payload_json TEXT, error TEXT,
  evidence_id TEXT, request_key TEXT, result_json TEXT,     -- set only for successful tool_call events (immutable)
  UNIQUE (conversation_id, evidence_id));
CREATE INDEX run_events_reuse ON run_events (conversation_id, request_key);
CREATE TABLE source_cache (                 -- FEMA per county×NRI_VER; weather per lat/lon/tz/model×year (C6)
  key TEXT PRIMARY KEY, source TEXT NOT NULL, request_json TEXT NOT NULL, payload_json TEXT NOT NULL,
  dataset_version TEXT, fetched_at TEXT NOT NULL, fresh_until TEXT);
-- [P2] hub management (P3, D26; migration added in M7, seeded from hubs.json on first start):
CREATE TABLE hubs (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, name TEXT NOT NULL,
  lat REAL, lon REAL, county_fips TEXT, county_name TEXT, state TEXT,
  census_region TEXT, census_division TEXT, timezone TEXT,
  status TEXT NOT NULL,                     -- active | archived (CHECK)
  resolution_json TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE hub_revisions (               -- append-only: every revision of every hub
  hub_id TEXT REFERENCES hubs(id), revision INTEGER, name TEXT, lat REAL, lon REAL, county_fips TEXT,
  county_name TEXT, state TEXT, census_region TEXT, census_division TEXT, timezone TEXT,
  resolution_json TEXT, created_at TEXT, PRIMARY KEY (hub_id, revision));
-- [D70] alerts (bonus A1; migration 3, IF NOT EXISTS; independent of conversations):
CREATE TABLE alert_rule_state (rule_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,  -- metric+hubs+order hash
  last_checked_at TEXT, last_status TEXT, last_detail TEXT, last_good_at TEXT, metric_json TEXT);
CREATE TABLE alert_snapshots (             -- the last GOOD snapshot per (rule, hub); replaced on each good check
  rule_id TEXT, hub_id TEXT, hub_name TEXT, revision INTEGER, status TEXT, value REAL, display TEXT,
  rank INTEGER, ranked_of INTEGER, comparable INTEGER, state_json TEXT, checked_at TEXT,
  PRIMARY KEY (rule_id, hub_id));
CREATE TABLE alert_events (id TEXT PRIMARY KEY, rule_id TEXT, checked_at TEXT, hub_id TEXT,
  changes TEXT, event_json TEXT);           -- append-only
```

**What each requirement needs:**

| Requirement | Where it lives |
|---|---|
| Conversations and messages | `conversations` + `runs` |
| Actual model and tool calls, retries, repairs, fallbacks, timings | `run_events` (via Hooks) |
| Tokens | `runs.usage_json` + `model_request` payloads |
| Validated results and evidence references | `tool_call` events with `evidence_id` + `result_json` |
| Partial results | Evidence is written as each tool succeeds; partial messages are kept |
| Runs that fail before any tool | `runs.status = failed`, `error_json`, `model_request` / `run_error` events |

**Evidence rules:**
- **Identity:** `E#` is sequential per conversation and immutable once written.
- **Versioning:** `result_json` embeds the hub snapshots (with revision) and dataset versions.
- **Reuse:** the same `request_key` within the conversation gives `status = reused` (no new evidence). A key built from a different hub revision or dataset version never matches. [M5b] Only `ok` evidence is reused: `partial` / `failed` evidence (a source failed) is fetched again. [D69] Within one run, a repeated identical call returns the evidence with a notice ("Already retrieved as E1 in this run"); the second repeat gets a corrective `ModelRetry` asking for the final answer (only while the tool has a retry left). Reuse across runs is unchanged.
- **Isolation:** every lookup filters by `conversation_id`.
- **Deletion:** deleting a conversation cascades to its runs and events. `source_cache` and `hubs` are untouched. A run in flight at that moment stops at its next write and recreates nothing (D40, §5.6).
- **Traceable reuse (M4b):** a `reused` tool event stores the evidence id it returned in `payload_json`; the RunView trace shows it as the event's `evidence_id`.
- **Schema management:** `store.init_db` applies a versioned, append-only `MIGRATIONS` list at startup, tracked with `PRAGMA user_version` (each migration in its own transaction; applied migrations are never edited). No ORM and no external migration framework such as Alembic (local, single user). **Why SQLite:** zero-ops, transactional, inspectable, enough for local single-user use.

## 7. Data sources, cache, availability and freshness

| Source | Request | Cache key and policy | Freshness disclosed |
|---|---|---|---|
| FEMA NRI v1.20 counties | One POST `STCOFIPS IN (…)` for the missing counties; selected fields | Per `county × NRI_VER`; persistent; refreshed on version change | Dataset version and access time |
| Open-Meteo archive (ERA5) | One request per hub for the missing contiguous range; all 7 daily variables; `models=era5`; hub timezone | Split into **calendar-year chunks** per `lat/lon/tz/model × year` (C6, built in M3 with grouping), so overlapping periods (2025, then 2021–2025) are reused. A chunk is stored **permanently only when it is complete**: every day in the chunk lies before today − 7 days AND every requested variable is non-null for every day. Chunks with any null or recent day keep `fresh_until` = next day and are re-fetched; they are never promoted to permanent by age alone | Period, coverage, "modelled ERA5, not station-measured" |
| [P2] Open-Meteo Geocoding, Census Geocoder | Onboarding only | Not cached (rare, interactive) | Attribution shown in the Hubs view: Open-Meteo (CC BY 4.0) with location data based on GeoNames (CC BY 4.0); Census Geocoder non-endorsement notice |

[M3] Open-Meteo implementation details: requests always fetch **whole calendar years** (the current year up to yesterday), so every chunk is one year; units are explicit (`celsius`, `kmh`, `mm`, `iso8601`); a response is rejected (and nothing cached) unless the timezone echoes the request, the units match, the dates are exactly the requested sequence and every variable is aligned. A chunk's freshness is judged against the run clock (`TODAY_OVERRIDE`). When a fetch fails and every missing year has an expired chunk, the expired chunks are served and the source is flagged `stale`. `check_availability` (onboarding, M7) makes one uncached request for a settled 7-day window (today − 14 … today − 8).

**Availability:**
- ERA5 is available from 1940-01-01; the last ~5 days may be null and are reported through coverage.
- FEMA is release-based: values are never presented as statistics for a particular year (D-constraint).
- Open-Meteo nulls reduce coverage and are never zero.
- FEMA statuses follow D10.

**Freshness and outages:**
- **Request-scoped de-duplication:** concurrent identical source requests share one in-flight future.
- **Stale cache on outage:** when a source fails and a stale cache entry exists, it is used and flagged `stale` in `sources`.

## 8. Request lifecycle

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant AG as Agent (Pydantic AI)
  participant LLM
  participant T as Tools → engine
  participant S as sources + cache
  participant DB as SQLite
  UI->>API: POST /conversations/{id}/messages {text}
  API->>DB: insert run(running); load history + evidence index
  API->>AG: run(text, history, deps(clock), limits, timeout)
  loop agent decides (≤ request_limit steps)
    AG->>LLM: instructions + catalog + hubs + evidence index + history
    LLM-->>AG: tool calls (parallel allowed) or AgentAnswer
    par each tool call
      AG->>T: validate → resolve period → reuse? → build_matrix
      T->>S: consolidated, deduplicated, cached requests
      T->>DB: run_event(tool_call, E#, result) [+ hooks: timings/errors]
      T-->>AG: compact Matrix
    end
  end
  AG->>AG: output validator (evidence ids, components) ≤ 1 repair
  AG-->>API: AgentAnswer + usage + messages
  API->>DB: finish run (answer, messages, usage)
  API-->>UI: RunView (resolved components, sources, limitations, trace)
```

| Scenario | Flow (the agent chooses; this is the expected shape) |
|---|---|
| **Simple** ("What % of days in Denver last year had snowfall?") | `compare_hubs({hub_ids:[denver]}, [snowfall_percentage, relative:last_calendar_year])` → 2025 → one cached or new request → `metric_cards` |
| **Dependent multi-step** ("Compare the three highest-risk hubs and show how their snowfall changed over the last five years") (grouping built in M3, D25) | Round 1: `rank_hubs(aggregate_building_loss_rate, limit 3)` → E1. Round 2: `compare_hubs({hub_ids: top3}, [total_snowfall, last_n_years 5], group_by: year)` → E2 (year-chunk cache) → `table(E1)` + `line_chart(E2)` + caveat `DESCRIPTIVE_NOT_TREND` |
| **Threshold filter** ("Hubs with > 30 freezing days in 2025, ranked by annual building-loss rate") **[P2]** | One call: `rank_hubs(aggregate_building_loss_rate, hubs: {filters: [{freezing_days 2025 > 30}]})` → the Matrix includes the filter column and `excluded` |
| **Follow-up / view change** ("Show only the top three as a bar chart") | No tool call: `AgentAnswer.components = [bar_chart(E1, top_n 3)]`. The trace shows one model request and zero source requests |
| **Follow-up needing new data** ("And Minneapolis?") | The agent reuses the period from E-history → a new `compare_hubs` for Minneapolis; the 2025 chunk is a cache hit if warmed |
| **Partial failure** | Open-Meteo times out for one hub after 2 retries → that row is `unavailable`, others are fine → the narrative explains. If the LLM provider fails or the deadline passes → `partial` `RunView` from stored evidence (degraded, no narrative); the trace shows the failing event |

## 9. Frontend experience

The visual style is professional, quiet and data-focused: neutral palette, one accent colour, and status colours only for status. No dashboard wall.

**Design tokens (M6b).** Defined once in `frontend/src/index.css` (Tailwind 4 `@theme static`, so every token is also a CSS variable for Recharts) and used as utilities (`bg-surface`, `text-muted`, `border-line`, `text-accent`, `rounded-panel`, `text-figure`). Light theme only.
- **Colour:** slate neutrals (`page`, `surface`, `subtle`, `line`, `line-strong`, `ink`, `ink-2`, `muted`, `faint`), aligned with the shell's `slate-*` classes; one accent, a deep "isobar" blue (`accent` `#1d5c9c`, also single-series data marks); status colours `warn` (partial coverage, insufficient data), `danger` (unavailable, failed, errors) and `ok` (passed checks), each with a `-soft` fill; eight categorical `series-*` slots with no warm hue, because warm means risk or a problem. Every status also has words or a glyph (◐ partial coverage, ✓/✗/! checks); colour is never the only signal.
- **Type:** system stack only (Segoe UI Variable on Windows); scale `caption` 12 · `meta` 13 · `body` 14 · `prose` 15 (answer text, max 72ch) · `title` 18 · `figure` 28; tabular figures wherever numbers line up.
- **Shape:** radius `chip` pill · `control` 12 · `panel` 18 · `composer` 24 (M12, D74: rounder, calm; chips, suggestions, buttons and icon buttons are pills or circles); panels sit on hairlines (`shadow-panel`), only tooltips and floating controls rise (`shadow-pop`, dark `tip` surface). Spacing is Tailwind's 4 px scale.
- **Cursor (M12, D74 U15):** enabled buttons, links, disclosures, selects, checkboxes and radios show the hand cursor; disabled controls show "not allowed".
- **Fields and icons (M12, D74):** every input, textarea and select uses `text-field` (16 px; 14 px only on screens >= 48rem with a fine pointer), so iOS never zooms on focus. Icons are `lucide-react` through `components/Icon.tsx`: 16 px or 14 px, one 1.5 px stroke, decorative (`aria-hidden`) beside a text label.
- **Layout and direction (M12, D74):** the page is `100dvh` with safe-area insets (`viewport-fit=cover`). Below `md`, navigation is a push drawer: the workspace slides right as a rounded card that stays partly visible (tapping it or Escape closes; focus moves in and back; transform-only, instant under reduced motion), and a floating header (round menu button "Open navigation" and a title pill naming the product and the open conversation, centred on the screen (D74 U22), 95 % opaque with blur) sits over the content, with a page-coloured fade band behind it so scrolled content never reads through (D74 U20). User text, answer prose, suggestions, caveats and the question box use `dir="auto"`, so Hebrew or Arabic reads right to left; numbers, tables and charts stay left to right. The user's question is a right-aligned accent bubble (white, medium weight, one tighter corner); answers stay plain prose, and turns are separated by a hairline.
- **Display rules:** numbers only through `format.ts`; label and period wording through `display.ts` (readable periods such as "1 Jan – 1 Dec 2026", the period named in a label only when columns differ in period, round axis ticks); bars over categories are horizontal, bars over periods vertical; short bar sets carry direct value labels (D44).

### 9.1 Welcome screen (P2 decision, [P1])
- A headline ("AI Weather Risk Analyst") and one line on what it does.
- **Network overview**, computed from `GET /api/hubs` and `/api/health`: hub count, a list grouped by Census region, data sources and versions (FEMA NRI v1.20; Open-Meteo ERA5 1940–present). There is no map, and **no LLM call on load**.
- **Starter questions** as chips. Clicking one sends it as an ordinary prompt: "Which distribution hubs are most at risk?" · "Analyze winter disruption across the Midwest" · "Compare Miami and Houston" · "Where should we prioritize resilience investments?"
- A free-form input.
- [M12, D74 U16] The network panel is compact: the title with one summary line (hub count and hubs per Census region), the hubs as small pills, and one line naming the two dimensions and their sources; the model id is not shown (only a missing API key, as a small warning). On a 390 px phone it is about a quarter of the screen.

### 9.2 Chat workspace [P1]

**Each assistant answer contains** (M6 order, QA-06: direct answer first, then evidence, then explanation):
1. **Premise-check callout**, when present.
2. **Narrative** (markdown, rendered by a small dependency-free parser: headings, lists, emphasis, code; QA-04). Its first paragraph (with any heading above it) is shown before the components as the direct answer; the rest follows the components.
3. **Components** in the order the agent chose:
   - `DataTable`: [M12, D74 U18] a plain hub × period series with one metric is pivoted (one row per hub, one column per period, metric and unit above; sticky hub column on phones; CSV unchanged); otherwise a rank column, equal ranks shown, status badges (N/A, insufficient, unavailable), units in headers, excluded hubs listed under the table as "Not ranked" rows with their reason (QA-05: listed once per answer; a chart or cards of the same evidence don't repeat them);
   - `MatrixChart`: Recharts bar or line, with units and the period in the subtitle;
   - `MetricCards`;
   - `Breakdown`: hazard shares as a horizontal bar; [M12, D73/D74] under the loss-rate list, each hazard category's total (building-loss index, with the hazards it covers), copied from `breakdown.category_totals` and formatted with the loss-rate column's rule (`format.categoryTotals`), the same values and order as the CSV's category lines. [D74 U19] Compact by default: the first 4 hazards with a value, then "Show all 10 hazards" (the evidence's rows sliced, never recomputed); the category totals are under a "Category totals" disclosure, closed by default but present in the DOM. Component notes are muted. [D74 U25] Ranks and shares in words ("3rd of 9 hubs" with a sentence in the tooltip, "89% of this hub's total", no share for a hazard without a value), the header "Ranks 6th of 9 hubs overall", and one muted line explaining the bars.
   - [D74 U24] Table value cells carry a thin, decorative bar under the number (value relative to the largest in its displayed column; none for missing, insufficient, not applicable, zero or negative values; never across columns). Chart tooltips show coverage only when partial.
4. **Caveats.**
5. **Suggestions** as chips [P2].
6. **Sources and periods** (collapsible): the FEMA citation statement, Open-Meteo CC BY attribution, versions and access times, and cache freshness.
7. **Limitations** (collapsible).
8. **Analysis Trace** (collapsible): an ordered list of events (model request, tool call with its arguments, reused evidence, repair, fallback, error), each with status and duration, plus a usage and cost line.

**Message actions:** copy the answer as text **[P1]**, and CSV download per table or chart **[P2]**.

**Composer (M12, D74).** One rounded, frosted box floating over the conversation at the bottom of the viewport (sticky in the flow, so the end of the conversation always clears it; no band behind it; D74 U23), with safe-area padding. While the reader is not at the end a round "Scroll to the end" button floats above it (the "New answer" pill when an answer arrived out of view).

**Live progress and reveal (M12, D74 U21).** While a question runs, its turn polls `GET …/progress` every 800 ms and lists the latest four steps in words (`progress.ts`, tool lines through `traceSummary.ts`) under the elapsed seconds; a polite live region announces each new step. A live answer then reveals at paragraph level within about 1.2 s (direct answer, explanation, components, then the rest; instant under reduced motion); answers loaded from history render at once. Token streaming stays not built (D70). The question box grows with its text up to `min(40dvh, 10rem)`, then scrolls; while the text fits one line the mic and send buttons sit beside it, otherwise on a row below. Enter sends and Shift+Enter adds a line; only on a device with no fine pointer at all (`any-pointer: fine` false, a phone) return adds a line and the send button sends (D74 U14, `composer.enterSends`). Send is a round arrow button named "Ask", disabled while the box is empty and showing a spinner while an analysis runs (no cancel). On phones a chart tooltip stays inside the chart (pinned to its left edge on narrow charts) and a tap outside the chart dismisses it.

**Voice input (M10, D70 V1).** Frontend only; the backend, contracts and agent are unchanged, because a dictated question is ordinary `MessageRequest.text`. `frontend/src/speech.ts` wraps the browser's `SpeechRecognition` / `webkitSpeechRecognition` (local constructor type, no dependency): availability detection, one `en-US` single-utterance session with interim results, start/stop/cancel, and a user message per error (`not-allowed`, `no-speech`, `network`, `aborted`, `audio-capture`). A mic button between the question box and Ask is rendered only when recognition exists (Firefox: no button). It is a toggle (`aria-pressed`, a visible listening state and an `aria-live` status line); Escape or a second click stops listening; it is disabled while an analysis is pending. Interim text replaces itself in the box after the existing draft; the final text stays, capped at the 2000-character limit. **It never sends:** the user reviews the text and presses Ask, so a misrecognition cannot start a paid run. Typing, sending or leaving the view cancels dictation, so no late result overwrites the box. Errors show inline under the input in the alert style. The privacy disclosure (the browser's speech service, Google in Chrome or Microsoft in Edge, processes the audio; the app never receives audio) is the button's accessible description (`aria-describedby`) and tooltip, and the visible status line shows it during the first listening session, so keyboard and touch users see it too; later sessions show a shorter review hint. It needs a secure context (`http://localhost` or HTTPS) and no `Permissions-Policy` that blocks the microphone. Tests: `src/test/speech.test.ts` (fake recognizer) and E2E J9 (fake recognizer injected before load).

### 9.3 Conversation sidebar
- New conversation, list (newest first), select to resume **[P1]**.
- Rename and delete with confirmation **[P2]**.

[M4b] Implemented as one Linear-style navigation column (`ConversationSidebar.tsx`, 16 rem, left): product name, "New analysis", the Analyst/Hubs/Alerts views, then the conversations (title + last activity: time today, "Yesterday", weekday within a week, else the date; full timestamp in the tooltip; latest question as the item tooltip). Rename is inline (Enter saves, Escape cancels); delete asks for confirmation inline (focus on Cancel). Rename and delete buttons appear on hover or keyboard focus (always on touch screens, D74). The current view and the open conversation share one selected state, a soft neutral fill with medium weight; each conversation row has an icon, the title (truncated, full text in the tooltip) and the time on the right, under a "Recents" heading; "New analysis" is a dark pill at the bottom of the column; the open conversation is marked only while the Analyst view is shown (D74). States: loading rows, empty ("No conversations yet. Ask a question to start one."), error with Retry. Below the `md` breakpoint the column becomes a push drawer opened from a floating menu button (§9 Layout). Resuming loads `GET /api/conversations/{id}` (all RunViews; loading and error states in the workspace); the list refreshes after every answer; deleting the open conversation starts a new analysis. The analyst view stays mounted when switching to Hubs; "New analysis" lives in the column, so the navigation never shifts between views. The open conversation is remembered per browser (`localStorage`, guarded), so a reload lands on it (a deleted one falls back to a new analysis). A new question scrolls its turn to the top of the workspace, so the question and the "Analyzing" indicator are never behind the sticky input. When the answer arrives the view follows it only if the reader stayed at the end; a reader who scrolled up is not moved and gets a "New answer" pill instead (D74; instant under reduced motion). "New analysis" focuses the question box.

### 9.4 Hub management [P2]
A Hubs view with these functions:
- list active and archived hubs;
- **Add hub**: search a place or address → candidate list (state, county, timezone, population) → select → validation results (FIPS, FEMA record, weather availability) → activate;
- [M12e, D77] one location dialog for Add and Relocate (`HubLocationDialog.tsx`; a full-height sheet below 640 px): popular US cities before typing; place names autocomplete from 3 characters after 350 ms (`src/hubSearch.ts`: the previous request is aborted and a sequence number drops any stale response); 6 results, then "Show N more"; each result shows only "City, ST · County"; addresses and "lat, lon" are searched with Enter or Search; loading, empty and error (Try again) states; choosing a result runs the seven checks and waits for Activate / Apply. The table has Location (name, "County, ST"), Region and a "⋯" menu (Rename, Relocate, Archive; Restore for archived hubs); coordinates, FIPS, timezone and revision open in a details row; below a 32rem panel the region joins the muted line;
- rename;
- relocate (re-resolve → new revision);
- archive;
- restore an archived hub from the "Show archived" list (M7b, D44): inline confirmation like Archive, a status line on success or refusal, the restored row highlighted;
- attribution under the search results: "Location search by Open-Meteo.com (CC BY 4.0); location data based on GeoNames (CC BY 4.0)" with a link, and the Census Geocoder non-endorsement notice when Census data is used.

### 9.5 States
| State | Display |
|---|---|
| Pending | Elapsed time and the latest live progress steps (polling `GET …/progress`, D74 U21; no model text or values before validation); input disabled for this conversation |
| `partial` | Amber banner: what is available and what failed (`StatusBanner`, readable `error.message`; retry if `retryable`) |
| `failed` | Red banner with a retry button if `retryable` |
| [M5b] Source failed for some hubs | Amber "Some source data is unavailable" banner listing `source_issues` (with "Ask again" when retryable); the cells show "Unavailable" |
| [M5b] Analysis trace | `AnalysisTrace`: collapsed; steps with status icon and word, duration, a readable line of each tool call's request with the JSON arguments under "Details" (D74 U17, `src/traceSummary.ts`), cache/fetch chips, source requests with retries; tokens and cost only in its collapsed "Usage details" (D44). A rejected step the run fixed reads "self-correction" (neutral, reason kept) and is counted apart from issues (D74, `src/trace.ts`) |
| Network or backend unreachable | Inline error |
| Empty conversation | The welcome screen |

### 9.6 Alerts [bonus, D70; UX M12f, D78]
An **Alerts** view in the navigation column (`views/AlertsView.tsx`; states, counts, grouping and wording in `src/alerts.ts`, unit-tested in `src/test/alerts.test.ts`; D78, refined by D80), in monitoring order: a header with **Check now** (`POST /api/alerts/check`); a status strip of three tiles: **Status** (Active / Needs attention / Not compared / Not started, with "Watching N rules, M hubs"), **Last check** (time, and "All N rules compared" or "K of N rules not compared") and **Checks** ("Manual": checks run when someone presses Check now; no internal schedule exists, an external scheduler can call the same endpoint); one headline (`role="status"`: not started, "Monitoring started" after the baseline, "No changes", "N changes in the last check" counted as the reader sees them, with the alert count when grouped, "Nothing could be compared") with notes for rules not compared and rules that failed, and "The check failed" (`role="alert"`) when the request fails, keeping the last good data on screen; **Recent changes**: the latest check with changes in separate sections (Risk and exposure: own value changed, "Risk change" for physical asset risk and "Exposure change" for disruption exposure; Rankings: other hubs' values moved the rank; Data coverage; Network activity), each change explained in words from the snapshots ("Freezing days rose from 6 to 7 in the last 90 days (one more day with a modelled minimum below 0 °C)"); every alert of a check caused by hubs joining or leaving (`joined`/`left`, `rank_cause: hub_set`) is ONE expandable network event ("Chico, CA was added to monitoring · 2 rules · 5 other hubs moved down one place") listing every alert per rule; older checks behind "N earlier changes" (nothing dropped; the deterministic message is each alert's tooltip); then **Monitoring rules**, one panel per rule: label, its one-line `description`, dimension, period and scope, a status chip (Not started / Monitoring started / N alerts / No changes / Not compared / Check failed), the reason in plain words when not compared or failed, the coverage stated once above the ranking ("84 of 90 days available — 6 days missing. Same for all 10 hubs. … never counted as 0", chips only on hubs that differ), and the current ranking collapsed by default ("Show current ranking (10 hubs)") with compact in-cell bars (`display.barWidths`) beside the exact values and shared ranks for ties. Values are the snapshot `Cell`s through `format.ts` (`CellText`), so missing data is a status chip, never 0 and never a bar. States: loading skeleton, load error with Retry, check failure, no rules configured. Responsive: two status columns on phones, stacked change rows, no sideways scroll at 390 px. No model request.

## 10. Reliability and configuration

| Concern | Mechanism (all values in `config.py` / `.env`) |
|---|---|
| Agent-loop steps | `UsageLimits.request_limit=10`: committed model responses, including repairs. SDK retries and fallback attempts are not counted ([review §9.1](architecture-review.md)) |
| Tool executions | `tool_calls_limit=24` (successful calls); tool retry budget 1 |
| Output repair | `retries={'output': 1}` |
| Deadline | `run(timeout=90)` → `RunTimedOut` with completed messages → `partial` |
| Model retries | Provider SDK only: `ModelSettings.max_retries=2`, explicit for every provider |
| Data retries | `sources/http.py` only: ≤2 retries on timeout, 429 and 5xx, honouring `Retry-After` (seconds or HTTP-date; a wait longer than `SOURCE_MAX_RETRY_WAIT_S`=5 s is not retried), else backoff 0.5 s, 1 s; within `ctx.remaining_time()` passed as `Deadline` (no attempt or wait past it: `SOURCE_DEADLINE`); 10 s timeout. Clients never retry themselves (one retry layer, verified by exact attempt counters) |
| Result size | `MAX_MATRIX_HUBS` (default 50) and `MAX_METRIC_COLUMNS` (default 8) per result, never derived from the seed hub count; a larger request is rejected with a `ModelRetry` correction |
| Weather periods | `MAX_WEATHER_YEARS` (default 30) per period; `MAX_GROUP_MONTHS` (default 60) for `group_by=month`; both rejected with a `ModelRetry` correction |
| Concurrency | `asyncio.Semaphore(5)` around each outbound source attempt, released during retry waits (Pydantic AI has no per-run tool concurrency cap) |
| Telemetry and cost | [M5] `record_source_telemetry()` collects per-request attempts, retry reasons, durations, outcomes and client-reported cache hits/misses/expired/stale; `usage.py` estimates USD cost from `config.MODEL_PRICES` (kept equal to the genai-prices data Pydantic AI uses, by test). [M5b] Wired: one telemetry scope per tool call (stored in the tool event), token usage per model request (hook) and for the run (`usage_view`, every outcome); see §5.5 |
| Fallback model | None: one model per run, no routing and no fallback (D66, D71). The trace hook still records `fallback` events if a fallback is ever configured |
| Reasoning | Gemini thinking settings in config (`google_thinking_config` or the provider-agnostic `Thinking` capability). Exact supported values are verified in M0 (D22) |
| Secrets | `.env` (gitignored); `.env.example` committed; keys never logged or traced |
| Deployment (Render Blueprint `render.yaml`; deployed at https://weather-risk-analyst-hr6l.onrender.com, access token required) | One container (`Dockerfile`): FastAPI serves the built frontend from `STATIC_DIR` at `/` with SPA fallback (`app/web.py`, outside the OpenAPI schema), SQLite at `DB_PATH` on a persistent volume, single instance. `RequestGuard`: bodies over `MAX_REQUEST_BYTES` → 413; optional `ACCESS_TOKEN` gate (HTTP Basic/Bearer, off by default; `/api/health` open); [D72] `REQUIRE_ACCESS_TOKEN=true` without a token → 503 on every route except health (fail closed); state-changing requests marked cross-site by the browser (`Sec-Fetch-Site`, else `Origin` vs `Host`) → 403 and form content types → 415 (always on); `API_DOCS=false` in the container. All unset in development. See [deploy.md](deploy.md) |
| Reproducibility | `TODAY_OVERRIDE` for evaluations and tests; pinned dependency versions |

## 11. Testing (summary)

| Layer | Scope | Tooling |
|---|---|---|
| Unit | Engine (golden values from `research/data-feasibility/results`), ranks and ties, filters, grouping and descriptive stats, D10 statuses, period resolution, request keys, view slicing, CSV = display | pytest, fixed clock, recorded fixtures |
| Integration | Source clients (httpx `MockTransport` + recorded JSON, including the onboarding fixtures); store (cascade, isolation, reuse); agent ↔ tools via `FunctionModel` scripts (parallel, dependent, invalid arguments → retry, timeout → partial, view change with no tool call); API with `TestClient` + OpenAPI snapshot | `models.ALLOW_MODEL_REQUESTS=False`; live checks only with `-m live` |
| AI evaluation | M0 minimal live compatibility check (Gemini: tool calling, structured output) and the final product evaluation (live tools, persistence, API) | `python -m app.cli compat-check` · `python -m app.cli run-evals` |
| End-to-end | A small, focused browser suite over the acceptance journeys (D28): `frontend/e2e/j1…j16-*.spec.ts` (J1–J8 product journeys, J7b/J7c hubs, J9 voice, J10 alerts, J11–J16 mobile layout, auto-scroll, trace wording, composer, live progress, sidebar) | Playwright (`@playwright/test`, exact pin) on the installed Google Chrome, scripted-model mode (deterministic) + a short live run before delivery |

**Scripted-model mode (M6):** `MODEL_ID=function:scripted` runs the real agent, tools, store and API with a deterministic keyword script (`app/scripted.py`, pure; adapted to a `FunctionModel` in `agent.py`) instead of Gemini. It calls the real tools, so every number still comes from the engine; its narrative contains no numbers. Test triggers: `[scripted-fail]` (provider failure before any tool → `failed`) and `[scripted-partial]` (failure after the first tool → `partial`). Frontend unit tests run with `npm test` (Node's built-in test runner with type stripping; no dependency).

**Browser E2E (M8):** `npm run e2e` (headless) or `npm run e2e:headed` from `frontend/`. `playwright.config.ts` starts two servers and stops them afterwards:
- the deterministic backend `backend/tests/e2e_server.py` on port 8040 (`E2E_BACKEND_PORT`): the real FastAPI app with the scripted model, a fresh temporary SQLite database per run, `TODAY_OVERRIDE=2026-12-02` and an httpx `MockTransport` that replays the recorded fixtures (FEMA incl. Shelby County, Open-Meteo Geocoding, Census, ERA5 archive). Archive days without a recording (e.g. Denver 2021–2023, a newly added hub) get the synthetic test series; specs assert only recorded values. No request leaves the machine and no API key is used;
- Vite on port 5210 (`E2E_WEB_PORT`) with `API_PROXY_TARGET` pointing `/api` at that backend (the default dev proxy stays `127.0.0.1:8000`).

It uses the installed Chrome (`channel: 'chrome'`, no browser download), one worker (the journeys share one database; J7 archives the hub it adds), user-visible role and text selectors (shared steps in `e2e/support.ts`), and asserts against both the rendered UI and the `RunView` the page received (tool calls, statuses). J5 (M8c) reopens the last conversation in a fresh tab, continues it with a presentation change that re-uses its evidence (no tool call), renames it, checks a new analysis is isolated, resumes it from the navigation column and deletes it; "Compare that with Chicago" needs a real model and is left to the live evaluation. The suite is not part of `scripts/check.py` by default (it needs Chrome and takes about a minute).

The cases and journeys are in [implementation-plan.md](implementation-plan.md) §5–§6.

## 12. Alerts (bonus A1, D70)

The brief's bonus "a scheduled or webhook-triggered alert when a hub's risk score changes", built without an
LLM and without a merged score (D8). Approved as option A1 in D70 (bonus assessment, 2026-12-02).

**Rules** (`backend/alerts.json`, path `ALERTS_FILE`; loaded and validated against the Metric Registry at
startup, so an unknown metric or a duplicate id stops the app): `id`, `label`, ONE `metric` (`MetricRequest`:
the building-loss index, or one weather metric over a rolling period such as `last_n_days` n=90), optional
`hub_ids` (default: every active hub), `order`, and `conditions` ⊆ {value, rank, status, revision}. The
committed rules: the building-loss index over all active hubs (Physical Asset Risk) and freezing days over the
last 90 days (Disruption Exposure); two rules, never combined.

**Check** (`alerts.AlertChecker.check`, no LLM, $0 model cost): for each rule, the rule's hubs (archived or
unknown listed hubs are not in the set) → `loading.resolve_weather_periods` + `loading.load_source_data` (the
same loader, source clients, cache and hub registry as the agent's tools) → `engine.build_ranking` →
`engine.apply_source_failures` → one `AlertHubState` per hub (the engine's `Cell`, its displayed text, rank,
`ranked_of`, D34 comparability, effective period). Then, inside one store transaction, the comparison with the
rule's last good snapshot:

| Situation | Outcome |
|---|---|
| No snapshot yet, or the rule's metric / hub list / order changed (new fingerprint) | **Baseline**: snapshot stored, no alert |
| Displayed value changed (`presentation.display_text`, the shared formatter's rule) | `value` alert; float noise below the display precision never alerts |
| Rank among the rule's hubs changed (engine competition rank, ties share a rank) | `rank` alert |
| A hub joined or left the set (added, restored, archived) | `joined` / `left` (reported with the rank condition, since they shift ranks) |
| [D78, D82] A rank moved while the hub's own value and status did not | `alerts.rank_attribution` names only the hubs that actually moved it. With competition ranks, rank = 1 + the hubs strictly above, so a move is exactly: hubs that joined and now rank above it (each pushes it down one place), hubs that left and ranked above it (each lifts it one place), and hubs in both snapshots that crossed it (`hubs_crossed`: moved above it, or are no longer above it; a tie counts as not above). Only causes in the direction of the move are named; a hub added or removed below it, or level with it, never explains the move. `rank_cause` is `hub_set` (only joined/left hubs: a network change, with `hubs_joined`/`hubs_left`), `other_hubs` (only crossing hubs) or `mixed` (both). Derived after detection, so which alerts are raised is unchanged; events stored before D82 may list every joined or left hub of their check, and the Alerts view verifies them before naming any |
| Status changed (e.g. value → insufficient data) | `status` alert; the new state keeps `value = null` and the status word (D10: never 0) |
| Hub revision changed (rename D37, relocation, restore D44) | `revision` alert |
| Weather: the hub's observed days or ranking eligibility changed, or another hub's eligibility moved its rank | `coverage` (D34): reported as a change in data coverage, never as a value or rank (risk) change |
| Any source request for the rule's hubs failed | **Incomplete**: nothing compared, no alert, the last good snapshot and its time are kept; the reason names the source and hubs |
| The rule cannot be evaluated (e.g. a period beyond `MAX_WEATHER_YEARS`) | **Error** status with the reason; snapshot kept |

A partial source failure makes the whole rule incomplete (comparing a partial set would shift ranks). Each
alert has a deterministic ASCII message built from the displayed values ("Detroit, MI: rank #8 of 8 -> #7 of
7.").

**Triggers:** `POST /api/alerts/check` (in-app "Check now", or an inbound webhook from any external scheduler
or CI) and `python -m app.cli check-alerts [--json]` (Windows Task Scheduler / cron; exit code 1 when a rule
was incomplete or failed). **Concurrency:** single-flight per process (a check requested while one runs joins it
and receives the same result); across processes the comparison runs inside the write transaction (`BEGIN
IMMEDIATE`), so a CLI run and a server check never store the same alert twice. **Delivery:** `GET /api/alerts`
and the Alerts view (§9.6), which therefore states "Manual checks" (D78). **Not built** (plan A2/A3): an in-process timer, an outbound webhook, rules created
in chat, LLM-written alert text.

**Access and scheduling in the deployment.** The webhook sits behind the same `RequestGuard` as every other route
except `/api/health` (`app/web.py`): with `ACCESS_TOKEN` set it needs `Authorization: Bearer <token>` or HTTP Basic
with the token as the password (any user name); without it the response is 401. A token-less deployment with
`REQUIRE_ACCESS_TOKEN=true` answers 503. Scripts send no `Origin`/`Sec-Fetch-Site` header, so the D72 cross-site
check does not affect them; a form content type would get 415. **No automatic schedule is active**: the app has
no timer and `render.yaml` defines no cron job, so checks run only when someone presses Check now, calls the
webhook or runs the CLI. An external scheduler (cron, Windows Task Scheduler, a CI job) can call either.

**Store** (§6): fixed statement counts: a good check = 6 statements in one transaction (read state, read
snapshots, upsert state, delete the rule's snapshots, batched insert of snapshots, batched insert of events); a
failed check = 1; listing = 3 (events: one statement that always includes the whole latest check). Alert tables are independent of conversations (deleting one leaves them).

**Demo recipe** (scripted mode is enough; no API key):
1. Start the backend and the frontend, open **Alerts** and press **Check now**: "Monitoring started"; both rules show "Monitoring started".
2. Open **Hubs** and archive Minneapolis (building-loss index #7 of 8).
3. Back in **Alerts**, press **Check now**: "N changes in the last check". Detroit, MI is a network change
   ("Rank moved from 8th to 7th because Minneapolis, MN was removed. Its value did not change.") and
   Minneapolis, MN "Removed from monitoring"; the current ranking lists 7 hubs.
4. Restore Minneapolis in **Hubs** and check again: Minneapolis "Added to monitoring", Detroit back from 7th to
   8th (network change), and the restored revision is the new baseline for that hub. Relocating a hub to another
   county changes its own value: a risk change with the previous and new value (J10a). The same flow runs from a terminal with
   `python -m app.cli check-alerts`. E2E: `frontend/e2e/j10-alerts.spec.ts`.

## 13. Data sources and risk methodology

### 13.1 Data sources

| Source | Client | What is used | Version, licence, freshness |
|---|---|---|---|
| **FEMA National Risk Index, Counties** (ArcGIS FeatureServer, one consolidated `STCOFIPS IN (…)` query) | `sources/fema.py` | Per hazard: `ALRB` (expected annual building loss rate), `EALB` (expected annual building loss, USD), `EXPB` (building exposure, USD), `AFREQ` (annualized frequency); `BUILDVALUE`, `NRI_VER`. The per-hazard `_EALR` rating text is read **only** to determine the D10 data status (Not Applicable, Insufficient Data, No Expected Annual Losses); it is never shown, ranked or compared | v1.20, December 2025 (`FEMA_EXPECTED_VERSION`); release-based long-term estimates, never a statistic for a particular year; FEMA citation statement shown in the UI and CSV |
| **Open-Meteo Historical Weather API** (`archive-api.open-meteo.com`, `models=era5`, the hub's timezone) | `sources/openmeteo.py` | 7 daily variables per request (snowfall, minimum and maximum temperature, precipitation, rain, maximum wind and gusts); the metrics use snowfall, minimum temperature, precipitation and gusts | ERA5 reanalysis (Copernicus) from 1940-01-01; about 5 days behind; CC BY 4.0; free tier non-commercial (D12) |
| **Open-Meteo Geocoding** (US places only, D77) and **US Census Geocoder** (addresses, county FIPS) | `sources/geocoding.py` | Hub onboarding only: candidates, county FIPS, state, region; timezone from GeoNames | Not cached; attribution shown in the Hubs view |

All outbound HTTP goes through `sources/http.py` (10 s timeout, ≤ 2 retries, run deadline, 5 concurrent requests, in-flight de-duplication, source cache; §7, §10).

### 13.2 Two dimensions, never merged (D8)

1. **Physical Asset Risk: the building-loss index.** For a hub's county, the expected annual building loss per **$1M of building value** for each of the 10 selected hazards (FEMA `ALRB` × 1,000,000, D79; the same number as the earlier "% of building value per year" × 10,000). The index is the **sum over the 10 hazards** (or over one category: Winter = Winter Weather + Cold Wave + Ice Storm; Flood = Inland + Coastal Flooding; Hurricane; Severe Storm = Tornado + Hail + Strong Wind; Heat = Heat Wave; D5), computed by `metrics.aggregate_building_loss_rate`. Each ranking shows the **dominant hazard and its share**, because inland flooding is the largest part of most hubs' index (D4). Expected losses add, so the sum is meaningful; overlapping losses between hazards cannot be ruled out and are disclosed (`POTENTIAL_HAZARD_OVERLAP`).
   - It is size-normalised (per $1M), so a small and a large county compare fairly. Absolute USD (`building_expected_annual_loss`, `building_exposure`) is available but only shows scale (`COUNTY_DOLLAR_SCALE`).
   - It is **not** the company's own loss, a shutdown probability or a delay estimate (`BUILDING_INDEX_NOT_DISRUPTION`).
2. **Disruption Exposure: how often disruptive weather occurs.** Per metric, never combined:
   - FEMA `hazard_frequency` per hazard, in that hazard's own unit and record period (e.g. Winter Weather days/yr over 2005–2024, Tornado events/yr over 1986–2023). **Frequencies are never summed across hazards**: a category request is rejected with a correction (§5.2).
   - ERA5 history for any period from 1940: snow days (snowfall > 0, D6), % of days with snowfall, total snowfall, freezing days (Tmin < 0 °C), total precipitation, maximum gust. Each is computed over the days that have data, with `coverage` = days with data / days in the period.

The two dimensions can disagree (Minneapolis has the most winter event-days but a low winter building-loss index). The agent is instructed to cross-check the other dimension and say so (D69 I4), and charts never put two units or dimensions on one axis (§5.5).

### 13.3 Missing data (D10, D33, D34)

| Case | Treatment |
|---|---|
| FEMA "Not Applicable" (hazard does not occur there) | 0 **inside an aggregate only**, and flagged (`NOT_APPLICABLE_COUNTED_AS_ZERO`); shown as "Not applicable" per hazard, never as 0 |
| FEMA "Insufficient Data" | Never 0. The per-hazard cell keeps its status, and an aggregate that includes it has no value (`INCOMPLETE_DATA`) |
| FEMA "No Expected Annual Losses" | A real 0 (status `zero`) |
| ERA5 nulls (publication delay, gaps) | Lower `coverage`; never 0. A period ending within the delay is clipped to yesterday and disclosed (`PERIOD_CLIPPED`) |
| Unequal or partial coverage | Counts and totals rank only hubs with equal observed days; `snowfall_percentage` needs ≥ 95 % coverage, or identical observed days for every compared hub (D34, D43, D61). Other hubs are excluded with their values and a reason, never extrapolated |
| A source fails for some hubs | Those cells are `unavailable` with the source error; the rest of the answer stands (§5.6) |

Ties get equal ranks (competition ranking 1, 2, 2, 4); the display order is stable by value, then hub id.

### 13.4 Excluded on purpose

FEMA `_ALR_NPCTL` (a blend of building, population and agriculture percentiles), the `_RISKS`/`_RISKR` composite risk score and rating, the `_EALR` rating as a comparison measure, and the composite `ALR_VALB` are not used to compare hubs (research findings §6). No composite "weather risk score" is computed.

## 14. Design decisions (summary)

The full record, with rationale and status, is [decisions.md](decisions.md) (D1–D80, A1–A8) and [product-decisions.md](product-decisions.md) (P1–P9). The decisions that shape the system most:

| Area | Decision | IDs |
|---|---|---|
| Data | FEMA NRI v1.20 and Open-Meteo ERA5 as the two sources; county-level hubs; ALRB as the asset-risk metric; 10 hazards in 5 categories; explicit ERA5 model and timezone | D1–D6, D11 |
| Methodology | Two dimensions never merged; frequencies never summed; missing-data statuses preserved; comparability before ranking; descriptive trends only | D8, D10, D34, D43, D61, P4 |
| Agent | One agent with five general tools over a Metric Registry; no question-specific routing; Pydantic AI; controlled limits (10 requests, 24 tool calls, 90 s, one output repair); no fallback model | D15, D16, A1, D21, D66, D71 |
| Numbers | Numbers come only from the engine; `AgentAnswer` references evidence by ID; output validator for numbers, ranks, arithmetic and wording; normalisation to the displayed precision | D19, D20, D36, D73, D79 |
| Results | One strongly typed `Matrix` for every result kind; evidence stored immutably and reused within a conversation | D24, D27, D57 |
| Model | Gemini through Pydantic AI; default `gemini-3.6-flash`, LOW thinking; Anthropic only for evaluation runs | D22, D62–D67, D71 |
| Storage | SQLite (stdlib), versioned migrations, no ORM; evidence and trace in one table | C2, D18 |
| Hubs | Hub management through the UI; deterministic resolver; revisions; archive and restore; US-only search | D26, D37, D44, D56, D73, D77 |
| Presentation | Display precision rules; plain labels; loss in $ per $1M; CSV = display; no risk colour ramp | D38, D49, D52, D79 |
| Bonuses | Voice (browser dictation, never auto-send) and deterministic alerts; live progress instead of token streaming | D70, D74 U21, D78, D80 |
| Deployment | One container on Render with a persistent disk, single instance; access token, fail-closed, CSRF and CSV-injection hardening | D72 |
| Process | Progress by verified milestones, no time estimates; evaluation rules aligned to approved decisions without changing prompts or goldens | D23, D63, D64, D68 |

## 15. Assumptions, limitations and trade-offs

### 15.1 Assumptions

- **A hub is represented by its county** for FEMA data (FIPS from the Census Geocoder) and by its coordinates for ERA5 weather. The eight seed hubs were verified in Phase 1 (St. Louis is St. Louis City, FIPS 29510, D11).
- **"Last year"** is the last complete calendar year relative to the clock (2025 on 2026-12-02); "the last N years" means N complete calendar years (D31). `TODAY_OVERRIDE` fixes the clock for tests and evaluations.
- **A snow day** is a day with modelled snowfall > 0 (D6); **a freezing day** has a modelled minimum below 0 °C.
- **Building damage stands in for long-term physical risk** to a facility; the company's own losses, stock and operations are unknown to the system.

### 15.2 Limitations

- **County-level, release-based hazard data.** FEMA values describe the county, not the site, and are long-term estimates from one release (v1.20), never statistics for a given year.
- **Modelled weather.** ERA5 is reanalysis at a grid cell, not a station: Denver 2025 has 34 modelled snow days against 26 at a NOAA station (D13). The last ~5 days are not yet published.
- **Overlap in the index.** Storm surge and hurricane rain may feed more than one hazard model, so the sum can overlap; inland flooding dominates most hubs, and the dominant share is always shown.
- **No forecasts, probabilities or money.** The product analyses history and long-term risk. It refuses shutdown probabilities, delay estimates, costs, budgets and returns; recommendations name hubs for a resilience assessment, the drivers, general considerations and the facility data still needed (P5).
- **Descriptive trends only.** Period statistics are first, last, change, minimum and maximum; there is no regression or significance test.
- **LLM judgement varies.** The engine guarantees the numbers, but the metric chosen, the completeness and the wording can differ between runs and models (see [submission/evaluation-summary.md](submission/evaluation-summary.md) §4.2, e.g. E02).
- **Non-numeric claims are instructed, not verified.** D36 checks numbers, ranks and arithmetic; causal statements are constrained by instructions (D76: drivers only from evidence), not parsed.
- **Single user, single instance.** One SQLite file; one shared access token instead of per-user accounts; no per-client rate limit. Alerts are checked on demand (no internal schedule) and delivered in the app only.
- **Data terms.** The Open-Meteo free tier is for non-commercial use; production use would need a commercial plan.

### 15.3 Trade-offs

| Choice | Benefit | Cost |
|---|---|---|
| The LLM never produces numbers; components reference evidence | Every figure is traceable and testable; no numeric hallucination in tables or charts | More structure (`Matrix`, evidence index, validator); a repair round-trip when prose numbers are wrong |
| Two separate dimensions instead of one score | Honest about different quantities, units and periods | The user gets two answers to "which hub is riskiest", and the agent must explain the difference |
| Five general tools instead of question-specific workflows | Handles new questions, follow-ups and combinations | Behaviour depends more on the model's planning (E02, E09) |
| Deterministic scorer, no LLM judge | Reproducible, cheap, strict | Wording rules can be brittle (E04 rank wording, E07 money rule after D79) |
| Synchronous answers with live progress, no token streaming | Nothing unvalidated is shown (D70) | The user waits for the whole answer (median about 10 s with the default model) |
| SQLite, one process | Zero operations, transactional, inspectable; fits a single-analyst tool | One instance only; not a multi-user service |
| A cheaper, faster default model (`gemini-3.6-flash` LOW) | Median about 10–12 s, about $0.012–0.02 per question | Occasional metric-choice gaps that a larger model or higher thinking level might avoid |
| One shared access token on the deployment | Simple, no account system | No per-user identity or quotas |
