# Progress log (append-only)

One entry per completed task or milestone, written by `/finish-task`. Never edit past entries; add corrections as new entries.

**Entry template:**

```
## <UTC date> <milestone> - <title>
- Done: ...
- How: key implementation choices
- Evidence: tests / commands / results
- Deviations from plan: ... (or none)
- Follow-ups / blockers: ...
- Commits: <hashes>
```

## Started
- 2026-12-02 S0 dev workflow setup started on `planning/phase-2-3`
- 2026-12-02 M0 started on `m0-environment`

---

## 2026-12-02 Phases 1–3 - Research and planning
- **Done:**
  - Phase 1 data feasibility (FEMA NRI v1.20, Open-Meteo ERA5, Census) and its closeout;
  - Phase 2 architecture review (Pydantic AI v2.77.0);
  - Phase 3 consolidation with P1–P9 and the Phase 3 review decisions D22–D30.
- **How:**
  - live API evidence with reproducible stdlib scripts;
  - source-level verification of Pydantic AI behaviour;
  - a time-boxed geocoding feasibility check for hub onboarding.
- **Evidence:**
  - `research/data-feasibility/findings.md` (12/12 gates PASS);
  - `docs/architecture-review.md` §2 and §9;
  - `research/hub-onboarding-feasibility/`.
- **Deviations from plan:** the three-model Mini Evaluation was cancelled; Gemini is the sole provider (D22).
- **Follow-ups / blockers:** owner authorisation for implementation; schema confirmation (C2 + C10 + C11).
- **Commits:** `f36de04`, `3a203d6`, `918f2b3` (main); `0d8f8a8` (planning/phase-2-3).

## 2026-12-02 S0 - Development workflow setup
- **Done:**
  - `CLAUDE.md`;
  - `.claude/rules/{backend,frontend}.md`;
  - skills `start-task` and `finish-task`;
  - `.claude/settings.json` (deny/ask permission rules, `SessionStart` STATE injection, `PostToolUse` format hook);
  - `STATE.md`, this log;
  - `scripts/check.py`, `.githooks/pre-commit`, `.worktreeinclude`, `.gitignore` fixes.
- **How:** following [dev-workflow.md](dev-workflow.md) §9, adapted to D22–D30 (Gemini only, no estimates). No permission `allow` rules were added; the owner can add them through `/permissions`.
- **Evidence:**
  - `settings.json` parsed and structure printed (2 hook events; 6 deny rules, 2 ask rules).
  - `SessionStart` command pipe-test printed `STATE.md`, exit 0.
  - Format hook pipe-tests with an absolute path, a relative path and garbage input all exit 0 (silent no-op until ruff/prettier exist).
  - `python scripts/check.py` (full and `--fast`): secrets PASS, backend and frontend SKIP (not yet created).
  - A planted fake `AIza…` key was caught in both modes (exit 1), then removed.
  - `git check-ignore`: `backend/.env` and `backend/data/` are ignored; `backend/.env.example` is not.
  - `core.hooksPath=.githooks` is set and the pre-commit hook exits 0.
  - **Not yet proven:** that the hooks fire inside Claude Code. The settings watcher only picks up `.claude/` after a restart or after opening `/hooks`.
- **Deviations from plan:** `Write(...)` deny rules were dropped, because file-path permission rules use `Edit(path)` for all file-writing tools.
- **Follow-ups / blockers:** hooks become active after a Claude Code restart, or after opening `/hooks` once.
- **Commits:** S0 setup commit on `planning/phase-2-3`, fast-forwarded into `main` together with the planning commit `0d8f8a8` (see `git log`).

