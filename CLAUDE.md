# AI Weather Risk Analyst: working rules for Claude Code

Conversational analyst for logistics weather risk (MOVEO assignment).
- **Backend:** Python/FastAPI + Pydantic AI (Google Gemini as the application model; Anthropic for evaluation runs only, D67) + SQLite.
- **Frontend:** React/TS/Vite/Tailwind/Recharts.
- Local execution only.

## Where things are (read on demand; never copy their content into other files)
- **Current state, board and next actions:** `STATE.md` (injected automatically at session start)
- **Roadmap, milestones and acceptance criteria:** `docs/implementation-plan.md`
- **Design (single source of truth):** `docs/architecture.md`
- **Decisions:** `docs/decisions.md` (D1–D30, A1–A8, C-items), `docs/product-decisions.md` (P1–P9)
- **Working practices:** `docs/dev-workflow.md` · **History:** `docs/progress-log.md` (append-only)
- **Phase 1 research** (read-only evidence + golden values): `research/data-feasibility/`

## Non-negotiables (decisions not yet visible in code)
- **Numbers come only from the engine.** Every number shown to users comes from `engine.py` through stored evidence. The LLM never produces numbers for tables, charts or cards; `AgentAnswer.components` reference evidence IDs only.
- **Missing data (D10):**
  - FEMA "Not Applicable" counts as 0 in the aggregate only, and stays flagged.
  - FEMA "Insufficient Data" never becomes 0.
  - Open-Meteo nulls reduce coverage; they are never zero.
  - FIPS codes are 5-character strings.
- **Separate dimensions:** Physical Asset Risk and Disruption Exposure are never merged into one score, and hazard frequencies are never summed.
- **Forbidden FEMA fields for comparing hubs:** `_ALR_NPCTL` (a building + population + agriculture blend), `_RISKS`, `_RISKR`, `_EALR` and composite `ALR_VALB`.
- **Typed results:** `Matrix` results are strongly typed (D24). No `dict[str, Any]` crosses a module boundary.
- **Boundaries:** only `backend/app/agent.py` imports `pydantic_ai`; only `backend/app/sources.py` makes outbound HTTP.
- **Dependencies are pinned** (`pydantic-ai-slim[google,anthropic]==2.77.0`). Add no dependency without owner approval.
- **`contracts.py` is frozen after M1:** additive changes only, and update `docs/architecture.md` §5 in the same commit.
- **Ask the owner in chat first** before any credential or `.env` change. The owner inserts API keys himself. Paid Gemini calls are authorised for development, kept minimal, with a budget stated per task.
- **Merging and pushing:** the owner granted the **orchestrating session** standing approval (2026-12-02) to merge milestone branches into `main` and push, after review plus green `python scripts/check.py`. Milestone/worktree agents never merge or push.
- **Never modify `research/**/evidence/**`** (raw evidence).
- **Progress:** no time estimates and no automatic scope cuts (D23). Report verified milestones and real blockers.

## Commands
The backend and frontend skeletons are created in M0; until then only the check script and git exist.
- **Setup:**
  - `python -m venv backend/.venv`, activate it, then `pip install -e "backend[dev]"`
  - `cd frontend && npm ci`
- **All checks** (before every commit; show the output): `python scripts/check.py`. `--fast` runs secrets + lint + unit tests.
- **Run:** backend `uvicorn app.main:app --reload` (from `backend/`); frontend `npm run dev` (from `frontend/`).
- **Tests:** `pytest -m "not live"`. Live source checks (`pytest -m live`) only when asked.
- **Gemini:** `python -m app.cli compat-check` (M0) and `python -m app.cli run-evals` (M8). Both are paid and need owner approval.
- **No API key needed:** set `MODEL_ID=function:scripted` to use the scripted model.

## Workflow
- **Start and finish:** start a task with `/start-task <milestone>`; finish it with `/finish-task`. Use `/clear` between unrelated tasks.
- **Plan and test:** use plan mode for multi-file or non-trivial work. Write tests first for deterministic code (engine, metrics, periods, store, CSV).
- **Branches:** one branch per milestone (`m1-vertical-slice`); `main` stays green. The commit prefix is the milestone ID (`M1: ...`).
- **Parallel work:** only in separate worktrees (`claude --worktree <name>`). Respect the file ownership in `docs/implementation-plan.md` §4 and `docs/dev-workflow.md` §4.
- **When unsure:** if a requirement is ambiguous or conflicts with a decision, stop and ask. Never silently change a decision; new decisions are proposed as D31+ for owner approval.

## Gotchas
- **Windows:** the dev machine runs Windows. Use Git Bash or PowerShell-safe commands, and set config paths through env vars.
- **Usage limits:** `UsageLimits.request_limit` counts model responses including output repairs; SDK retries and fallback attempts don't count (review §9.1).
- **Gemini via Pydantic AI:** don't force `tool_choice`. Set `max_retries` explicitly, because the Google SDK default is 0.
- **ERA5 lag:** ERA5 lags about 5 days, so never treat recent nulls as zero. `TODAY_OVERRIDE` makes periods reproducible.
- **Hooks trace:** must not turn requests into streamed ones; this is verified by a test in M1.
- **Vite dev server:** it listens on `localhost`, which resolves to `::1` on this machine. Test it with `http://localhost:5173`, not `127.0.0.1` (on Windows a refused connection stalls about 2 s per try).
- **Format hook:** runs `ruff check --fix` after every edit; F401 (unused import) is marked unfixable so an import added one edit before its first use is not deleted.
