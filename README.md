# AI Weather Risk Analyst

A conversational agent that helps logistics analysts decide which US distribution hubs are most exposed to weather and should be prioritised for resilience investment. Built for the MOVEO home assignment "Weather Risk Intelligence Agent".

You ask questions in a chat workspace, for example:
- *Which hubs in the Midwest are most exposed to winter disruption?*
- *Compare Miami and Houston in terms of hurricane and flood exposure.*
- *What percentage of days in Denver last year had snowfall?*
- *Why is the Dallas hub's weather disruption risk high?*

An LLM agent (Google Gemini through Pydantic AI) decides which tools to call. **Deterministic Python code computes every number** from public data: the FEMA National Risk Index and Open-Meteo historical weather (ERA5). Each answer combines a short explanation with tables, charts and cards built from stored evidence, plus sources, limitations and an Analysis Trace of every model and tool call. Follow-up questions reuse earlier results ("And 2024?", "Show only the top three as a bar chart").

## Live demo

**https://weather-risk-analyst-hr6l.onrender.com**

An access token is required: the browser asks for a user name and password. Any user name works, and the password is the token, which is provided separately (it is not in this repository). The deployment runs the default model (`google:gemini-3.6-flash`, LOW thinking) on Render (Frankfurt, one instance with a persistent disk). A typical answer takes about 10–15 s (the median in the evaluations is 9.6–12.4 s). The live service runs the final build: deploy `dep-dc8dm36c6qcc73emb6tg` at commit `87b9042` (2026-12-03); later commits change only documentation.

## Screenshots

Captured from the live deployment on the final build (desktop).

