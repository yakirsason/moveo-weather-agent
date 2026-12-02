---
name: start-task
description: Begin a roadmap milestone (M0-M9) or a sub-task of one - checks dependencies, creates the branch, restates acceptance criteria, and records the start in STATE.md and the progress log.
argument-hint: "<milestone-id, e.g. M1>"
---
# Start a roadmap task

1. **Read** `STATE.md` and the milestone's section in `docs/implementation-plan.md`: objective, depends on, deliverables, acceptance.
2. **Check dependencies** on the STATE.md board. If one is not done, stop and report which, and why it blocks.
3. **Branch:** `git switch main && git pull --ff-only`, then `git switch -c <branch>` (or `git switch <branch>` if it exists). Branch name: `m<n>-<short-name>`, e.g. `m1-vertical-slice`. If running in a worktree, stay on that worktree's branch.
4. **Restate** the acceptance criteria as a checklist in the chat.
5. **Plan** if the work is multi-file or non-trivial: write a short plan (files to touch, tests to write first, risks, shared files from `docs/implementation-plan.md` §4) and get owner confirmation before coding.
6. **Record the start:**
   - set this milestone's row on the STATE.md board to `in progress` with its branch; edit only this row;
   - append `- <UTC date> <milestone> started on <branch>` under "Started" in `docs/progress-log.md`.
7. **Begin.** For deterministic code, start with tests.
