# STATE (updated 2026-12-02 UTC, wave 1 merged)

## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| Planning (Phases 1–3) | done | `main` | Decisions D1–D30, A1–A8, P1–P9 |
| Dev workflow setup (S0) | done | `main` | Hooks verified firing (ruff, prettier) |
| M0 Environment, Gemini config, compat check | **done** | `main` | Gemini 4 Hydrogen verified live; compat 4/4 PASS ($0.02) |
| M1 Vertical slice (FEMA ranking end to end) | **done** | `main` | Live golden ranking reproduced; 3 Gemini calls ($0.03); 261 tests pass on `main` |
| M2 FEMA analytics + filters/top-N | todo | — | After M1 |
| M3 Historical weather + grouping/trends (critical path) | **review** | `m3-weather` | Weather client + year-chunk cache, periods, 6 weather metrics, ranking/comparison/time_series; Denver 2025 = 9.32 % live; compare_hubs wiring after M2 |
| M4 Conversations + evidence reuse | todo | — | After M1 (M2 for richer reuse) |
| M5 Reliability + Analysis Trace | todo | — | After M1; completes after M2–M4 |
| M6 Presentation + UX (incl. CSV, suggestions) | **done, awaiting review/merge** | `m6-presentation` | Welcome, charts (Recharts 3.11.3), cards, breakdown, sources, states, copy, CSV + parity test, chips, scripted model; QA-04..07, D34/D35 UI; J1-J3 scripted PASS; live J1 sanity $0.019 |
| M7 Hub management (UI + shared resolver) | **done** | `main` | Merged 2026-12-02 |
| M8 Final product evaluation + E2E suite | eval content **merged** (agent B) | `main` | 16 cases in `backend/evals/product_cases.json`, golden values recomputed from research (157 tests); running them waits for M2–M7 |
| M9 Delivery (README, design doc, session export) | todo | — | Last |

## Active work (one row per parallel track)
- M6 (`m6-presentation` worktree): committed (merged main @ 5704439), full check 8/8 PASS; awaiting orchestrator review. After M2 lands: compare_hubs/analyze_hub drive line_chart/breakdown in scripted mode; Breakdown can use M2's HubBreakdownContext (shares, ranks); M7 adds HubsView to the App.tsx VIEWS slot.
- M4a (`m4-conversations` worktree): conversation management backend (list, detail/resume, rename, delete + cascade) committed, awaiting orchestrator review. M4b (history replay in agent.py, evidence index, QA-08, view options, frontend sidebar) waits for M2/M6.
- M3 (`m3-weather` worktree): implementation committed, awaiting orchestrator review; then `git merge main` after M2 and wire `compare_hubs` (group_by, multi-period, time_series).
- M8a (`m8-eval-runner` worktree): `run-evals` runner + deterministic scorer + `warm-cache`, merged with main (M2/M3/M4a/M5a/M6/M7) and adapted; all 16 cases ready (dry run, 2 repeats ~70 calls); awaiting review. Full live evaluation is the next M8 step.
- M5a (`m5-source-reliability` worktree): data-layer reliability + cost accounting committed (deadline-aware bounded retries, typed `SourceErrorCode`, per-attempt semaphore, source telemetry, `usage.py`); awaiting review. M5b (Hooks trace, `build_degraded()`, usage/cost in RunView, UI) after M2.
None. Wave 1 (M1 + eval content) is merged. Wave 2 is next: M2, M3, M6, M7 in parallel worktrees under `.claude/worktrees/` (created manually; automatic isolation fails on the `c:`/`C:` path case).

## Next 3 actions
1. Launch wave 2: M2 (FEMA analytics + filters), M3 (weather + periods + grouping; weather cache completeness rule), M6 (presentation + UX), M7 (hub management).
2. Per agent: review → strict full `check.py` → merge → push (standing approval).
3. Then M4 → M5; then M8 (run evals + E2E) → M9. Owner QA findings QA-01–09 (impl-plan §6.2) are acceptance checks for M2, M4, M5, M6.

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
