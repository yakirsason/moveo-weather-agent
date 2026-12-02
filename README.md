# AI Weather Risk Analyst

A conversational agent that helps logistics analysts decide which US distribution hubs are most exposed to weather and should be prioritised for resilience investment (MOVEO home assignment: "Weather Risk Intelligence Agent").

You ask questions in a chat workspace, for example:
- *Which hubs in the Midwest are most exposed to winter disruption?*
- *Compare Miami and Houston in terms of hurricane and flood exposure.*
- *What percentage of days in Denver last year had snowfall?*
- *Why is the Dallas hub's weather disruption risk high?*

An LLM agent (Google Gemini through Pydantic AI) decides which tools to call. **Deterministic Python code computes every number** from public data: the FEMA National Risk Index and Open-Meteo historical weather (ERA5). Each answer combines the agent's explanation with tables, charts and cards built from stored evidence, plus sources, limitations and an Analysis Trace of every model and tool call. Follow-up questions reuse earlier results ("And 2024?", "Show only the top three as a bar chart").

Risk is reported in **two separate dimensions** that are never merged into one score:
- **Physical Asset Risk:** FEMA building-loss rates, combined into a building-loss prioritization index with its dominant hazard;
- **Disruption Exposure:** how often disruptive weather occurs (FEMA hazard frequencies, ERA5 snow days, freezing days, precipitation, gusts, for any period since 1940).

Design in brief: [docs/design.md](docs/design.md). Submission checklist: [docs/submission/checklist.md](docs/submission/checklist.md).

## Quick start

**Prerequisites:** Python 3.11+ (developed on 3.13), Node.js 22 with npm 10, Git. The E2E suite also needs Google Chrome. Internet access is needed for the public data APIs (no keys needed for them).

### 1. Backend

macOS / Linux (bash):
```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -e "backend[dev]"
cp backend/.env.example backend/.env
```

Windows (PowerShell):
```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -e "backend[dev]"
Copy-Item backend\.env.example backend\.env
```
(Windows Git Bash: `source backend/.venv/Scripts/activate`, then the bash commands.)

Edit `backend/.env` and set `GOOGLE_API_KEY` (a Gemini API key). `ANTHROPIC_API_KEY` is optional and used only for evaluation runs with a Claude model. Never commit `backend/.env` (it is git-ignored). Without a key you can still run the full app with the scripted model (see below).

### 2. Frontend

```bash
cd frontend
npm ci
```

### 3. Run

Two terminals, each with the backend venv activated for the backend:

```bash
# terminal 1 (from backend/)
uvicorn app.main:app --reload          # API on http://127.0.0.1:8000  (health: /api/health)

# terminal 2 (from frontend/)
npm run dev                            # UI on http://localhost:5173  (/api is proxied to port 8000)
```

Open **http://localhost:5173**. The welcome screen lists the 8 hubs and starter questions; no model call is made until you ask something.

### No API key: scripted demo mode

`MODEL_ID=function:scripted` replaces Gemini with a deterministic keyword script that calls the **same real tools**, so every number still comes from the engine and live public data; only the narrative is canned (it contains no numbers). Use it for a no-key demo or if the model provider is unavailable.

```bash
# bash (from backend/)
MODEL_ID=function:scripted uvicorn app.main:app --reload
```
```powershell
# PowerShell (from backend\)
$env:MODEL_ID = "function:scripted"; uvicorn app.main:app --reload
```

Process environment variables override `backend/.env`. `GET /api/health` shows the active `model_id`.

### Warm the source cache (recommended before a demo)

```bash
# from backend/, venv active
python -m app.cli warm-cache                    # FEMA records of all active hubs + the ERA5 years the evaluation cases use
python -m app.cli warm-cache --years 2015-2025  # optionally more years
```

It makes free public API calls only (no model calls) and is idempotent; later questions are answered from the cache. If a year reports `FAILED` (intermittent connection errors to Open-Meteo do happen), run it again: only the missing data is fetched.

