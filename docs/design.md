# Design: AI Weather Risk Analyst

The short design document for the assignment: system architecture, repository structure and data storage, plus the risk methodology and its limits. The complete design is [architecture.md](architecture.md). Decisions are cited as D#/P# ([decisions.md](decisions.md), [product-decisions.md](product-decisions.md)).

**Live demo:** https://weather-risk-analyst-hr6l.onrender.com (access token required; it is provided separately). **Run locally:** [README](../README.md#run-locally).

## 1. Core principle: numbers come only from the engine

An analyst asks questions in a chat workspace. An LLM agent chooses which general-purpose tools to call. Deterministic Python code fetches public data, computes every number and stores each result as immutable **evidence** (`E1`, `E2`, …). The LLM decides *what to investigate and how to present it*, never *what the numbers are* (D20, D36):
- tools return typed `Matrix` results computed by `engine.py`;
- the agent's final output, `AgentAnswer` (a JSON schema enforced by Pydantic AI), refers to tables, charts and cards **by evidence ID and view options only**;
- an output validator (`grounding.py`) checks every number, rank and arithmetic claim in the prose against the cited evidence, along with evidence IDs, component types and wording. A failure gets one corrective repair; if that fails too, the user gets a degraded answer built from evidence only. Accepted numbers are normalised to the precision the UI shows (D79).

## 2. Risk methodology: two dimensions, never merged (D8)

| Dimension | Data | KPI |
|---|---|---|
| **Physical Asset Risk**: where long-term weather damage to buildings is highest | FEMA National Risk Index v1.20 (December 2025), per county | **Building-loss index**: expected annual building loss in **USD per $1M of building value** (FEMA ALRB × 1,000,000, D79), summed over 10 hazards in 5 categories (winter, flood, hurricane, severe storm, heat). Every ranking shows the dominant hazard and its share |
| **Disruption Exposure**: how often disruptive weather occurs | FEMA hazard frequencies (one hazard at a time, never summed); Open-Meteo ERA5 daily history since 1940 | Snow days, % of days with snowfall, total snowfall, freezing days, precipitation, maximum gust, each with coverage |

- The index is size-normalised, so counties of different size compare fairly. It is **not** the company's loss, a probability or a delay estimate.
- **Missing data keeps its status (D10).** FEMA "Not Applicable" counts as 0 only inside an aggregate and stays flagged. "Insufficient Data" and ERA5 nulls are never 0; nulls lower the coverage.
- **Comparability before ranking (D34, D61).** Hubs whose coverage would make a ranking misleading are excluded with their values and a reason.
- **Ties** share a rank (1, 2, 2, 4).

Details and the excluded FEMA fields: [architecture.md](architecture.md) §13.

## 3. Components and how they talk

```text
Browser (React 19, TypeScript, Vite, Tailwind, Recharts)
   │  JSON over /api (types generated from the OpenAPI schema); polls /progress while a question runs
   ▼
FastAPI (main.py, web.py: access token, request guard, static frontend)
   ├─► agent.py ── Pydantic AI: 5 tools, instructions, output validator, trace hooks ──► Gemini (one model, no fallback)
   │      │ tools
   │      ▼
   │   engine.py (pure: select, filter, compute, group, rank) ◄── metrics.py (Metric Registry), hubs.py (Hub Registry)
   │      ▲
   ├─► alerts.py (rules, compare snapshots; no LLM) ──► loading.py ──┘
   ├─► presentation.py: evidence → resolved tables, charts, cards, CSV, sources, limitations, degraded answers
   ▼
sources/ (the only outbound HTTP: FEMA NRI, Open-Meteo archive + geocoding, Census; retries, cache, de-dup)
store.py: SQLite (conversations, runs, trace + evidence, source cache, hubs, alerts)
```

- **Tools** (D16): `get_hubs`, `get_metrics`, `rank_hubs`, `compare_hubs`, `analyze_hub`. They are general-purpose: there are no question-specific workflows. Each tool:
  1. validates its arguments against the registries (errors go back to the model as corrections);
  2. resolves periods with an injectable clock;
  3. builds or reuses a `Matrix`;
  4. stores it and returns a compact copy.
