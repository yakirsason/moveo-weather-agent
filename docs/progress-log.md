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
- 2026-12-02 M1 started on `m1-vertical-slice`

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

## 2026-12-02 Wave 1 - Eval content merged (agent B) + owner-review findings
- **Done:**
  - Agent B's branch `m8-eval-content` (`a4d106b`, `0adff02`) was fast-forwarded into `main`. It adds `backend/evals/product_cases.json` (16 cases), `backend/evals/goldens.py` (stdlib, recomputes every golden from research) and `backend/tests/test_eval_goldens.py` (157 tests).
  - Owner-review findings applied:
    - (1) E01 order now depends on the metric the agent chooses (building-loss index, WNTW or CWAV frequency, snow days), per D8/D9.
    - (3) `scripts/check.py` treats a missing environment (venv or node_modules) as FAIL, and never prints "All checks passed" when a step was skipped; full mode with a skip exits 1.
    - (4) Exact narrative-number matching rules in the eval (no substring matches), with near-miss tests (20 vs 2, 1130 vs 113, 290 vs 29).
  - `implementation-plan.md` §5.2 updated (JSON file, E01 metric dependence, E04 flood share, E15 exclusions).
  - Standing merge and push approval recorded in `CLAUDE.md` and `STATE.md`.
- **How:** reviewed the branch diff (only owned paths: `backend/evals/*`, `backend/tests/test_eval_goldens.py`); stdlib-only check; E01 spec inspected; fast-forward merge; full `check.py` on `main`.
- **Evidence:**
  - `python scripts/check.py` on `main`: 6/6 PASS, 0 skipped; pytest 183 passed, 2 skipped.
  - The new FAIL rule was demonstrated in the eval worktree without `node_modules` (exit 1, "checks did not run").
- **Deviations / findings:**
  - Research data vs the plan: Houston and Miami are also excluded in E15; inland flooding is Dallas's largest share (E04).
  - The eval goldens test guards the plan table: it caught a column separator I accidentally dropped while editing §5.2, which was fixed.
  - Automatic agent worktree isolation refuses to start on this machine (path case `c:` vs `C:`), so worktrees are created manually with `git worktree add .claude/worktrees/<name>` (git-ignored).
  - The PostToolUse format hook skips worktree files, so agents run the formatters themselves.
- **Follow-ups:**
  - Findings (2) configurable matrix limits, (5) FEMA cache-completeness and (6) `sources/` package layout were sent to agent A (M1).
  - (5) The weather-cache completeness rule goes into the M3 brief.
  - (7) README and `architecture.md` refresh after the M1 merge.
- **Commits:** `a4d106b`, `0adff02` (agent B); orchestration commit on `main`.

## 2026-12-02 M1 - Vertical slice (FEMA ranking end to end)
- **Done:**
  - "Which distribution hubs are most at risk?" → Gemini calls `rank_hubs` → live FEMA NRI → deterministic ranking → stored evidence E1 → rendered table with sources, limitations and analysis steps.
  - Backend: typed contracts (Matrix D24, AgentAnswer, RunView, API), Hub Registry (8 hubs), Metric Registry, pure engine, SQLite store (C2 + C10 + C11), `app/sources/` package (shared HTTP client + FEMA), production agent (tools, dynamic instructions, output validator, Hooks trace, limits), presentation, API endpoints, `export-openapi` CLI.
  - Frontend: generated OpenAPI types (`npm run gen:api`), ChatView, AnswerView, DataTable, safe Markdown subset (no new runtime dependency).
- **How:**
  - tool wrappers validate → reuse identical evidence (request key) → fetch → engine → immutable evidence; the model receives a compact, row-capped matrix;
  - the output validator accepts only evidence ids of the current conversation and checks component columns and hubs; rejections are traced;
  - FEMA cache stores only complete, validated responses; partial responses yield `unavailable`/excluded rows;
  - result size bounds are configurable (`MAX_MATRIX_HUBS`, `MAX_METRIC_COLUMNS`, `MODEL_ROWS_CAP`); nothing assumes 8 hubs.
- **Evidence:**
  - `python scripts/check.py`: 6/6 PASS (104 backend tests offline, 1 skip for the future `periods.py`);
  - `pytest -m live tests/test_live_fema.py`: PASS (live FEMA ranking = golden);
  - live API run on port 8001: ranking Houston 0.1895 > Miami 0.1637 > St. Louis 0.1419 > Denver 0.1355 > Dallas 0.1226 > Chicago 0.1219 > Minneapolis 0.0894 > Detroit 0.0749 %/yr; follow-up "top 3" reused E1 with no tool call; 3 Gemini calls in total, ≈$0.030.
- **Deviations from plan:**
  - `openapi-typescript@7.13.0` is run through a pinned `npx` command with `typescript@5.9.3` instead of a devDependency: its peer range is TypeScript 5 and the project uses TypeScript 7, which has no JavaScript compiler API;
  - `sources/http.py` retries are bounded by attempts and the run deadline, not yet by `ctx.remaining_time()` (M5);
  - the `output_validate_error` hook does not fire for output-validator retries, so the validator records `output_repair` events itself.
- **Follow-ups / blockers:** orchestrator review and merge; wave 2 (M2, M3, M6, M7).
- **Commits:** the `M1:` commit on `m1-vertical-slice`.

## 2026-12-02 Wave 1 - M1 merged (agent A) + integration
- **Done:**
  - `m1-vertical-slice` (`40a2cb5`) reviewed and integrated: `main` was merged into the branch (`07c75ee`) and `main` fast-forwarded to it.
  - `architecture.md` fixes: eval file name; matrix limits are configurable; weather cache completeness rule (finding 5: a chunk is permanent only if complete and older than today − 7 days); a column separator dropped by an earlier edit was restored.
  - README status refreshed (finding 7). STATE updated for wave 2.
