# Design: AI Weather Risk Analyst

A short design document for the assignment. The complete design is [architecture.md](architecture.md); decisions are cited as D#/P# ([decisions.md](decisions.md), [product-decisions.md](product-decisions.md)).

## 1. Core principle: numbers come only from the engine

An analyst asks questions in a chat workspace. An LLM agent chooses which general-purpose tools to call; deterministic Python code fetches public data, computes every number and stores each result as immutable **evidence** (`E1`, `E2`, …). The LLM decides *what to investigate and how to present it*, never *what the numbers are* (D20, D36):
- tools return typed `Matrix` results computed by `engine.py`;
- the agent's final output, `AgentAnswer` (a JSON schema enforced by Pydantic AI), refers to tables, charts and cards **by evidence ID and view options only**;
- an output validator (`grounding.py`) checks every number and rank in the prose against the cited evidence, plus evidence IDs, component types and wording. A failure gets one corrective repair; after that the user gets a degraded answer built from evidence only.

## 2. Two risk dimensions, never merged (D8)

| Dimension | Data | KPI |
|---|---|---|
| **Physical Asset Risk**: where long-term weather damage to buildings is highest | FEMA National Risk Index v1.20 (county) | Building-loss prioritization index: sum of 10 hazards' building loss rates (% of building value per year), shown with the dominant hazard and its share |
| **Disruption Exposure**: how often disruptive weather occurs | FEMA hazard frequencies (never summed across hazards); Open-Meteo ERA5 daily history since 1940 | Snow days, % of days with snowfall, freezing days, precipitation, maximum gust, each with coverage |

Missing data keeps its status (D10): FEMA "Not Applicable" counts as 0 only inside an aggregate and stays flagged; "Insufficient Data" and ERA5 nulls are never 0. Hubs whose coverage would make a ranking misleading are excluded with a reason (D34, D61).

## 3. Components and how they talk

```text
React UI (Vite, TS, Tailwind, Recharts) ── JSON /api, types generated from OpenAPI ──► FastAPI (main.py)
  main.py ──► agent.py (Pydantic AI: 5 tools, instructions, output validator, trace hooks) ──► Gemini
  tools   ──► engine.py (pure: select, filter, compute, group, rank) ◄── metrics.py, hubs.py (registries)
  engine  ──► sources/ (the only HTTP: FEMA NRI, Open-Meteo archive + geocoding, Census; retries, cache)
  presentation.py: evidence → resolved tables/charts/cards, CSV, sources, limitations, degraded answers
  store.py: SQLite
```