- **Boundaries** (tested in `test_architecture.py`): only `agent.py` imports Pydantic AI; only `app/sources/` makes HTTP calls; the engine has no LLM, HTTP or storage; alerts never import the agent.
- **Model:** Gemini through Pydantic AI. The default is `google:gemini-3.6-flash` with LOW thinking (D71); Anthropic models are for evaluation only (D67). `MODEL_ID=function:scripted` is a deterministic stand-in that calls the same tools (no-key demos, E2E).

## 4. Request lifecycle

1. The UI posts the question to `POST /api/conversations/{id}/messages`.
2. The API stores a `running` run and loads the history (latest 20 runs) plus an **evidence index** of the conversation's earlier results.
3. The agent runs within 10 model requests, 24 tool calls and 90 s. It may call tools in parallel and chain steps (rank the top three, then compare their snowfall by year).
4. Each tool call goes validate → engine → sources (cached) → evidence row. Hooks record every model request, tool call, retry, repair and error as a trace event. The UI polls `GET …/progress` and shows these steps in words, with no model text or values (D74 U21).
5. The `AgentAnswer` passes the validator. `presentation.py` resolves each component from stored evidence and returns a `RunView` (answer, components, sources, limitations, trace, usage).

**Failures degrade.**
- A source failure marks only the affected cells `unavailable`.
- A deadline, limit or provider error returns `partial` (with the evidence gathered) or `failed` (with a readable reason and Retry).
- A server restart marks interrupted runs `failed` (D72).

