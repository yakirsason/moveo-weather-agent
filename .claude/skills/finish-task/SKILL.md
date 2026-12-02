---
name: finish-task
description: Close a task or milestone - run checks with visible output, verify acceptance criteria, check docs drift, update STATE.md and the progress log, and commit on the task branch. Use before ending any work session.
---
# Finish a task

1. **Checks:** run `python scripts/check.py` and show the summary output. Fix failures before continuing. Never claim a pass without output.
2. **Acceptance:** walk the milestone's acceptance criteria (`docs/implementation-plan.md`). Mark each one met or not met, with evidence (test name, command output, screenshot path).
3. **Docs drift:**
   - If contracts, the schema, tools or metrics changed, update the matching section of `docs/architecture.md` in this commit.
   - If a new decision was made, propose a D31+ entry for owner approval. Never self-approve.
4. **Overwrite `STATE.md`** (≤ 60 lines): board status, active branches/worktrees, next 3 actions, blockers / waiting on owner, environment. On a parallel branch, update only your own rows; the full update happens on `main` at merge.
5. **Append to `docs/progress-log.md`:**
   ```
   ## <UTC date> <milestone> - <title>
   - Done: ...
   - How: key implementation choices
   - Evidence: tests / commands / results
   - Deviations from plan: ... (or none)
   - Follow-ups / blockers: ...
   - Commits: <hashes, added after commit>
   ```
6. **Commit** on the milestone branch with the prefix `<milestone>:` (e.g. `M1: ...`). Do **not** push or merge to `main` without owner approval in chat.
7. **Wrap up:** if this closes a milestone, suggest `/code-review` before merging, then `/clear` before the next unrelated task.