## Tests

Run from the repository root (the check script uses `backend/.venv` and `frontend/node_modules` itself):

```bash
python scripts/check.py          # all checks: secrets scan, ruff format + lint, pytest (offline), frontend typecheck, build, lint, unit tests
python scripts/check.py --fast   # secrets scan (staged files) + ruff + pytest; no frontend steps
```

Individually:

```bash
cd backend && pytest -m "not live"   # backend tests (offline: real model requests and non-loopback sockets are blocked)
cd frontend && npm test              # frontend unit tests, incl. the CSV = display parity test
cd frontend && npm run e2e           # browser journeys J1–J8 (needs Google Chrome; about a minute)
```

The E2E suite starts its own deterministic backend (scripted model, temporary database, recorded source fixtures, fixed date 2026-12-02) and a Vite server on ports 8040 and 5210 (override with `E2E_BACKEND_PORT` / `E2E_WEB_PORT`), and stops them afterwards. It makes no network calls and needs no key. `pytest -m live` runs the live source checks (free public APIs; run on request).

## Evaluations

The product evaluation has 16 cases (`backend/evals/product_cases.json`): the four questions of the brief, follow-ups, a presentation change that must make no tool call, a threshold filter, and refusals (shutdown probability, an unregistered hub, an out-of-range year). It drives the real API in-process with the configured model, live sources (warm cache), a fresh database and the fixed date 2026-12-02, and scores each run deterministically against golden values from the Phase 1 research.

```bash
# from backend/, venv active
python -m app.cli run-evals --dry-run                       # free: lists conversations and the estimated number of model calls
python -m app.cli run-evals --repeats 1 --max-cost 1.0      # PAID: all cases, stops before exceeding $1
python -m app.cli run-evals --cases E03,E06 --repeats 1     # PAID: selected cases (follow-ups include their setup turn)
python -m app.cli compat-check                              # PAID (a few calls): model compatibility check
```

Reports are written to `backend/reports/evals-<UTC>-<model>-<thinking>.{json,md}`. Results so far: [docs/submission/evaluation-summary.md](docs/submission/evaluation-summary.md); every report by round: [docs/submission/eval-reports-index.md](docs/submission/eval-reports-index.md).

## Model configuration

| Setting | Default | Where |
|---|---|---|
| `MODEL_ID` | `google:gemini-3.6-flash` (decision D71) | `backend/.env` or the process environment |
| `THINKING_LEVEL` | `LOW` (`MINIMAL`, `LOW`, `MEDIUM`, `HIGH`, or empty for the model default) | same |
| Limits | 10 model requests, 24 tool calls, 90 s per question; 2 SDK retries; no model routing or fallback | same (`.env.example` lists every setting) |

`MODEL_ID=anthropic:<model>` (for example `anthropic:claude-haiku-5-5`) is supported **for evaluation runs only** (D67). `MODEL_ID=function:scripted` is the no-key scripted mode.

### Model selection (placeholder)

> **PLACEHOLDER: to be completed after the running model-comparison evaluation and the owner's review.** Decided (D71, owner, 2026-12-02): the application default is `google:gemini-3.6-flash` with LOW thinking (compat check 4/4; evaluation round 3 32/32; holdout 30/32; live UI check 6/6 complete, median about 13 s). This section will state the chosen model, why, and its evaluation result, linking to [docs/submission/evaluation-summary.md](docs/submission/evaluation-summary.md).

## Architecture at a glance

```text
React UI ──JSON /api──► FastAPI ──► Pydantic AI agent (5 tools, output validator) ──► Gemini
                                        │ tools
                                        ▼
                                    deterministic engine ◄── Metric Registry, Hub Registry
                                        │
                                        ▼
                                    sources/ (FEMA NRI, Open-Meteo, Census; cache, retries) ──► public APIs
                     SQLite: conversations, runs, trace events + evidence, source cache, hubs
```