- **Tools** (D16): `get_hubs`, `get_metrics`, `rank_hubs`, `compare_hubs`, `analyze_hub`; general-purpose, no question-specific workflows. Each validates its arguments against the registries (errors go back to the model as corrections), resolves periods with an injectable clock, builds or reuses a `Matrix`, stores it and returns a compact copy.
- **Boundaries** (tested): only `agent.py` imports Pydantic AI; only `app/sources/` makes HTTP calls; the engine has no LLM, HTTP or storage.
- **Model:** Gemini via Pydantic AI (default `google:gemini-3.8-flash`, thinking MEDIUM, D66; final choice pending the owner's review). Anthropic models for evaluation only (D67). `MODEL_ID=function:scripted` is a deterministic stand-in that calls the same tools (no-key demos, E2E).

## 4. Request lifecycle

1. The UI posts the question to `POST /api/conversations/{id}/messages`.
2. The API stores a `running` run and loads the history (latest 20 runs) plus an **evidence index** of the conversation's earlier results.
3. The agent runs within 10 model requests, 24 tool calls and 90 s. It may call tools in parallel and chain steps (rank the top three, then compare their snowfall by year).
4. Each tool call: validate → engine → sources (cached) → evidence row. Hooks record every model request, tool call, retry, repair and error as a trace event.
5. The `AgentAnswer` passes the validator; `presentation.py` resolves each component from stored evidence and returns a `RunView` (answer, components, sources, limitations, trace, usage).

Failures degrade: a source failure marks only the affected cells `unavailable`; a deadline, limit or provider error returns `partial` with the evidence gathered, or `failed` with a readable reason and a retry option.

## 5. Data storage: SQLite

One local file (`backend/data/app.db`), standard-library `sqlite3`, a versioned migration list (`PRAGMA user_version`), no ORM.

| Table | Holds |
|---|---|
| `conversations`, `runs` | Conversations; each question with its status, validated answer, model messages (for follow-ups), usage, error |
| `run_events` | The Analysis Trace **and** the evidence: successful tool calls carry `evidence_id`, `request_key` and the full `Matrix` JSON |
| `source_cache` | FEMA records per county × NRI version; ERA5 data in calendar-year chunks (permanent only when complete) |
| `hubs`, `hub_revisions` | Hub registry (8 verified seed hubs), every revision, archive status |

**Why SQLite:** a local, single-analyst product needs zero operations, transactions (evidence, trace and run status stay consistent), cascade deletes and an inspectable file; a database server adds setup with no benefit at this scale. Keeping evidence and trace in one table means every number on screen traces back to the tool call that produced it.

**Evidence reuse (D27):** a call whose `request_key` (tool, arguments, hub revisions, dataset versions) matches earlier evidence in the conversation returns it (`reused` in the trace); "show only the top three as a bar chart" makes no tool or source call. A hub edit creates a new revision, so old answers keep their snapshot. Every lookup is scoped to its conversation.

## 6. Reliability

Sources: 10 s timeout, ≤ 2 retries on timeout/429/5xx within the run deadline, 5 concurrent requests, in-flight de-duplication, stale cache served and flagged during outages. Model: explicit SDK retries, no routing or fallback. `TODAY_OVERRIDE` fixes the clock for reproducible periods. The trace shows tool arguments, cache hits, reuse, retries, timings, tokens and estimated cost.

## 7. Testing and evaluation

- **Offline tests (about 800):** engine golden values from the Phase 1 research, missing-data statuses, periods, filters, comparability, the grounding validator, store isolation, retries, scripted agent runs, CSV = display, architecture boundaries. `python scripts/check.py` also runs ruff, a secrets scan and the frontend typecheck, build, lint and unit tests.
- **Browser E2E:** journeys J1–J8 on the real UI and API with the scripted model and recorded fixtures (`npm run e2e`).
- **Product evaluation:** 16 cases (the brief's four questions, follow-ups, a view change with zero tool calls, a threshold filter, refusals), scored deterministically against golden values; no LLM judge (`python -m app.cli run-evals`). Results: [submission/evaluation-summary.md](submission/evaluation-summary.md).

## 8. Repository structure

```text
backend/app/      FastAPI app: main, agent, engine, metrics, hubs, periods, weather, grounding, presentation,
                  store, sources/, contracts (all schemas), cli, scripted model
backend/evals/    evaluation cases, golden values, scorer, runner     backend/reports/  evaluation reports
backend/tests/    pytest suite, recorded fixtures, deterministic E2E backend
frontend/src/     React UI: views, components, generated API types, shared formatter
frontend/e2e/     Playwright journeys J1–J8
docs/             design, architecture, decisions, roadmap, workflow, progress log, audit, submission
research/         Phase 1 data-feasibility evidence and golden values (read-only)
scripts/check.py  the single check runner
```

## 9. Assumptions and scope

- A hub's hazard exposure is its **county's** (FEMA NRI is county-level, release-based and never presented as a particular year). Weather is ERA5 reanalysis at the hub's coordinates: modelled, not measured, about 5 days behind.
- Out of scope by design: forecasts, probabilities and cost figures, a composite score, authentication, PDF reports. Local execution; deployment is a separate track.
- Bonuses: voice input and risk-change alerts are approved and **in progress** on parallel tracks (placeholder until merged); streaming is deferred (D70).
