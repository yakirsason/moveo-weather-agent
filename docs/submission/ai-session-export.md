# AI-session export: instructions for the owner

The brief makes this deliverable mandatory: *"The full session with the AI agent you worked with: the plan, and everything else relevant to your conversation with the agent."* Only the owner can produce it, because the records are on his machine and in his ChatGPT account. The rule from [implementation-plan.md](../implementation-plan.md) §8 is that session records are **exported unedited, never reconstructed or paraphrased**.

## 1. What to export

| # | Record | Why it is relevant |
|---|---|---|
| 1 | **Claude Code main session(s)**: planning (Phases 1–3) and implementation (M0–M9), including this orchestrating session | The plan, every instruction, decision request and approval, tool calls and results |
| 2 | **Claude Code subagent transcripts**: the milestone, worktree, review, QA and audit agents the main session started | Most implementation work happened in these agents |
| 3 | **ChatGPT design discussions**: the reviews behind D15–D30 and P1–P9, plus the later GitHub-based reviews | The design and product decisions were discussed there |
| 4 | *(Optional)* Claude Code project memory (`memory/*.md`) | Standing instructions that shaped the agent's behaviour (no time estimates, merge approval, model cost rules) |

The repository already contains the plan and its outcomes; link them from the index but don't duplicate them: [implementation-plan.md](../implementation-plan.md) (the plan), [decisions.md](../decisions.md) and [product-decisions.md](../product-decisions.md), [progress-log.md](../progress-log.md) (what was done and verified, per milestone), [CLAUDE.md](../../CLAUDE.md) and [dev-workflow.md](../dev-workflow.md) (how the agent was instructed), [audit/eval-audit-2026-12-02.md](../audit/eval-audit-2026-12-02.md).

## 2. Where the Claude Code records are

Claude Code stores every session as JSON Lines on the machine where it ran:

```text
%USERPROFILE%\.claude\projects\c--projects-moveo-weather-agent\     (Windows; ~/.claude/projects/... elsewhere)
  <session-id>.jsonl                 the main session: every message, tool call and tool result, in order
  <session-id>\subagents\agent-*.jsonl      one transcript per subagent
  <session-id>\subagents\agent-*.meta.json  the subagent's metadata
  <session-id>\tool-results\         large tool outputs that the transcript refers to
  memory\                            project memory (MEMORY.md and its notes)
```

At the time of writing there is one main session file (about 24 MB) with about 37 subagent transcripts (the session folder is about 69 MB). Sessions started from worktrees with `claude --worktree` may sit in their own project folder (`...--claude-worktrees-<name>`); check the `projects` folder for every folder whose name contains `moveo-weather-agent`.

## 3. How to export

Do this **at the very end**, after the last Claude Code session has finished, so the export is complete.

1. **Raw transcripts (complete, authoritative).** Copy the files listed in §2 unchanged into the repository:
   ```powershell
   # PowerShell, from the repository root
   $src = "$env:USERPROFILE\.claude\projects\c--projects-moveo-weather-agent"
   New-Item -ItemType Directory -Force docs\ai-session\claude-code | Out-Null
   Copy-Item "$src\*.jsonl" docs\ai-session\claude-code\
   Copy-Item "$src\*\subagents" docs\ai-session\claude-code\ -Recurse
   ```
   Decide whether to include `tool-results\` (large raw outputs; the transcript names them) and `memory\`; if so:
   ```powershell
   Copy-Item "$src\*\tool-results" docs\ai-session\claude-code\ -Recurse
   Copy-Item "$src\memory" docs\ai-session\claude-code\ -Recurse
   ```
   Repeat step 1 for any other project folder found in §2 (worktree sessions).
2. **Readable copy of the main conversation (optional, for reviewers).** In Claude Code, run `/export` in the session and save it as `docs/ai-session/claude-code/main-session.txt`. It is a plain-text rendering of the main thread only; the JSONL files stay the complete record.
3. **ChatGPT discussions.** Either create a share link for each relevant conversation (Share → Copy link) and list the links in the index, or export the account data (Settings → Data controls → Export data) and copy only the relevant conversations' files into `docs/ai-session/chatgpt/`, unedited.
4. **Write `docs/ai-session/INDEX.md`**: one row per file or link with its date, phase or milestone (Phase 1–3, M0–M9), a one-line description, and the related commits (from [progress-log.md](../progress-log.md) or `git log --oneline`).

   ```markdown
   | File / link | Date | Phase / milestone | What it covers | Related commits |
   |---|---|---|---|---|
   | claude-code/<session-id>.jsonl | 2026-12-02 | Phases 1–3, M0–M9 | Main orchestrating session | … |
   | claude-code/subagents/agent-<id>.jsonl | 2026-12-02 | M3 | Weather milestone agent | … |
   | <ChatGPT share link> | 2026-12-02 | Phase 3 | Architecture review (D22–D30) | … |
   ```

## 4. Expected layout

```text
docs/ai-session/
  INDEX.md                                  required: one row per file or link (date, phase/milestone, content, commits)
  claude-code/
    <session-id>.jsonl                      every main session, unchanged
    main-session.txt                        optional: /export of the main conversation (readable)
    subagents/
      agent-<id>.jsonl                      every subagent transcript, unchanged
      agent-<id>.meta.json
    tool-results/                           optional: large tool outputs referenced by the transcripts
    memory/                                 optional: project memory notes
  chatgpt/                                  either exported conversation files (unchanged) ...
    <conversation>.json | .html
                                            ... or no folder, with the share links listed in INDEX.md
```

If a file had to be compressed for size, it appears as `<name>.zip` in the same place, and `INDEX.md` says so.

## 5. Before committing

- **Secrets:** the transcripts should hold no keys (Claude never read `backend/.env`), but check anyway. `scripts/check.py` skips files over 2 MB, so scan the export directly:
  ```bash
  grep -rlE "AIza[0-9A-Za-z_-]{35}|sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|BEGIN (RSA |EC )?PRIVATE KEY" docs/ai-session/ || echo "no key patterns"
  ```
  If a key appears, revoke it at the provider first, then decide how to handle the file. Don't silently edit a transcript; note any redaction in `INDEX.md`.
- **Privacy:** transcripts contain local paths, your account name and anything pasted into the chat. Unedited export is the rule; decide whether that is acceptable before pushing to the public repository.
- **Size:** GitHub rejects files over 100 MB and warns above 50 MB. If a file is too large, zip it (`Compress-Archive`) and say so in the index; don't split or trim it.
- Commit with the prefix `M9:` and run `python scripts/check.py` before pushing.
