# STATE (updated 2026-12-02 UTC: M0–M7 done; M8 evaluation next; M9 on hold)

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
| M5 Reliability + Analysis Trace | **done** | `main` | M5a sources + M5b: trace with arguments/tokens/sources/cache, truthful tool status, source issues, degraded answers, readable run errors, D44 hidden cost, D50/D51, QA-05/09/11/13/17/18; M5 acceptance table passes |
| M6 Presentation + UX | **done** (+ M6b design foundation) | `main` | Components, CSV parity, chips, scripted model; M6b: design tokens, restyled data components, Welcome and Hubs, D44 bar labels, QA-16/19 UI parts (breakdown ranks need D50) |
| M7 Hub management | **done** (+ M7b restore, D44/D56) | `main` | DB registry + revisions, resolver (Open-Meteo Geocoding, Census), 7 validation checks, hub API + HubsView |
| M8 Final evaluation + E2E | runner, Playwright (10/10), D61 done; evaluation in progress | `main` | hydrogen interim 10/10 runs passed before the cap; flash-lite 4/16 (validator date bug + spec drift + model quality); D63 fixes, then the final hydrogen run |
| M9 Delivery | **on hold** | — | Not started until the owner's full approval (2026-12-02) |

## Active work (one row per parallel track)
- M8e (`m8e-eval-fixes` worktree): D36 date false positive + D63 eval rule alignment.

## Next 3 actions
1. Merge M8e; regression run on flash-lite (cheap).
2. Final acceptance: all 16 cases × 1 on hydrogen (D63, about $1, capped) → evaluation report for the owner.
3. Owner review. M9 on hold until the owner's full approval.

## Blockers / waiting on owner
- Owner: change `MODEL_ID` in `backend/.env` to `google:gemini-3.5-flash-lite` (or delete the line) so the default applies without a process override.
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** default `google:gemini-3.5-flash-lite` (D65). Hydrogen only with the owner's explicit approval. The owner's `backend/.env` still sets `MODEL_ID=google:gemini-4-hydrogen` (owner to change); until then servers and runs pass `MODEL_ID=google:gemini-3.5-flash-lite` in the process environment.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 582 tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