## 2026-12-02 M0 (part 1) - Environment and skeletons
- **Done:**
  - **Backend:** `backend/pyproject.toml` (pinned `pydantic-ai-slim[google]==2.77.0`, fastapi 0.165.0, uvicorn 0.55.0, httpx 0.29.0; dev pytest 9.2.0, ruff 0.17.6); `app/config.py` (env + `backend/.env`, `SecretStr` key, redaction, all limits configurable); `app/contracts.py` (`HealthResponse`); `app/main.py` (`/api/health`); `app/agent.py` (Gemini model builder, explicit `max_retries`, thinking level, compat-check with fixture tools); `app/cli.py` (`compat-check`); `.env.example`.
  - **Tests:** import boundaries, config and redaction, health, offline compat harness via `FunctionModel`; network guard plus `ALLOW_MODEL_REQUESTS=False`.
  - **Frontend:** create-vite 9.4 react-ts (React 19, Vite 8, TS 7) + Tailwind 4.3.5 + Prettier 3.10.1, `/api` proxy, health page.
- **How:**
  - Pydantic AI's Google provider reads `GOOGLE_API_KEY` (legacy `GEMINI_API_KEY`); we pass the key explicitly from settings.
  - Gemini thinking levels (google-genai): MINIMAL / LOW / MEDIUM / HIGH.
  - Compat scenarios: tool call + structured output, parallel calls, sequential dependency, two-turn follow-up.
- **Evidence:**
  - `python scripts/check.py`: secrets, ruff format, ruff check, pytest (26 passed, 2 skipped), npm typecheck and build all PASS.
  - Running backend: `/api/health` → `{"status":"ok",...,"api_key_configured":false}`.
  - Through the Vite proxy (`http://localhost:5173/api/health`): same response.
  - PostToolUse format hook fired on edits (ruff and prettier).
- **Deviations / findings:**
  - (1) The format hook's `ruff check --fix` deleted an import added one edit before its first use. Fixed with `unfixable = ["F401"]`.
  - (2) `check.py` crashed on the cp1255 Windows code page. Fixed with explicit UTF-8 decoding and replace-on-print.
  - (3) Vite listens on `::1`; test with `localhost`.
  - (4) The context tool parameter must be typed `RunContext[...]`; caught by tests.
  - Gotchas added to `CLAUDE.md`.
- **Follow-ups / blockers:** the owner inserts the Gemini key → live compat-check → close M0.
- **Commits:** see `git log` on `m0-environment`.

## 2026-12-02 M0 (part 2) - Gemini live compatibility check; M0 closed
- **Done:** `python -m app.cli compat-check` against the live Gemini API, after the owner inserted the key into `backend/.env`. The Pydantic AI startup banner is suppressed (`PYDANTIC_AI_NO_BANNER`). `architecture.md` §5.1 health row aligned with the real contract; D22 annotated with the verification.
- **How:** product configuration (`build_model`, explicit `max_retries=2`, thinking level = model default), deterministic fixture tools, 4 scenarios, `UsageLimits(request_limit=10, tool_calls_limit=24)`, `timeout=90`.
- **Evidence** (`backend/reports/compat-20261202T115243Z.json`):

  | Scenario | Result | Latency | Requests |
  |---|---|---|---|
  | Tool call + structured output | PASS | 5.5 s | 2 |
  | Parallel calls (Denver + Minneapolis in one response) | PASS | 4.4 s | 2 |
  | Sequential dependency (`rank_hubs(limit=1)` → `snowfall_days(houston)`) | PASS | 5.6 s | 3 |
  | Two-turn follow-up (turn 2 answered from history, no new tool call) | PASS | 7.0 s | 3 |

  - Model metadata: `models/gemini-4-hydrogen`, input 1,048,576 / output 65,536 tokens.
  - Output mode: tool output in every scenario; no output repairs needed.
  - Total cost $0.0206. No secret pattern in the report.
  - `python scripts/check.py`: all 6 steps PASS.
- **M0 acceptance:**
  - check script green on the skeleton: met;
  - no secrets in git (`backend/.env` ignored): met;
  - compat report saved with the exact model ID and settings, and shown to the owner: met.
- **Deviations from plan:** none.
- **Follow-ups / blockers:**
  - Owner approval to push and merge `m0-environment`.
  - M1 must verify that the `Hooks` capability does not force streaming.
- **Commits:** `01b601f` (M0 part 1) and the M0 closing commit on `m0-environment`.

