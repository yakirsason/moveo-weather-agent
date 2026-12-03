# Development workflow plan: Claude Code rules, tracking, branches, DB discipline, deploy readiness

**Status: ACTIVE since 2026-12-02** (owner-approved). The files in §9 exist in the repository; where a live file differs from a draft here, the live file wins. The only deviation: file-path deny rules use `Edit(path)`, which covers every file-writing tool, so there are no `Write(path)` rules. No `allow` rules were added; the owner may add them through `/permissions`.

**Goal:** a lightweight setup sized for a ~1-day, single-owner project built with Claude Code (sometimes two parallel sessions). It should:
- keep context across sessions;
- prevent collisions and silent regressions;
- enforce the project's non-negotiables;
- keep the DB fast and well-structured;
- leave cloud deployment a short step.

**Principle:** each rule lives in the cheapest mechanism that enforces it.

| Kind of rule | Mechanism |
|---|---|
| Hard rules (protected files, secrets, push) | Permissions and hooks: enforced, not "remembered" |
| Architecture rules (import boundaries, numbers from the engine) | Tests: they fail loudly |
| Conventions and workflow | A short `CLAUDE.md` plus 2 skills that load only when used |
| Project state and history | 2 files in the repo, readable by Claude, ChatGPT and the owner |

**Anthropic guidance applied** (code.claude.com docs: best-practices, memory, hooks-guide, skills, sub-agents, settings; read 2026-12-02):
- `CLAUDE.md` "target under 200 lines", only what Claude can't learn by reading the repo.
- Multi-step procedures go into **skills**; rules for one part of the code go into **path-scoped rules** in `.claude/rules/`.
- If a rule must hold, use a **hook or permission rule**; "adding IMPORTANT probably won't fix it".
- `/clear` between unrelated tasks.
- Give Claude "something it can run that comes back pass or fail".
- Parallel sessions in **git worktrees**.
- **Stop hooks fire every turn**, so we don't use them.
- `deny` permission rules hold in every mode.

## 1. What we deliberately do NOT set up (anti-overengineering)

| Not doing | Why |
|---|---|
| Custom subagents | The built-ins (Explore for search, `/code-review` for review) cover the need. Add one only if a task repeats 3+ times |
| A Stop hook running tests | It fires every turn and loops; tests run at commit time instead |
| Many skills / slash commands | Two procedures matter: starting and finishing a task |
| A dedicated "tracking agent" | Tracking is file-based (`STATE.md` + `progress-log.md` + git), so it survives sessions and is visible to ChatGPT |
| Nested `CLAUDE.md` per folder | Two path-scoped rule files do the same with less duplication |
| Makefile / uv / task runners | `make` and `uv` are not installed; one stdlib `scripts/check.py` plus npm scripts suffices |
| ORM / Alembic / Postgres | SQLite + `PRAGMA user_version` mini-migrations (§6) |
| Kubernetes / Terraform / multi-service deploy | One container when deployment is approved (§7) |
| A separate `ROADMAP.md` | The roadmap already exists ([implementation-plan.md](implementation-plan.md)); live status sits in `STATE.md` (no duplication) |

## 2. Context continuity: three files, three roles

| File | Role | Who writes it, and when | Size |
|---|---|---|---|
| [implementation-plan.md](implementation-plan.md) | **The roadmap:** milestones, acceptance criteria, estimates. Stable | Changed only when the plan changes (owner-approved) | — |
| `STATE.md` (repo root) | **Live snapshot:** milestone board, active branches, next actions, blockers, environment. **Overwritten** to stay current | `/finish-task` at the end of every task; read automatically at session start (hook) | ≤ 60 lines |
| `docs/progress-log.md` | **History:** what was done, how, test evidence, deviations, follow-ups. **Append-only** | `/finish-task`, one entry per completed task or milestone | Grows |
| [decisions.md](decisions.md) | Decisions made during development (D22+, in the same format) | Only when a real decision appears; owner-approved | — |

These files never repeat the architecture; they link to it. The ChatGPT reviewer can follow progress from `STATE.md` plus the log on GitHub.

## 3. Engineering process per task

```text
SessionStart hook ──► STATE.md injected into context (automatic)
/start-task <id>  ──► read acceptance criteria → create/switch branch → (plan mode for multi-file or non-trivial work) → log "started"
implement         ──► tests first for deterministic code → smallest working increment → python scripts/check.py
milestone end     ──► /code-review (fresh, independent review) → fix
/finish-task      ──► checks green (output shown) → update STATE.md → append progress-log → docs-drift check → commit
owner             ──► approves merge/push (and optional PR for ChatGPT review)
/clear            ──► before the next unrelated task
```

