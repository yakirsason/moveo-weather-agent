# STATE (updated 2026-12-02 UTC, planning session)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done (merged to `main`) | — | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done (merged to `main`) | — | CLAUDE.md, rules, skills, hooks, STATE, log, check script, pre-commit |
| M0 Environment, Gemini config, compat check | todo | — | Waiting for owner authorisation |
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
1. Owner: restart Claude Code (or open `/hooks`) so the new hooks load.
2. Owner: authorise the implementation phase (minimal paid Gemini calls) and confirm the persistence schema (C2 + C10 + C11).
3. Start M0: repository skeleton, `.env.example` / `.env` placeholder → owner inserts the Gemini key → `compat-check`.

## Blockers / waiting on owner
- Implementation-phase authorisation.
- Persistence schema confirmation (C2 + C10 + C11).
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (to be verified live in M0).
- **Credentials:** not configured; the owner inserts the key into `backend/.env`.
- **Pydantic AI:** 2.77.0 (planned pin).
- **Backend/frontend skeleton:** not created.
- **Cache:** not warmed.
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv, ruff (ruff arrives with the backend dev deps).
