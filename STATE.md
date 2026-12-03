# STATE (updated 2026-12-03 UTC: all milestones done; submission package ready; awaiting owner M9 approval)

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
| M8 Final evaluation + E2E | **done** | `main` | Final regression on `gemini-3.6-flash` LOW (D71, D82, D83): 14/16, $0.2472, median 11.0 s (`evals-20261203T022136Z`); E02 omits coastal flooding, E07 no-ROI rule matched a disclaimer; accepted by the owner |
| M9 Delivery | **ready; submission awaits owner approval** | `main` | Render final deploy `dep-dc8dm36c6qcc73emb6tg` @ 87b9042 (later commits docs-only); access token required; webhook 401/200 verified; Memphis, TN (Shelby 47157) |
| M10–M12 Voice, Alerts, UX/answer rounds | **done** | `main` | D72–D83 merged; check.py full green (1044 pytest, 111 npm); E2E 43/43; Docker build + smoke |

## Active work (one row per parallel track)
- None. All worktree branches (M12i, M12j, M12k, M9 docs) are merged into `main`.

## Next 3 actions
1. Owner: AI-session export into `docs/ai-session/` (`docs/submission/ai-session-export.md`), after the last Claude Code session ends.
2. Owner: demo rehearsal (`docs/demo-script.md`), Google spending cap, send the access token separately from the public repo link.
3. Owner: explicit M9 approval, then send `docs/submission/submission-message.md`.

## Blockers / waiting on owner
- AI-session export (mandatory deliverable, owner-only).
- Hosted network has 11 active hubs: Los Angeles, CA was added on the hosted site outside this session; owner to keep or archive.
- M9 submission only after the owner's explicit approval.

## Environment
- **Model:** default `google:gemini-3.6-flash`, `THINKING_LEVEL=LOW` (D71; compat 4/4, round 3 32/32, holdout 30/32, live UI 6/6). Anthropic for evaluation only (D67). No routing/fallback.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 1044 pytest + 111 npm tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