**Definition of done** (checked by `/finish-task`):
1. `python scripts/check.py` passes, and its output is shown.
2. The acceptance criteria of the task are met (cited).
3. No architecture boundary is broken. Boundary tests exist (§5).
4. If contracts or schema changed, `architecture.md` is updated in the same commit.
5. `STATE.md` and the log are updated.
6. No secrets, no `research/` evidence changes.

**Tests first where it pays:** engine, metrics, period resolution, request keys, CSV formatting, store queries. Write the golden or failing test, then the code. UI and agent-prompt work: implement first, then verify (scripted-model test, screenshot or manual check).

**Context hygiene:**
- One milestone per session where possible; `/clear` between tasks.
- After two failed corrections, `/clear` and re-prompt.
- Use the Explore subagent for wide searches.
- Never paste large evidence into the chat; point to paths.

## 4. Branches, parallel work, collisions

**Model:**
- **`main` is always green and integrated.**
- **One short-lived branch per milestone or item:** `m1-vertical-slice`, `m3-weather`, `m7-hub-management`. Commit prefix = item ID (`M1: add FEMA client`).
- **Merging:** rebase on `main`, `check.py` green, then `git merge --ff-only` (or squash) locally.
- **Push:** only with owner approval. Optionally a PR per milestone so ChatGPT can review it through GitHub MCP before merging.

**Parallel tracks.** The number of tracks follows real dependencies, shared files and integration risk (D29); there is no fixed limit:
- Use `claude --worktree <name>` (or `git worktree add`). Each session has its own checkout, so edits can't collide.
- Track split and file ownership follow [implementation-plan.md](implementation-plan.md) §4: backend core vs frontend (or weather).
- `.worktreeinclude` copies only `backend/.env` into new worktrees.

**Collision rules:**

| Shared file | Rule |
|---|---|
| `backend/app/contracts.py` | Frozen after M1; additive changes only, made on the backend track; the frontend regenerates types after merging |
| `metrics.py` / `engine.py` | FEMA sections belong to the backend track, weather sections to the weather track |
| `STATE.md` | On branches, edit **only your track's row** in "Active work"; the full update happens on `main` at merge |
| `progress-log.md` | Append-only; merge conflicts are resolved by keeping both entries |
| `.claude/`, `CLAUDE.md`, `scripts/` | Changed only on `main` |

## 5. Rules as tests: architecture boundaries

Cheap tests, under 1 second, are more reliable than prose:

| Test | Enforces |
|---|---|
| Only `backend/app/agent.py` imports `pydantic_ai` | A1 condition |
| Only `sources.py` imports `httpx` / `urllib.request` | Outbound HTTP boundary |
| `engine.py` / `metrics.py` do not import `store`, `agent` or `main` | Pure deterministic core |
| Every `MetricDefinition` has unit, source, limitations and a calc function | Registry is the single source of truth (D16) |
| Golden values (Phase 1 results) | Numerical accuracy |
| `pytest -m "not live"` makes no network calls (`models.ALLOW_MODEL_REQUESTS=False`, socket guard) | No hidden paid or external calls |

## 6. Database discipline (applies to [architecture.md](architecture.md) §6)

The aim is correct writes, no excessive reads, and negligible DB time per request. This is a judgement target (DB time well under 50 ms per request) and is measured through trace timings.

**Connection and settings** (`store.py`):
- stdlib `sqlite3`.
- On open: `PRAGMA journal_mode=WAL; foreign_keys=ON; synchronous=NORMAL; busy_timeout=5000`.
- One short-lived connection per unit of work. From async code, call through `anyio.to_thread.run_sync`; FastAPI already runs `def` endpoints in its threadpool.
- No ORM. All SQL lives in `store.py`, as small named functions.

**Write pattern:**
- Append-only `run_events`, inserted **as events happen**. This is required for partial results and the live trace; each insert is tiny.
- `runs` gets one insert at start and one update at finish.
- **Raw source payloads only in `source_cache`.** Events store cache keys plus the computed `Matrix`, never raw API bodies.
- `result_json` is bounded by the matrix limits (≤ 8 hubs × 6 columns; series ≤ 30 years or 60 months).

