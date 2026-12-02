# STATE (updated 2026-12-02 UTC, wave 2 merged: M2, M3, M4a, M5a, M6, M7)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier); design skills + `ui-design.md` rule added |
| M0 Environment, Gemini config, compat check | **done** | `main` | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | **done** | `main` | Owner Product QA PASS 5/5 (QA-01–09) |
| M2 FEMA analytics + filters/top-N (+ M3 integration) | **done** | `main` | compare_hubs, analyze_hub, get_metrics, FEMA + weather filters (E15), D31–D36 incl. D34 comparability and D36 grounding validator; Gemini $0.34 total |
| M3 Historical weather + grouping/trends | **done** | `main` | Weather client + year-chunk cache, periods, weather metrics, time series; Denver 2025 = 9.32 % live |
| M4 Conversations + evidence reuse | **M4a done**; **M4b in review** | `m4b-conversations-reuse` | M4a: list/detail/rename/delete API. M4b: history replay with repair, richer evidence index, QA-08/10/12 rules + validator checks, D40 safe delete, conversation sidebar; full check 8/8, 657 tests; live check by orchestrator pending |
| M5 Reliability + Analysis Trace | **M5a done**; M5b todo | `main` | M5a: deadline-aware retries, Semaphore(5), typed source errors, source telemetry, `usage.py`. M5b: trace wiring, degraded answers, usage/cost in RunView, trace UI |
| M6 Presentation + UX | **done** | `main` | Welcome, bar/line charts (Recharts 3.11.3), cards, breakdown, sources, states, CSV parity, chips, scripted model (`MODEL_ID=function:scripted`), "New analysis"; QA-04–07 |
| M7 Hub management | **done** | `main` | DB registry + revisions, resolver (Open-Meteo Geocoding, Census), 7 validation checks, hub API + HubsView |
| M8 Final evaluation + E2E | **M8a done** (runner); full run + Playwright todo | `main` | `run-evals` (deterministic scorer, 2 repeats, `--max-cost`) + `warm-cache`; all 16 cases ready (dry run, ~70 calls ≈ $1.40); live smoke 2/2 ($0.08) |
| M9 Delivery | **on hold** | — | Not started until the owner's full approval (2026-12-02) |

## Active work (one row per parallel track)
- M4b (`m4b-conversations-reuse` worktree): history replay, evidence index, view options, QA-08/10/12, conversation sidebar UI.
- M8b (`m8b-e2e` worktree): **done, awaiting review/merge.** Playwright 1.65.2 E2E suite (system Chrome, scripted mode, recorded fixtures): J1–J4, J6–J8 pass (8 tests), J5 `fixme` until M4b; `npm run e2e`. D42 applied (E03/E06/E14 also accept `rank_hubs`). Scripted model: threshold filter (J4) + comparison-context fix.
- M6b (`m6b-design-system` worktree): design tokens + data components, welcome and hubs screens, per owner design direction and the design skills.
- Owner QA of the M2/M3 integration build (`e7cbab7`) on the running app.

## Next 3 actions
1. Process the owner QA results on build `e7cbab7`; merge M4b after review.
2. M4b (history replay, evidence index, view options, QA-08, QA-10/QA-12 answer rules, conversation sidebar UI with the design skills).
3. M5b after M4b (shared `agent.py`): trace wiring incl. QA-09/QA-11, degraded answers, usage/cost in RunView, trace UI. Then M8 (Playwright + full live eval) → M9.

## Blockers / waiting on owner
- None. D37–D43 approved 2026-12-02 (D40 safe in-flight handling → M4b; D42 tools rule → M8; D43 95 % provisional, review in M8).
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (verified live). Prices centralised in `config.MODEL_PRICES` ($1.50 in / $7.50 out per 1M).
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 582 tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