The agent's final output is a JSON schema (`AgentAnswer`) that references stored evidence by ID; it carries no numbers for tables or charts, and a validator rejects prose numbers that the evidence does not support. Details: [docs/design.md](docs/design.md) (short) and [docs/architecture.md](docs/architecture.md) (complete).

## Data sources and attribution

| Source | Used for | Terms |
|---|---|---|
| FEMA National Risk Index, Counties, version December 2025 (1.20.0), [ArcGIS FeatureServer](https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0) | Building-loss rates, expected annual loss, exposure, hazard frequencies | Public; citation statement below |
| [Open-Meteo](https://open-meteo.com/) Historical Weather API, ERA5 reanalysis (Copernicus Climate Change Service) | Daily snowfall, minimum temperature, precipitation, gusts since 1940 | CC BY 4.0; free tier for non-commercial use (D12) |
| Open-Meteo Geocoding API, with location data based on [GeoNames](https://www.geonames.org/) | Place search when adding a hub | CC BY 4.0 |
| US Census Bureau Geocoder | Address search, county FIPS for new hubs | Public; not endorsed by the Census Bureau |

This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s).

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change Service.

## Assumptions and scope

**In scope:** the four question types of the brief and their follow-ups, over 8 verified hubs (Houston, Miami, St. Louis, Denver, Dallas, Chicago, Minneapolis, Detroit) plus any US hub added in the Hubs view; ranking, comparison, region selection, numeric threshold filters, top-N, hub breakdowns, any ERA5 period from 1940 with yearly or monthly grouping; recommendations for resilience assessments; conversation history (resume, rename, delete); CSV export; the Analysis Trace; a 16-case evaluation set and a browser E2E suite.

**Deliberately out of scope:** forecasts and real-time weather (the product analyses history and long-term risk); shutdown probabilities, delay estimates, costs, budgets or returns (the data can't support them); a single composite risk score (the two dimensions stay separate); facility-level hazard modelling (FEMA data is county-level); authentication, multi-user use and PDF reports; commercial use of the Open-Meteo free tier.

**Bonuses:**

| Bonus | Status |
|---|---|
| Voice input | **Done (M10, D70):** see [Voice input](#voice-input) |
| Alert when a hub's risk score changes (scheduled or webhook) | **Done (M11, D70):** see [Alerts](#alerts) |
| Streaming answers / live progress | Deferred (D70): answers arrive complete, with a progress indicator while the analysis runs |
| Deployment to a URL | **Placeholder:** deployment preparation is a separate track; no deployment without the owner's approval |

**Assumptions and limitations:**

- **County-level hazard data.** FEMA NRI values describe the hub's county, not the facility. They are long-term, release-based estimates (v1.20), never statistics for a particular year.
- **The building-loss index is a prioritization index,** not a shutdown probability, shipment-delay estimate or company loss forecast. It sums 10 selected hazards; overlapping losses between hazards (for example storm surge and hurricane rain) cannot be ruled out, and inland flooding dominates most hubs' index (the dominant hazard and its share are always shown).
- **Hazard frequencies are never summed** across hazards: their units and record periods differ.
- **Weather is modelled, not measured.** ERA5 reanalysis at the hub's coordinates; Denver 2025 has 34 modelled snow days vs 26 at a NOAA station. ERA5 lags about 5 days; recent missing days reduce coverage and are never treated as zero.
- **Missing data is kept visible:** FEMA "Not Applicable" counts as 0 only inside an aggregate and stays flagged; "Insufficient Data" never becomes 0; hubs whose coverage makes a ranking misleading are excluded with a reason.
- **Trends are descriptive** (first, last, change, min, max); no regression or forecast.
- **Recommendations** name hubs for a resilience assessment, their hazard drivers, general mitigation considerations and the facility data still needed. The agent never states costs, budgets, returns or probabilities.
- **LLM behaviour varies between runs and models.** The deterministic checks guarantee the numbers, but the choice of metric, wording and completeness can differ; see the evaluation summary. With the default model, a complex question can take close to a minute and occasionally hits the 90 s deadline (then a partial answer built from the evidence already retrieved is shown).
- **Local and single-user:** no authentication; one SQLite file.
- The Open-Meteo free API is for non-commercial use; production use would need a commercial plan.

## Voice input

In Chrome and Edge a microphone button next to **Ask** dictates the question into the box; review the text, then press Ask (it never sends by itself; Escape stops listening). The browser's speech service (Google in Chrome, Microsoft in Edge) processes the audio; this app never receives or stores audio. The browser asks for microphone permission on first use, and it needs `http://localhost` or HTTPS. Browsers without speech recognition (e.g. Firefox) show no button; typing works everywhere. Design: [architecture.md §9.2](docs/architecture.md) (D70).

## Alerts

Deterministic alerts with no AI model: each rule in `backend/alerts.json` watches one metric over a set of hubs (never a merged score) and reports changes in displayed value, rank, data status or hub revision against the last good snapshot. A failed source never alerts; a weather coverage change is reported as coverage, not risk.
- In the app: **Alerts** view → **Check now** (`POST /api/alerts/check`, which also serves as an inbound webhook; `GET /api/alerts` lists them).
- From a scheduler (Task Scheduler, cron): `python -m app.cli check-alerts` from `backend/` (exit code 1 when a rule could not be compared).
- Demo: Check now (baseline) → archive Minneapolis in **Hubs** → Check now → "Detroit, MI: rank #8 → #7".
- Design: [docs/architecture.md](docs/architecture.md) §12.

## Repository map

```text
backend/
  app/            FastAPI app: main (API), agent (Pydantic AI), engine, metrics, hubs, periods, weather,
                  grounding (numeric validator), presentation, store (SQLite), sources/ (all HTTP),
                  contracts (all schemas), cli, scripted (no-key model), hubs.json (8 seed hubs)
  evals/          product_cases.json (16 cases), goldens.py, scoring.py, runner.py
  tests/          pytest suite, recorded fixtures, e2e_server.py (deterministic E2E backend)
  reports/        compatibility and evaluation reports
  .env.example    configuration template
frontend/
  src/            React UI: views/, components/, api/ (generated OpenAPI types), format.ts, display.ts
  e2e/            Playwright journeys J1–J8
docs/             design.md, architecture.md, decisions.md, product-decisions.md, implementation-plan.md,
                  dev-workflow.md, progress-log.md, audit/, submission/, demo-script.md
research/         Phase 1 data-feasibility study: raw evidence, scripts, golden values (read-only)
scripts/check.py  the single check runner
```

## Documentation

| Topic | Document |
|---|---|
| Short design (components, lifecycle, storage, repository) | [docs/design.md](docs/design.md) |
| Complete design (contracts, schema, rules) | [docs/architecture.md](docs/architecture.md) |
| Decisions | [docs/decisions.md](docs/decisions.md), [docs/product-decisions.md](docs/product-decisions.md) |
| Roadmap, evaluation cases, journeys | [docs/implementation-plan.md](docs/implementation-plan.md) |
| Data-feasibility research and golden values | [research/data-feasibility/findings.md](research/data-feasibility/findings.md) |
| Evaluation results and audit | [docs/submission/evaluation-summary.md](docs/submission/evaluation-summary.md), [docs/audit/eval-audit-2026-12-02.md](docs/audit/eval-audit-2026-12-02.md) |
| Ten-minute demo | [docs/demo-script.md](docs/demo-script.md) |
| Submission checklist, AI-session export | [docs/submission/](docs/submission/) |
| How the project was built with Claude Code | [docs/dev-workflow.md](docs/dev-workflow.md), [docs/progress-log.md](docs/progress-log.md), [CLAUDE.md](CLAUDE.md) |