**Read pattern** (each screen or action has a fixed, small number of queries, with **no N+1**):

| Action | Queries |
|---|---|
| Open conversation | 2: runs ordered by `seq`; that conversation's evidence and trace events |
| Agent run start | 2: history (`model_messages_json` of the last N runs, N configurable) + evidence index (`LIMIT 20`) |
| Resolve answer components | 1: `evidence_id IN (…)` scoped by `conversation_id` |
| Source data | PK lookup in `source_cache`; FEMA county snapshot memoised in-process per `NRI_VER`; hub registry held in memory and reloaded only on hub change |

**Two small schema refinements (proposed C10):**
- `run_events.summary TEXT`, e.g. `"ranking aggregate_building_loss_rate · 8 hubs · NRI v1.20"`. The evidence index reads it without parsing `result_json`.
- Indexes: `run_events(conversation_id, evidence_id)`, `run_events(conversation_id, request_key)`, `run_events(run_id, seq)`, `runs(conversation_id, seq)`.

**Schema evolution (proposed C11):**
- `PRAGMA user_version` + an ordered list of SQL migration strings in `store.py`, applied at startup.
- Never edit an applied migration.
- The dev DB (`backend/data/app.db`, gitignored) is disposable.

## 7. Cloud-deploy readiness (decide later; design for it now)

**Zero-cost choices made now** (proposed C12):
1. All configuration comes from env vars (`config.py`); no OS-specific paths; `DATA_DIR` is configurable.
2. The frontend calls a **relative** `/api` (Vite proxy in development).
3. In production mode, FastAPI **serves the built frontend** (`StaticFiles`), so one process and one port.
4. `/api/health` exists.
5. `.dockerignore` is added when the Dockerfile is.