- **Review:**
  - Scope: only owned paths plus STATE, progress log, `architecture.md` §3 and `.env.example`.
  - `dict[str, Any]` appears only inside module boundaries (model payloads, raw FEMA JSON before typed normalisation).
  - Conflicts: only `docs/progress-log.md` (both entries kept).
- **Evidence:** strict full `scripts/check.py` on the merged code: 6/6 PASS, 0 skipped, pytest 261 passed, 1 skipped (`periods.py` not yet present), 1 deselected (live). `pytest -m live -k fema`: PASS.
- **Agent A findings carried forward:**
  - (a) `openapi-typescript` 7.13 can't install against TS 7, so `gen:api` uses a pinned `npx -p openapi-typescript@7.13.0 -p typescript@5.9.3`. No new dependency; generated types are committed and drift is caught by `test_openapi_sync`. Accepted by the orchestrator.
  - (b) The `output_validate_error` hook does not fire on a validator `ModelRetry`, so the validator records `output_repair` events itself.
  - (c) FEMA retries are not yet bounded by `ctx.remaining_time()`; this goes to M5.
- **Commits:** `40a2cb5`, `07c75ee` and the orchestration commit on `main`.

## 2026-12-02 M2 - FEMA analytics, filters and top-N (agent, worktree `m2-fema-analytics`)
- **Done:**
  - Metric Registry: `building_expected_annual_loss` (hazard, category or all 10; USD/yr), `building_exposure` (hazard only; USD), `hazard_frequency` (hazard only; column unit and label carry the v1.20 unit and record period). D10 statuses kept per cell; "No Expected Annual Losses" stays a real 0; a category for a per-hazard-only metric is rejected (no cross-hazard frequency sums); FEMA metrics reject a period (hook for M3's `MetricRequest.period`).
  - Engine: one metric dispatch (`cell_for`, by registry source) over `SourceData`; numeric filters with `excluded` reasons (`'<value> <metric> [(<hazard>)], not <op> <threshold>'`, missing values named by status, never 0); `build_comparison` (`highest`, `dominant`); `build_hub_breakdown` (10 hazard rows; index, `index_rank`, `hazard_ranks` among all active hubs, shares, category totals).
  - Tools: `get_metrics`, `compare_hubs` (1-6 metrics; `group_by` rejected for FEMA metrics), `analyze_hub`; `rank_hubs` gains filters (region, limit and order already existed). Rejections are `tool_call`/`rejected` events plus a corrective `ModelRetry`. Request keys now keep the filters (`hub_revisions` is a separate key field).
  - Instructions: premise checks, recommendations per architecture §4.4, dimension choice, release-based FEMA, no composite scores.
  - Owner QA findings (coordinator, 2026-12-02): QA-01 instructions separate normalised rates, county EAL/exposure dollars and the company's own exposure (never inferred); QA-02 limitation codes follow the metrics and statuses actually used (aggregate-only codes only on aggregates; new `NOT_APPLICABLE_HAZARD`; N/A is never `INCOMPLETE_DATA` and its exclusion reason says "not missing data"); QA-03 adaptive answer length.
  - Contracts (additive): `MetricFilter`, `HubSelector.filters`, `RankAmongHubs`, filled `ComparisonContext` / `HubBreakdownContext`, `RankingContext.filters`, `MetricInfo`, limitation codes `COUNTY_DOLLAR_SCALE`, `FREQUENCY_BASIS_DIFFERS`, `NOT_APPLICABLE_HAZARD`. `architecture.md` §5.2/§5.3 updated; OpenAPI + `schema.d.ts` regenerated.
- **Evidence:**
  - `python scripts/check.py`: 6/6 PASS, pytest 321 passed, 1 skipped (`periods.py`), 1 deselected (live).
  - Golden tests (`tests/test_fema_analytics.py`): every FEMA metric x hub x hazard/category equals the research values (rel 1e-9); E01 Midwest winter Detroit > St. Louis > Chicago > Minneapolis plus the WNTW/CWAV frequency orders; E02 Miami vs Houston values; E04 Dallas rank 5 of 8, TRND 1, HAIL 2, IFLD 59%; FEMA-threshold filters cross-checked with `evals/goldens.apply_filters`; limitation codes per metric.
  - Agent tests (`tests/test_agent_fema.py`, `FunctionModel` through the API): the three new tools, filters/limit/order, filter-aware reuse, corrective retries for 5 invalid-argument cases (the model sees the correction and recovers), schema-level `op` error.
  - `pytest -m live tests/test_live_fema.py`: PASS.
  - Live Gemini smoke (2 questions, 4 model requests, $0.136 total): Miami vs Houston comparison values equal E02; Dallas answer set `premise_check` with rank 5 of 8 and tornado #1.
- **Deviations from plan:** the live smoke cost $0.136, above the ~$0.10 guidance (within the 6-call cap). The Dallas answer stated frequency positions it derived from a comparison table; the instructions now allow ranks only from tool output (not re-verified live).
- **Follow-ups / blockers:**
  - M3: add weather inputs to `engine.SourceData`, a source branch in `engine.cell_for` / `dataset_version`, a weather branch in `agent._load_source_data`, and replace the `_check_group_by` placeholder; E15 then works through `HubSelector.filters`.
  - M6: `presentation.resolve_table` does not show `Row.hazard`, so a `hub_breakdown` rendered as a table has no hazard labels; the breakdown component should use `HubBreakdownContext`.
- **Commits:** the `M2:` commit on `m2-fema-analytics`.