**Alerts (bonus).** Each rule in `backend/alerts.json` watches one metric over the active hubs. A check recomputes the rule with the same loader and engine (no LLM) and compares it with the last good snapshot. Value, rank, status and revision changes become alerts; coverage changes are data, not risk; a failed source never alerts. A check is triggered by **Check now** in the UI, the webhook `POST /api/alerts/check` (behind the access token) or `python -m app.cli check-alerts`. **No schedule is active** in the deployment: an external scheduler must call the webhook or the CLI. See the [README](../README.md#alerts).

## 5. Data storage: SQLite

One file (`backend/data/app.db` locally, `/data/app.db` on the Render disk). It uses the standard-library `sqlite3` with WAL mode, foreign keys, a versioned migration list (`PRAGMA user_version`) and no ORM.

| Table | Holds |
|---|---|
| `conversations`, `runs` | Conversations; each question with its status, validated answer, model messages (for follow-ups), usage and error |
| `run_events` | The Analysis Trace **and** the evidence: successful tool calls carry `evidence_id`, `request_key` and the full `Matrix` JSON |
| `source_cache` | FEMA records per county × NRI version; ERA5 data in calendar-year chunks (permanent only when complete) |
| `hubs`, `hub_revisions` | The hub registry (8 verified seed hubs), every revision, archive status |
| `alert_rule_state`, `alert_snapshots`, `alert_events` | The last check and last good snapshot per rule; the append-only alert history |

**Why SQLite.**
- This is a single-process, local-first tool for one analyst. Conversations, evidence, trace, cache, hubs and alerts live in one transactional file, so a run's status, its evidence and its trace always agree, and deletes cascade.
- The file can be inspected with any SQLite tool, and there is nothing to operate.
- On Render the file sits on a 1 GB persistent disk. A service with a disk runs as a single instance, which is exactly what SQLite needs: never scale it out.
- A database server would add setup and operations with no benefit at this scale. A multi-user service would need Postgres and per-user accounts (out of scope).
- Keeping evidence and trace in one table means every number on screen traces back to the tool call that produced it.

**Evidence reuse (D27).** A call whose `request_key` (tool, arguments, hub revisions, dataset versions, units version) matches earlier evidence in the conversation returns that evidence, shown as `reused` in the trace. "Show only the top three as a bar chart" makes no tool or source call. A hub edit creates a new revision, so old answers keep their snapshot. Every lookup is scoped to its conversation.

## 6. Reliability and security

- **Sources:** 10 s timeout, ≤ 2 retries on timeout/429/5xx within the run deadline, 5 concurrent requests, in-flight de-duplication, stale cache served and flagged during outages.
- **Model:** explicit SDK retries, no routing or fallback.
- **Reproducibility:** `TODAY_OVERRIDE` fixes the clock for reproducible periods.
- **Trace:** shows tool arguments, cache hits, reuse, retries, timings, tokens and estimated cost.
- **Deployment (D72):** one shared access token (Bearer or HTTP Basic) on every route except `/api/health`, fail-closed when the token is missing, cross-site write requests refused, CSV formula injection escaped, hub names treated as untrusted data in the model instructions. Details: [deploy.md](deploy.md).

## 7. Testing and evaluation

- **Offline checks** (`python scripts/check.py`): secrets scan, ruff, pytest (1,044 passed on the final commit `87b9042`, 3 live checks deselected), frontend typecheck, build, lint and unit tests. The tests cover engine golden values from the Phase 1 research, missing-data statuses, periods, filters, comparability, the grounding validator, store isolation, retries, scripted agent runs, CSV = display and the architecture boundaries.
- **Browser E2E:** journeys J1–J16 on the real UI and API with the scripted model and recorded fixtures (`npm run e2e`; J1–J17, 43/43 on the final commit).
- **Product evaluation:** 16 cases (the brief's four questions, follow-ups, a view change with zero tool calls, a threshold filter and refusals), scored deterministically against golden values, with no LLM judge (`python -m app.cli run-evals`). Results: [submission/evaluation-summary.md](submission/evaluation-summary.md).

## 8. Repository structure

```text
backend/
  app/              FastAPI application
    main.py         API routes, lifespan, error mapping
    web.py          access token gate, request guard, static frontend with SPA fallback
    agent.py        Pydantic AI agent: 5 tools, instructions, output validator, trace hooks (only Pydantic AI import)
    engine.py       pure Matrix engine: filter, compute, group, rank, analyze
    metrics.py      Metric Registry: definitions, units, display rules, limitations, calculations
    hubs.py         Hub Registry, onboarding resolver, revisions, archive and restore
    periods.py      period resolution against the clock; grouping buckets
    weather.py      weather orchestration (hubs + periods → cached fetch → engine)
    loading.py      source loading shared by the tools and the alert check
    alerts.py       alert rules, check, snapshot comparison (no LLM)
    grounding.py    numeric and wording checks of the final answer (D36)
    presentation.py evidence → resolved components, CSV, sources, limitations, degraded answers
    store.py        SQLite schema, migrations and queries
    contracts.py    every Pydantic schema (tools, Matrix, AgentAnswer, RunView, API)
    sources/        the only outbound HTTP: FEMA, Open-Meteo, geocoding; retries, cache
    cli.py          compat-check, warm-cache, run-evals, check-alerts, export-openapi
    scripted.py     deterministic no-key model
    hubs.json       the 8 verified seed hubs
  alerts.json       the two alert rules
  evals/            16 evaluation cases, golden values, scorer, runner
  reports/          compatibility and evaluation reports (committed evidence)
  tests/            pytest suite, recorded fixtures, deterministic E2E backend
frontend/
  src/              React UI: views (Welcome, Hubs, Alerts), components (chat, tables, charts, trace), shared formatter
  e2e/              Playwright journeys J1–J16
docs/               design, architecture, decisions, plan, deploy, demo script, progress log, audit, submission
research/           Phase 1 data-feasibility evidence and golden values (read-only)
scripts/check.py    the single check runner
Dockerfile, render.yaml   one-container image and the Render Blueprint
```

## 9. Assumptions, limitations and scope

- **County-level, long-term hazard data.** A hub's hazard exposure is its **county's**. FEMA NRI is release-based and never presented as a particular year. Weather is ERA5 reanalysis at the hub's coordinates: modelled, not measured, and about 5 days behind.
- **No money or probabilities.** The building-loss index prioritises hubs for a resilience assessment. It is not a shutdown probability, a delay estimate or a company loss. The agent refuses probabilities, costs, budgets and returns.
- **LLM judgement varies.** The engine guarantees the numbers, but the metric chosen and the completeness can vary (evaluation §4.2).
- **Out of scope by design:** forecasts and real-time weather, a composite score, per-user authentication, PDF reports and commercial use of the Open-Meteo free tier.
- **Bonuses delivered:** voice dictation (Chrome and Edge) and deterministic risk-change alerts (webhook, CLI and in-app; no schedule active). Live progress replaces token streaming, so nothing unvalidated is shown (D70, D74 U21).

The full list: [architecture.md](architecture.md) §15.
