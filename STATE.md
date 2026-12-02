# STATE (updated 2026-12-02 UTC, M0 closed)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier) |
| M0 Environment, Gemini config, compat check | **done** | `m0-environment` (committed, not pushed/merged) | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | todo, next | — | Unblocked once M0 is merged |
| M2 FEMA analytics + filters/top-N | todo | — | After M1 |
| M3 Historical weather + grouping/trends (critical path) | todo | — | After M1 |
| M4 Conversations + evidence reuse | todo | — | After M1 (M2 for richer reuse) |
| M5 Reliability + Analysis Trace | todo | — | After M1; completes after M2–M4 |
| M6 Presentation + UX (incl. CSV, suggestions) | todo | — | After M1 |
| M7 Hub management (UI + shared resolver) | todo | — | After M1 |
| M8 Final product evaluation + E2E suite | todo | — | After M2–M7 |
| M9 Delivery (README, design doc, session export) | todo | — | Last |

## Active work (one row per parallel track)
None. `m0-environment` is waiting for the owner to approve push and merge.

## Next 3 actions
1. Owner: approve push and merge of `m0-environment` to `main` (optionally `/code-review` first).
2. Start M1 with `/start-task M1`: typed `Matrix` contracts, FEMA client + cache, ranking engine, `rank_hubs` tool, SQLite store, ranking table in the UI.
3. In M1, verify by test that the `Hooks` trace capability does not force streamed requests.

## Blockers / waiting on owner
- Push and merge approval for `m0-environment`.
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (verified live). Thinking level: model default. Output mode chosen by Pydantic AI: tool output.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: all 6 steps PASS. Pre-commit hook active.
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
