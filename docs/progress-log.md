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
