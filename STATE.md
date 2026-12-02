# STATE (updated 2026-12-02 UTC, M0 session)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done (merged to `main`) | — | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done (merged to `main`) | — | CLAUDE.md, rules, skills, hooks, STATE, log, check script, pre-commit |
| M0 Environment, Gemini config, compat check | in progress | `m0-environment` | Skeleton done and checks green; waiting for the owner's Gemini key, then the live compat-check |
| M1 Vertical slice (FEMA ranking end to end) | todo | — | After M0 |
| M2 FEMA analytics + filters/top-N | todo | — | After M1 |
| M3 Historical weather + grouping/trends (critical path) | todo | — | After M1 |
| M4 Conversations + evidence reuse | todo | — | After M1 (M2 for richer reuse) |
| M5 Reliability + Analysis Trace | todo | — | After M1; completes after M2–M4 |
| M6 Presentation + UX (incl. CSV, suggestions) | todo | — | After M1 |
| M7 Hub management (UI + shared resolver) | todo | — | After M1 |
| M8 Final product evaluation + E2E suite | todo | — | After M2–M7 |
| M9 Delivery (README, design doc, session export) | todo | — | Last |

## Active work (one row per parallel track)
None.

## Next 3 actions
1. Owner: `cp backend/.env.example backend/.env` and paste the Gemini key into `GOOGLE_API_KEY=`.
2. Run `python -m app.cli compat-check` (from `backend/`; a handful of paid calls); review the report with the owner.
3. Close M0 (`/finish-task`), then start M1 (vertical slice).

## Blockers / waiting on owner
- Gemini key in `backend/.env` (owner action).
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (to be verified live in M0).
- **Credentials:** not configured yet; the owner inserts the key into `backend/.env`.
- **Pydantic AI:** 2.77.0 (planned pin).
- **Backend/frontend skeleton:** created (`backend/.venv` with pinned deps; `frontend/node_modules`); `python scripts/check.py` is fully green.
- **Cache:** not warmed.
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv, ruff (ruff arrives with the backend dev deps).
