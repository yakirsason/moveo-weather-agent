# STATE (updated 2026-12-02 UTC: M4b, M6b, M8b merged)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier); design skills + `ui-design.md` rule added |
| M0 Environment, Gemini config, compat check | **done** | `main` | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | **done** | `main` | Owner Product QA PASS 5/5 (QA-01–09) |
| M2 FEMA analytics + filters/top-N (+ M3 integration) | **done** | `main` | compare_hubs, analyze_hub, get_metrics, FEMA + weather filters (E15), D31–D36 incl. D34 comparability and D36 grounding validator; Gemini $0.34 total |
| M3 Historical weather + grouping/trends | **done** | `main` | Weather client + year-chunk cache, periods, weather metrics, time series; Denver 2025 = 9.32 % live |
| M4 Conversations + evidence reuse | **done** | `main` | M4a API + M4b: history replay (repaired on load), evidence index, view options, reuse/invalidation, D40 safe delete, QA-08/10/12/14/15 checks, conversation sidebar (J5) |
| M5 Reliability + Analysis Trace | **M5a done**; **M5b done on branch** (awaiting review/merge) | `m5b-trace-reliability` | M5a: deadline-aware retries, Semaphore(5), typed source errors, source telemetry, `usage.py`. M5b: trace wiring (arguments, tokens, cache, retries), truthful tool status (QA-11), per-hub source failures (QA-17), degraded answers, usage/cost in RunView (D44 hidden), AnalysisTrace + StatusBanner, CSV QA-18, D50/D51; acceptance table green |
| M6 Presentation + UX | **done** (+ M6b design foundation) | `main` | Components, CSV parity, chips, scripted model; M6b: design tokens, restyled data components, Welcome and Hubs, D44 bar labels, QA-16/19 UI parts (breakdown ranks need D50) |
| M7 Hub management | **done** (+ M7b restore, D44/D56) | `main` | DB registry + revisions, resolver (Open-Meteo Geocoding, Census), 7 validation checks, hub API + HubsView |
| M8 Final evaluation + E2E | runner + Playwright suite done; realignment + full run todo | `main` | `run-evals` (16/16 ready) + `warm-cache`; Playwright J1–J8 (system Chrome, scripted); specs need realignment to the M6b/M4b UI; full live eval after M5b |
| M9 Delivery | **on hold** | — | Not started until the owner's full approval (2026-12-02) |

## Active work (one row per parallel track)
- M5b (`m5b-trace-reliability`): M5 acceptance table, QA-09/11/13/17/18, QA-05 backend, D44, D50/D51 and the dedupe flaky test done; full check 8/8 (719 tests); merged with `main` 59df6db; awaiting orchestrator review, live check and merge. E2E J6/J8 need text updates (report).
- Orchestrator: live check of M4b on `main`.
- M7b (`m7b-hub-restore`): restore archived hubs (D44) implemented and checked (full check 8/8, J7b E2E passing); awaiting orchestrator review and merge.

## Next 3 actions
1. UI integration: realign the E2E specs to the M6b/M4b UI, un-fixme J5, apply the design tokens to the shell, chat, answer and sidebar, and QA-05 at answer level.
2. M5b (trace QA-09/11/13, degraded answers, QA-17/18, D44 hide cost, D50/D51) and M7b (hub restore, D44), in parallel.
3. Then M8: full live evaluation + E2E → owner review. M9 on hold.

## Blockers / waiting on owner
- None. D56 approved 2026-12-02 (restore refused with 409 when the county is occupied).
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (verified live). Prices centralised in `config.MODEL_PRICES` ($1.50 in / $7.50 out per 1M).
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 582 tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