| | |
|---|---|
| ![An answer: direct answer first, then a ranking table with in-cell bars, loss in dollars per $1M of building value and each hub's main driver](docs/screenshots/analyst-ranking.jpg) | ![The Analysis Trace: each model request and tool call with arguments, evidence id, cache use and timing](docs/screenshots/analysis-trace.jpg) |
| **Answer:** direct answer, then the evidence table (bars, dollars per $1M, main driver), CSV export | **Analysis Trace:** model requests and tool calls with arguments, evidence id, cache and timings |
| ![The Alerts view: monitoring status, last check, manual checks, a risk change and a ranking change with its cause](docs/screenshots/alerts.jpg) | ![The Hubs view: location, county and region per hub, with a menu for rename, relocate and archive](docs/screenshots/hubs.jpg) |
| **Alerts:** status, last check, manual checks; a risk change (Memphis relocated) and a ranking change naming its actual cause | **Hubs:** the monitored network; add, rename, relocate or archive a hub (US location search with validation) |

## What it does

- **Answers the brief's four question types and their follow-ups** over 8 verified hubs (Houston, Miami, St. Louis, Denver, Dallas, Chicago, Minneapolis, Detroit) plus any US hub added in the Hubs view. It can rank, compare, select by region, filter by numeric thresholds, take the top N, break down a hub, and use any ERA5 period since 1940, grouped by year or month.
- **Two risk dimensions, never merged into one score:**
  - **Physical Asset Risk:** expected annual building loss **per $1M of building value** (FEMA), per hazard and as a **building-loss index** over 10 hazards, with the dominant hazard.
  - **Disruption Exposure:** how often disruptive weather occurs: FEMA hazard frequencies (one hazard at a time) and ERA5 snow days, freezing days, precipitation and gusts.
- **Explains itself:** a direct answer first, then evidence components, premise checks ("Dallas is 5th of 8, not high"), caveats, sources and limitations, and the Analysis Trace. While a question runs, live progress steps show what the agent is doing.
- **Recommends without inventing figures:** it names hubs for a resilience assessment, their hazard drivers, general considerations and the facility data still needed. It refuses probabilities, costs, budgets and returns.
- **Conversation history:** resume, rename and delete conversations; copy an answer; export any table or chart as CSV (CSV values equal the displayed values).
- **Hub management:** add a hub by US place, address or coordinates. It is validated (county FIPS, FEMA record, weather availability) and available to the agent immediately. Hubs can be renamed, relocated, archived and restored, and old answers keep their snapshot.
- **Bonuses:** voice dictation into the question box, and deterministic alerts when a hub's risk changes (see [Voice input](#voice-input) and [Alerts](#alerts)).
- **Mobile layout:** drawer navigation, a floating composer and right-to-left text support.

## Architecture

```text
React UI ──JSON /api──► FastAPI ──► Pydantic AI agent (5 tools, output validator, trace hooks) ──► Gemini
                           │            │ tools
                           │            ▼
                           │        deterministic engine ◄── Metric Registry, Hub Registry
                           └─► alerts (no LLM) ──┘   │
                                                     ▼
                                     sources/ (FEMA NRI, Open-Meteo, Census; cache, retries) ──► public APIs
        SQLite: conversations, runs, trace events + evidence, source cache, hubs, alert snapshots
```

- The agent's final output is a JSON schema (`AgentAnswer`) that references stored evidence by ID. It carries no numbers for tables or charts.
- A validator rejects prose numbers, ranks or arithmetic that the evidence does not support, and allows one repair.
- Only `agent.py` imports Pydantic AI; only `app/sources/` makes outbound HTTP (both enforced by tests).

Short design: [docs/design.md](docs/design.md). Complete design: [docs/architecture.md](docs/architecture.md).

**Why SQLite:** this is a single-process, local-first tool. Conversations, evidence, the trace, the source cache, hubs and alerts live in one transactional file with no server to run. In the cloud the file sits on Render's persistent disk, and the service runs as a single instance ([design.md §5](docs/design.md#5-data-storage-sqlite)).

## Risk methodology

- **Building-loss index (Physical Asset Risk).** For each hub's county: FEMA NRI v1.20 expected annual building loss rate (ALRB) × 1,000,000, i.e. dollars of expected annual loss per $1M of building value. It is summed over 10 hazards: Winter Weather, Cold Wave, Ice Storm, Inland Flooding, Coastal Flooding, Hurricane, Tornado, Hail, Strong Wind and Heat Wave. Category indexes (Winter, Flood, Hurricane, Severe Storm, Heat) sum their hazards. The dominant hazard and its share are always shown.
- **Disruption Exposure.**
  - FEMA annualized frequency per hazard, in that hazard's own unit and record period. Frequencies are **never summed** across hazards.
  - ERA5 daily history for any period since 1940: snow days (snowfall > 0), % of days with snowfall, total snowfall, freezing days (minimum below 0 °C), precipitation and maximum gust. Each comes with its coverage.
- **Missing data stays visible.**
  - FEMA "Not Applicable" counts as 0 only inside an aggregate and stays flagged.
  - "Insufficient Data" never becomes 0.
  - ERA5 nulls lower the coverage and are never 0.
  - A hub whose coverage would make a ranking misleading is excluded, with its value and a reason.
- **Ties** share a rank (1, 2, 2, 4). **Trends** are descriptive only (first, last, change, minimum, maximum).

Details: [architecture.md §13](docs/architecture.md#13-data-sources-and-risk-methodology).

## Technology stack

| Layer | Technology (pinned) |
|---|---|
| Backend | Python ≥ 3.11 (developed and deployed on 3.13), FastAPI 0.165.0, uvicorn 0.55.0, httpx 0.29.0, `pydantic-ai-slim[google,anthropic]` 2.77.0 |
| Model | Google Gemini `gemini-3.6-flash`, LOW thinking (D71); Anthropic Claude for evaluation runs only (D67) |
| Storage | SQLite (Python standard library `sqlite3`, WAL, versioned migrations, no ORM) |
| Frontend | React 19.3.1, TypeScript 7.0.2, Vite 8.4.1, Tailwind CSS 4.3.5, Recharts 3.11.3, lucide-react 1.86.0 (exact versions from `package-lock.json`) |
| Tests | pytest 9.2.0, ruff 0.17.6, Node's built-in test runner, Playwright 1.65.2 (installed Google Chrome), oxlint, Prettier 3.10.1 |
| Deployment | One Docker image (`node:22.23.5` build stage, `python:3.13.18-slim` runtime); Render Blueprint `render.yaml` |

## Run locally

**Prerequisites:** Python 3.11+ (3.13 recommended), Node.js 22 with npm 10, and Git. The E2E suite also needs Google Chrome. Internet access is needed for the public data APIs (they need no keys).

### 1. Backend

Windows (PowerShell), from the repository root:
```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -e "backend[dev]"
Copy-Item backend\.env.example backend\.env
```

macOS / Linux / Git Bash:
```bash
python -m venv backend/.venv
source backend/.venv/bin/activate        # Git Bash on Windows: source backend/.venv/Scripts/activate
pip install -e "backend[dev]"
cp backend/.env.example backend/.env
```

Edit `backend/.env` and set `GOOGLE_API_KEY` (a Gemini API key). Never commit `backend/.env` (it is git-ignored). Without a key you can still run the full app with the scripted model (below).

### 2. Frontend

```bash
cd frontend
npm ci
```

### 3. Run

Use two terminals, with the backend venv active in the first:

```bash
# terminal 1, from backend/
uvicorn app.main:app --reload          # API on http://127.0.0.1:8000  (health: /api/health)

# terminal 2, from frontend/
npm run dev                            # UI on http://localhost:5173  (/api is proxied to port 8000)
```

Open **http://localhost:5173**. The welcome screen lists the hubs and starter questions. No model call is made until you ask something.

### No API key: the scripted model

`MODEL_ID=function:scripted` replaces Gemini with a deterministic keyword script that calls the **same real tools**. Every number still comes from the engine and live public data; only the narrative is canned (and contains no numbers). Use it for a no-key demo or when the model provider is unavailable.

```powershell
# PowerShell, from backend\
$env:MODEL_ID = "function:scripted"; uvicorn app.main:app --reload
```
```bash
# bash, from backend/
MODEL_ID=function:scripted uvicorn app.main:app --reload
```

Process environment variables override `backend/.env`. `GET /api/health` shows the active `model_id`.

### Warm the source cache (recommended before a demo)

```bash
# from backend/, venv active
python -m app.cli warm-cache                    # FEMA records of all active hubs + the ERA5 years the evaluation uses
python -m app.cli warm-cache --years 2015-2025  # optionally more years
```

It makes free public API calls only (no model calls) and is idempotent. If a year reports `FAILED` (intermittent Open-Meteo connection errors happen), run it again: only the missing data is fetched.

## Environment variables

All are read by `backend/app/config.py` from the process environment or `backend/.env`; the template is [`backend/.env.example`](backend/.env.example). Values are never logged; `/api/health` reports only whether a key is configured.

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini API key (secret). `GEMINI_API_KEY` is accepted as an alias |
| `ANTHROPIC_API_KEY` | Optional secret, for evaluation runs with `MODEL_ID=anthropic:…` only (D67) |
| `MODEL_ID` | Model: `google:gemini-3.6-flash` (default), `function:scripted` (no key), `anthropic:<model>` (evaluation only) |
| `THINKING_LEVEL` | `MINIMAL`, `LOW` (default), `MEDIUM`, `HIGH`, or empty for the model default |
| `MODEL_MAX_RETRIES` | Provider SDK retries per model request (default 2) |
| `REQUEST_LIMIT`, `TOOL_CALLS_LIMIT`, `RUN_DEADLINE_S` | Per-question limits: 10 model responses, 24 tool calls, 90 s |
| `SOURCE_TIMEOUT_S`, `SOURCE_MAX_RETRIES`, `SOURCE_CONCURRENCY`, `SOURCE_MAX_RETRY_WAIT_S` | Public-API calls: 10 s timeout, 2 retries, 5 concurrent, longest retry wait 5 s |
| `MAX_MATRIX_HUBS`, `MAX_METRIC_COLUMNS`, `MODEL_ROWS_CAP` | Result size bounds (50 hubs, 8 columns, 20 rows sent to the model) |
| `MAX_WEATHER_YEARS`, `MAX_GROUP_MONTHS` | Longest weather period (30 years) and longest monthly grouping (60 months) |
| `DB_PATH` | SQLite file (default `backend/data/app.db`) |
| `TODAY_OVERRIDE` | Fixed "today" (ISO date) for tests and evaluations; leave unset otherwise |
| `ALERTS_FILE` | Alert rules file (default `backend/alerts.json`) |
| `STATIC_DIR` | Built frontend served at `/` (container only) |
| `ACCESS_TOKEN` | Optional access gate (secret): every route except `/api/health` needs it |
| `REQUIRE_ACCESS_TOKEN` | `true` = fail closed (503) when `ACCESS_TOKEN` is missing (set on Render) |
| `API_DOCS` | `/docs`, `/redoc`, `/openapi.json` on or off (off in the container) |
| `MAX_REQUEST_BYTES` | Largest request body (default 65,536) |

## Tests

From the repository root (the check script uses `backend/.venv` and `frontend/node_modules` itself):

```bash
python scripts/check.py          # all checks: secrets scan, ruff format + lint, pytest (offline), frontend typecheck, build, lint, unit tests
python scripts/check.py --fast   # secrets scan + ruff + pytest; no frontend steps
```

Individually:

```bash
cd backend && pytest -m "not live"   # backend tests (offline: real model requests and non-loopback sockets are blocked)
cd frontend && npm test              # frontend unit tests, incl. the CSV = display parity test
cd frontend && npm run e2e           # browser journeys J1–J16 (needs Google Chrome)
cd backend && pytest -m live         # live checks of the free public APIs (on request)
```

The E2E suite starts its own deterministic backend and a Vite server on ports 8040 and 5210 (override with `E2E_BACKEND_PORT` / `E2E_WEB_PORT`), and stops them afterwards. The backend uses the scripted model, a temporary database, recorded source fixtures and the fixed date 2026-12-02. It makes no network calls and needs no key.

Current counts on the final commit (`87b9042`): pytest 1,044 passed (3 live checks deselected), npm test 111 passed, E2E 43/43 (J1–J17).

## Evaluations

The product evaluation has 16 cases (`backend/evals/product_cases.json`): the four questions of the brief, follow-ups, a presentation change that must make no tool call, a threshold filter, and refusals (a shutdown probability, an unregistered hub, an out-of-range year). The runner drives the real API in-process with the configured model, live sources (warm cache), a fresh database and the fixed date 2026-12-02. It scores every run deterministically against golden values from the Phase 1 research; there is no LLM judge.

```bash
# from backend/, venv active. Paid commands call the model; pass MODEL_ID and THINKING_LEVEL explicitly
# (process variables override backend/.env).
python -m app.cli run-evals --dry-run                                                     # free: plan and estimated calls
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli run-evals --repeats 1 --max-cost 0.5   # PAID, about $0.21
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli run-evals --cases E02,E09 --repeats 2  # PAID, selected cases
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli compat-check         # PAID, about $0.01
```

PowerShell: `$env:MODEL_ID = "google:gemini-3.6-flash"; $env:THINKING_LEVEL = "LOW"; python -m app.cli run-evals --repeats 1 --max-cost 0.5`.

Reports are written to `backend/reports/evals-<UTC>-<model>-<thinking>.{json,md}`. Results so far on the default model:
- latest full regression `20261203T013551Z`: 12/16 cases, $0.2115, median latency 9.6 s;
- targeted rerun: E04 and E07 pass 2/2; E02 and E09 still fail;
- **final regression** on the final answer logic (`20261203T022136Z`): **14/16** cases, $0.2472, median latency 11.0 s (max 23.4 s). The brief's four questions: E01, E03 and E04 pass; E02 (Miami vs Houston) leaves out coastal flooding. E07 failed only because its no-ROI rule matched a disclaimer. Accepted by the owner without changing rules or prompts.

No failure was a wrong number. Each failure is explained in [docs/submission/evaluation-summary.md](docs/submission/evaluation-summary.md). The model comparison behind the default (D71) and every report are in [eval-reports-index.md](docs/submission/eval-reports-index.md).

## Voice input

In Chrome and Edge a microphone button next to **Ask** dictates the question into the box. Review the text, then press Ask: dictation never sends by itself (Escape stops listening). The browser's speech service (Google in Chrome, Microsoft in Edge) processes the audio; this app never receives or stores audio. The browser asks for microphone permission on first use, and it needs `http://localhost` or HTTPS. Browsers without speech recognition (e.g. Firefox) show no button; typing works everywhere.

## Alerts

Deterministic alerts with no AI model. Each rule in [`backend/alerts.json`](backend/alerts.json) watches **one** metric over the active hubs (never a merged score):
- the building-loss index (Physical Asset Risk);
- freezing days over the last 90 days (Disruption Exposure).

A check recomputes each rule with the same engine as the agent and compares it with the rule's last good snapshot.
- **What alerts:** a change in the displayed value, rank, data status or hub revision. The first check of a rule only sets the baseline.
- **Coverage changes** are reported as data, not as risk.
- **A failed source never alerts** and keeps the last good snapshot.

**How a check is triggered:**
1. **In the app:** the **Alerts** view → **Check now**.
2. **Inbound webhook:** `POST /api/alerts/check` returns the new alerts as JSON (`AlertCheckResult`), and `GET /api/alerts` lists rules and recent alerts. On the deployment the webhook needs the same access token as the rest of the API: `Authorization: Bearer <token>`, or HTTP Basic with the token as the password. Without it the response is **401**. Checks are single-flight: a request made while a check runs joins it and gets the same result.
   ```bash
   curl -X POST -H "Authorization: Bearer $ACCESS_TOKEN" https://weather-risk-analyst-hr6l.onrender.com/api/alerts/check
   curl -H "Authorization: Bearer $ACCESS_TOKEN" https://weather-risk-analyst-hr6l.onrender.com/api/alerts
   ```
   Locally (no token set): `curl -X POST http://127.0.0.1:8000/api/alerts/check`.
3. **Scheduler-friendly CLI:** `python -m app.cli check-alerts [--json]` from `backend/` (Windows Task Scheduler or cron). The exit code is 0 when every rule was compared and 1 when a rule was incomplete (source failure) or failed.

**No automatic schedule is active.** The app has no internal timer and `render.yaml` defines no cron job, so checks run only when someone presses Check now, calls the webhook or runs the CLI. Any external scheduler can call the webhook. Verified on the live URL after the final deploy `dep-dc8dm36c6qcc73emb6tg` at commit `87b9042` (2026-12-03): `POST /api/alerts/check` without a token and with a wrong Bearer token returns 401; an authenticated call returns 200 with an `AlertCheckResult` (both rules compared). The same build in Docker accepts `Authorization: Bearer <token>` and HTTP Basic.

Demo: Check now (monitoring starts) → archive Minneapolis in **Hubs** → Check now → one network event: Minneapolis removed, and Detroit moves from 8th to 7th with its value unchanged.

## Repository structure

```text
backend/
  app/              FastAPI app: API, agent, engine, registries, sources, store, alerts, presentation, CLI
    sources/        the only outbound HTTP: FEMA NRI, Open-Meteo archive + geocoding, Census
  alerts.json       the two alert rules
  evals/            16 evaluation cases, golden values, deterministic scorer, runner
  reports/          compatibility and evaluation reports (committed evidence)
  tests/            pytest suite, recorded fixtures, deterministic E2E backend
  .env.example      configuration template (no values)
frontend/
  src/              React UI: views (Welcome, Hubs, Alerts), components (chat, tables, charts, trace), shared formatter
  e2e/              Playwright journeys J1–J16
docs/
  design.md         short design document (architecture, repository, storage, methodology)
  architecture.md   complete design: contracts, schema, rules, methodology, limitations
  decisions.md      decision record D1–D80 (+ product-decisions.md P1–P9)
  implementation-plan.md, progress-log.md, dev-workflow.md   plan, history, working practices
  deploy.md         container and Render deployment, security
  demo-script.md    live demo walkthrough
  audit/            independent evaluation audit
  submission/       requirements traceability, evaluation results, checklist, AI-session export
research/           Phase 1 data-feasibility study: raw evidence, scripts, golden values (read-only)
scripts/check.py    the single check runner
Dockerfile, render.yaml   one-container image, Render Blueprint
CLAUDE.md, .claude/       instructions, rules, skills and hooks used with Claude Code
```

## Assumptions and limitations

- **County-level hazard data.** FEMA NRI values describe the hub's county, not the facility. They are long-term, release-based estimates (v1.20, December 2025), never statistics for a particular year.
- **The building-loss index is a prioritization index.** It is not a shutdown probability, a shipment-delay estimate or a company loss. Overlapping losses between hazards (e.g. storm surge and hurricane rain) cannot be ruled out, and inland flooding dominates most hubs' index (the dominant share is always shown).
- **Hazard frequencies are never summed** across hazards: their units and record periods differ.
- **Weather is modelled, not measured.** ERA5 reanalysis at the hub's coordinates: Denver 2025 has 34 modelled snow days against 26 at a NOAA station. ERA5 lags about 5 days; recent missing days reduce coverage and are never treated as zero.
- **Trends are descriptive** (first, last, change, minimum, maximum); there is no regression or forecast.
- **LLM behaviour varies.** The deterministic checks guarantee the numbers, but the metric chosen, the wording and the completeness can differ between runs. For example, the default model sometimes compares the combined Flood index where per-hazard values were asked for (evaluation case E02).
- **Single instance, shared token.** One SQLite file, one process, one shared access token; there are no per-user accounts or rate limits.
- **Out of scope by design:** forecasts and real-time weather; probabilities, costs, budgets and returns; a composite risk score; facility-level hazard modelling; PDF reports.
- **Data terms.** The Open-Meteo free API is for non-commercial use; production use would need a commercial plan.

Full list with trade-offs: [architecture.md §15](docs/architecture.md#15-assumptions-limitations-and-trade-offs).

## Data sources and attribution

| Source | Used for | Terms |
|---|---|---|
| FEMA National Risk Index, Counties, version December 2025 (1.20.0), [ArcGIS FeatureServer](https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0) | Building-loss rates, expected annual loss, exposure, hazard frequencies | Public; citation statement below |
| [Open-Meteo](https://open-meteo.com/) Historical Weather API, ERA5 reanalysis (Copernicus Climate Change Service) | Daily snowfall, minimum temperature, precipitation and gusts since 1940 | CC BY 4.0; free tier for non-commercial use (D12) |
| Open-Meteo Geocoding API, with location data based on [GeoNames](https://www.geonames.org/) | US place search when adding a hub | CC BY 4.0 |
| US Census Bureau Geocoder | Address search; county FIPS for new hubs | Public; not endorsed by the Census Bureau |

This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s).

Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), ERA5 reanalysis from the Copernicus Climate Change Service.

## Documentation

| Topic | Document |
|---|---|
| Short design (architecture, repository, storage, methodology) | [docs/design.md](docs/design.md) |
| Complete design (contracts, schema, rules, methodology, limitations) | [docs/architecture.md](docs/architecture.md) |
| Decisions | [docs/decisions.md](docs/decisions.md), [docs/product-decisions.md](docs/product-decisions.md) |
| Requirements traceability (brief → code → evidence) | [docs/submission/requirements-traceability.md](docs/submission/requirements-traceability.md) |
| Evaluation results, report index, audit | [evaluation-summary.md](docs/submission/evaluation-summary.md), [eval-reports-index.md](docs/submission/eval-reports-index.md), [audit](docs/audit/eval-audit-2026-12-02.md) |
| Deployment and security | [docs/deploy.md](docs/deploy.md) |
| Demo walkthrough | [docs/demo-script.md](docs/demo-script.md) |
| Roadmap, evaluation cases, journeys | [docs/implementation-plan.md](docs/implementation-plan.md) |
| Data-feasibility research and golden values | [research/data-feasibility/findings.md](research/data-feasibility/findings.md) |
| How the project was built with Claude Code | [docs/dev-workflow.md](docs/dev-workflow.md), [docs/progress-log.md](docs/progress-log.md), [CLAUDE.md](CLAUDE.md), AI-session export in `docs/ai-session/` ([instructions](docs/submission/ai-session-export.md)) |
| Submission checklist | [docs/submission/checklist.md](docs/submission/checklist.md) |
