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
| M8 Final evaluation + E2E | **done; awaiting owner review** | `main` | flash-lite (D65 default) 12/16, $0.16, median 3.4 s; 4 failures are model quality (no product defect); hydrogen 14/16 (both failures fixed by D64); E2E 10/10; 757 tests |
| M9 Delivery | **preparation in progress** (owner, 2026-12-02); submission needs owner approval | `m9a-deploy`, `m9b-docs` | Deploy preparation (no deploy), README/design/submission materials; final review, UI/UX review, bonus assessment running |

## Active work (one row per parallel track)
- M8: 9-config evaluation, 2 runs per case (budget $8 incl. holdout), then the holdout set H01–H16 on the strongest.
- Final review (read-only): architecture, code, security, assignment compliance.
- M9a (`m9a-deploy`): container + static serving + deploy guide; no deployment without owner approval.
- M9b (`m9b-docs`): README, design.md, submission checklist, evaluation summary placeholders, demo script.
- UI/UX final review (read-only, scripted instance).
- Bonus assessment (plan only): Voice, Alerts, Streaming.
- M9c (`m9c-security`): D71 default `gemini-3.6-flash` LOW, D72 security hardening and `render.yaml` (Render Blueprint, frankfurt); checks and E2E green; awaiting review and merge (not deployed).

## Next 3 actions
1. Owner review of the M8 evaluation.
2. The owner decides whether the flash-lite model-quality gaps (E02 metric choice, E04 empty premise check, E05 follow-up, E10 truncated value) need work before delivery.
3. M9 only after the owner's full approval.

## Blockers / waiting on owner
- Owner review of the M8 evaluation; M9 on hold until the owner's full approval.
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** default `google:gemini-3.8-flash`, `THINKING_LEVEL=MEDIUM` (D66); verified at runtime (provider model name `gemini-3.8-flash`; thinking tokens in responses). Prices $0.75/$3.75/$0.075 per 1M through 2026-12-31, doubling from 2027-01-01. No routing/fallback; no model change without the owner's approval.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5, Recharts 3.11.3. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: 8 steps (adds `npm lint`, `npm test`); 582 tests on `main`. Pre-commit hook active.
- **Skills:** `start-task`, `finish-task`, `frontend-design` (Anthropic, Apache-2.0), `dashboard-design` (MIT, reviewed; promo sign-off removed).
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
