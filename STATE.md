# STATE (updated 2026-12-02 UTC, orchestration wave 1)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier) |
| M0 Environment, Gemini config, compat check | **done** | `main` | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | **done — awaiting orchestrator review + merge** | `m1-vertical-slice` (worktree) | Live acceptance passed (golden ranking, 3 Gemini calls, ≈$0.03); checks 6/6 PASS |
| M2 FEMA analytics + filters/top-N | todo | — | After M1 |
| M3 Historical weather + grouping/trends (critical path) | todo | — | After M1 |
| M4 Conversations + evidence reuse | todo | — | After M1 (M2 for richer reuse) |
| M5 Reliability + Analysis Trace | todo | — | After M1; completes after M2–M4 |
| M6 Presentation + UX (incl. CSV, suggestions) | todo | — | After M1 |
| M7 Hub management (UI + shared resolver) | todo | — | After M1 |
| M8 Final product evaluation + E2E suite | eval content **merged** (agent B) | `main` | 16 cases in `backend/evals/product_cases.json`, golden values recomputed from research (157 tests); running them waits for M2–M7 |
| M9 Delivery (README, design doc, session export) | todo | — | Last |

## Active work (one row per parallel track)
Orchestrated by the main session. Agents work in isolated worktrees; the orchestrator reviews, runs checks and merges.

| Track | Agent | Branch | Owns |
|---|---|---|---|
| M1 vertical slice | A | `m1-vertical-slice` | `backend/app/*`, `backend/tests/*` (except eval goldens), `frontend/*` |
| ~~Eval content~~ | B | merged to `main` (`0adff02`) | done |

Wave 2 (after M1 is merged and contracts are frozen): M2, M3, M6 and M7 in parallel; then M4 → M5; then M8 → M9.

## Next 3 actions
1. Agent A completes M1 → orchestrator review + checks → merge (owner approval).
2. Owner-review findings: apply the weather cache completeness rule (M3 brief) and update `architecture.md` (limits, file layout, eval file name) after the M1 merge.
3. Launch wave 2: M2, M3, M6, M7 in parallel worktrees.

## Blockers / waiting on owner
- None for merges: standing approval granted 2026-12-02 (orchestrator merges and pushes after review + green checks).
- Optional practices: GitHub Actions check; PR per milestone.

## Environment
- **Model:** `google:gemini-4-hydrogen` (verified live). Thinking level: model default. Output mode chosen by Pydantic AI: tool output.
- **Credentials:** configured by the owner in `backend/.env` (git-ignored, never read or printed by Claude).
- **Backend:** `backend/.venv`, Python 3.13, pinned deps (pydantic-ai-slim[google] 2.77.0, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0).
- **Frontend:** Vite 8, React 19, TS 7, Tailwind 4.3.5. Dev URL `http://localhost:5173` (listens on `::1`); `/api` is proxied to `127.0.0.1:8000`.
- **Checks:** `python scripts/check.py`: all 6 steps PASS. Pre-commit hook active.
- **Tools on this machine:** Python 3.13, Node 22, npm 10, Docker 29.8, Git Bash. Not installed: make, uv.