**Built in M9a and deployed in M9c** (Render, owner-approved 2026-12-02; https://weather-risk-analyst-hr6l.onrender.com): `Dockerfile`, `.dockerignore`, static serving, the request guard and `render.yaml`; the runbook and deploy checklist are in [deploy.md](deploy.md).

**Deployment shape (as planned under D30 and built; Docker 29.8 is installed locally for testing):**
- One multi-stage `Dockerfile`: Node build of the frontend → Python slim runtime with `uvicorn`.
- One container; secrets as platform env vars; SQLite on a **persistent volume, single instance**. Examples: Render disk, Fly.io volume. A Render MCP connector is configured in this environment.
- Platforms without persistent disks (e.g. Cloud Run) lose conversation history on restart; that is acceptable only for a throwaway demo.

**Before any public URL** (risks to resolve):
- (a) There is no authentication (deferred), so a public URL exposes **paid LLM usage**. Add a shared access token or rate limit.
- (b) Open-Meteo's free tier is non-commercial (D12).
- (c) FEMA attribution must be visible (it already is in the UI).

## 8. When each piece is introduced

| Piece | When |
|---|---|
| All §9 files | M0, if approved (development prerequisites) |
| CI workflow (§9.9) | Optional; if chosen, at the end of M1 (it checks Linux compatibility early) |

Per D23, no time estimates are kept here.

## 9. Draft files (created only after approval)

### 9.1 `CLAUDE.md` (root, ~90 lines)

```markdown
# AI Weather Risk Analyst: working rules for Claude Code

Conversational analyst for logistics weather risk (MOVEO assignment). Python/FastAPI + Pydantic AI + SQLite
backend, React/TS/Vite/Tailwind/Recharts frontend. Local execution.

## Where things are (read on demand; do not copy content into other files)
- Current state & next actions: `STATE.md` (also injected at session start)
- Roadmap + acceptance criteria: `docs/implementation-plan.md` · Design (single source of truth): `docs/architecture.md`
- Decisions: `docs/decisions.md`, `docs/product-decisions.md` · History: `docs/progress-log.md`
- Phase 1 research (read-only evidence + golden values): `research/data-feasibility/`

## Non-negotiables (decisions not visible in code yet)
- Every number shown to users comes from `engine.py` via stored evidence. The LLM never produces numbers for
  tables/charts/cards; `AgentAnswer.components` reference evidence IDs only.
- FEMA statuses (D10): Not Applicable → 0 in the aggregate only and flagged; Insufficient Data never becomes 0.
  Open-Meteo nulls reduce coverage, never zero. FIPS are 5-char strings.
- Physical Asset Risk and Disruption Exposure are never merged into one score. Hazard frequencies are never summed.
- Do not use FEMA `_ALR_NPCTL`, `_RISKS`, `_RISKR`, `_EALR` or composite `ALR_VALB` to compare hubs.
- Only `agent.py` imports `pydantic_ai`; only `sources.py` makes outbound HTTP. Pinned deps; no new
  dependency without owner approval.
- `contracts.py` is frozen after M1: additive changes only, and update `docs/architecture.md` §5 in the same commit.
- No paid model calls, credential changes or `git push` without explicit owner approval in chat.
- Never modify `research/**/evidence/**` (raw evidence).

## Commands
- Setup: `python -m venv backend/.venv` → activate → `pip install -e "backend[dev]"`; `cd frontend && npm ci`
- All checks (run before every commit; show the output): `python scripts/check.py` (`--fast` = lint + unit)
- Backend: `uvicorn app.main:app --reload` (from `backend/`) · Frontend: `npm run dev` (from `frontend/`)
- Tests: `pytest -m "not live"` · live source checks only on request: `pytest -m live`
- Gemini compatibility check: `python -m app.cli compat-check` · Product evals: `python -m app.cli run-evals` (paid; owner approval)
- Scripted model (no API key): `MODEL_ID=function:scripted`

## Workflow
- Start with `/start-task <milestone-or-item>`; finish with `/finish-task`. `/clear` between unrelated tasks.
- Plan mode for multi-file or non-trivial tasks. Tests first for deterministic code (engine, metrics, periods, store, CSV).
- One branch per milestone/item (`m1-vertical-slice`); `main` stays green. Commit prefix = item ID.
- Parallel work only in separate worktrees (`claude --worktree <name>`); respect file ownership in
  `docs/dev-workflow.md` §4.
- If a requirement is ambiguous or conflicts with a decision, stop and ask; do not silently change decisions.

## Gotchas
- Windows dev machine: use Git Bash or PowerShell-safe commands; paths in config via env vars.
- `UsageLimits.request_limit` counts model responses incl. output repairs, not SDK retries (review §9.1).
- Gemini is the only provider (`google:gemini-4-hydrogen`, D22). Do not force `tool_choice`; let Pydantic AI pick the output mode.
  Set `max_retries` explicitly, because the Google SDK default is 0.
- ERA5 lags ~5 days; never treat recent nulls as zero. `TODAY_OVERRIDE` makes periods reproducible.
```

### 9.2 `.claude/rules/backend.md`

```markdown
---
paths: ["backend/**/*.py"]
---
- Pure, deterministic `engine.py`/`metrics.py`: no I/O, no store/agent imports; take a clock, never call now().
- SQL only in `store.py` (named functions, parameterised queries, no N+1; see docs/dev-workflow.md §6).
- Tool wrappers: validate → engine → store evidence → return compact Matrix. Raise `ModelRetry` with a
  corrective message for invalid requests; never guess hub IDs, coordinates or FIPS.
- New metric = registry entry + calc fn + golden unit test + (if user-facing) an eval case.
- Typed Pydantic models from `contracts.py` at every boundary; no ad-hoc dicts crossing modules.
```

### 9.3 `.claude/rules/frontend.md`

```markdown
---
paths: ["frontend/**/*.{ts,tsx}"]
---
- Types come only from the generated OpenAPI client (`src/api/`); regenerate after backend contract changes.
- Render numbers exactly as provided by `RunView` components; one shared number formatter (also used for CSV parity).
- Relative `/api` base URL only. No global state library; React state + fetch.
- Every async view has loading / partial / failed states.
```

### 9.4 `.claude/settings.json` (shared, committed)

```json
{
  "permissions": {
    "deny": [
      "Edit(/research/**/evidence/**)", "Write(/research/**/evidence/**)",
      "Read(/backend/.env)", "Edit(/backend/.env)", "Write(/backend/.env)",
      "Bash(git push --force*)", "Bash(git push -f*)"
    ],
    "ask": ["Bash(git push*)", "Bash(git merge*main*)"],
    "allow": [
      "Bash(python scripts/check.py*)", "Bash(pytest*)", "Bash(npm run *)",
      "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)"
    ]
  },
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command", "command": "cat STATE.md 2>/dev/null || true", "timeout": 5 } ] }
    ],
    "PostToolUse": [
      { "matcher": "Edit|Write",
        "hooks": [ { "type": "command", "command": "python .claude/hooks/format_file.py", "timeout": 20 } ] }
    ]
  }
}
```

- `deny` holds in every mode.
- `allow` rules in a committed file take effect after the folder-trust prompt.
- The exact path-glob grammar will be verified against the permissions docs when the file is created.

### 9.5 `.claude/hooks/format_file.py` (behaviour)

The hook:
1. Reads the hook JSON from stdin and takes `tool_input.file_path`.
2. For `*.py` under `backend/`: `ruff format` + `ruff check --fix` using the venv's Python, if present.
3. For `*.ts`/`*.tsx` under `frontend/`: `npx prettier --write`.
4. Is silent and always exits 0. It never blocks, and a missing formatter is skipped.

### 9.6 `.claude/skills/start-task/SKILL.md`

```markdown
---
name: start-task
description: Begin a roadmap milestone (M0–M9) or a sub-task of one with branch, acceptance criteria and plan.
argument-hint: "<item-id e.g. M1>"
---
1. Read `STATE.md` and the item's section in `docs/implementation-plan.md` (objective, dependencies, acceptance).
2. Confirm dependencies are done (STATE.md board). If not, stop and report.
3. `git switch -c <item-branch>` from up-to-date `main` (or switch if it exists).
4. If the item is multi-file or non-trivial: write a short plan (files, tests to write first, risks) and get owner confirmation.
5. Mark the item "in progress" in STATE.md (only this item's row) and append a "started" line to `docs/progress-log.md`.
```

### 9.7 `.claude/skills/finish-task/SKILL.md`

```markdown
---
name: finish-task
description: Close a task or milestone - verify, record state and history, commit. Use before ending any work session.
---
1. Run `python scripts/check.py`; show the summary output. Fix failures before continuing.
2. Walk the item's acceptance criteria; mark each met/not met with evidence (test name, command output).
3. Docs drift: if contracts, schema, tools or metrics changed, update `docs/architecture.md` in this commit.
   If a new decision was made, propose a D22+ entry for owner approval (do not self-approve).
4. Overwrite `STATE.md` (board status, active branches, next 3 actions, blockers, environment) - keep ≤ 60 lines.
5. Append to `docs/progress-log.md`:
   `## <date> <item> - <title>` · Done · How (key choices) · Evidence (tests/commands) · Deviations · Follow-ups · Commits.
6. Commit on the item branch with prefix `<item>:`. Do not push or merge to main without owner approval.
7. Suggest `/code-review` if this closes a milestone, then `/clear` before the next task.
```

### 9.8 `STATE.md` (root) template

```markdown
# STATE (updated <UTC timestamp> by <session>)
## Milestone board
| Item | Status | Branch | Notes |
|---|---|---|---|
| S0 dev setup | done/in progress/todo/blocked | | |
| M0 … M9 | | | |
## Active work (one row per parallel track)
## Next 3 actions
## Blockers / waiting on owner
## Environment
Model: <pending/selected> · Credentials: <configured?> · Cache warmed: <yes/no> · Pydantic AI 2.77.0
```

### 9.9 Supporting files

| File | Contents |
|---|---|
| `scripts/check.py` | Stdlib. Runs `ruff format --check`, `ruff check`, `pytest -m "not live" -q`, `npm run typecheck`, `npm run build` (`--fast`: ruff + unit tests only). Prints one summary line per step; non-zero exit on failure |
| `.githooks/pre-commit` | `python scripts/check.py --fast`. Enabled once with `git config core.hooksPath .githooks` (covers human and Claude commits alike) |
| `docs/progress-log.md` | Header + entry template |
| `.worktreeinclude` | `backend/.env` |
| `.github/workflows/check.yml` (optional) | `ubuntu-latest`, Python 3.11 + Node 22, `python scripts/check.py`. Proves Linux compatibility for later deployment |

## 10. Decisions requested

| ID | Proposal | Approval |
|---|---|---|
| C10 | `run_events.summary` column + the listed indexes | Recommended (folds into architecture §6) |
| C11 | `PRAGMA user_version` mini-migrations | Recommended |
| C12 | Deploy-ready conventions now (env config, relative `/api`, FastAPI serves the built frontend); Dockerfile only when deployment is approved | Recommended |
| S0 | Create the §9 files in M0 | **Owner approval** |
| CI | Optional GitHub Actions check workflow at the end of M1 | Owner choice |
| PRs | Optional PR per milestone for ChatGPT review via GitHub MCP | Owner choice (costs review latency) |
