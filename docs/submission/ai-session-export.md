# AI-session export: instructions for the owner

## 1. What the brief requires

The brief lists this deliverable as **mandatory**: "The full session with the AI agent you worked with: the plan, and everything else relevant to your conversation with the agent." It names no file format. It asks for **completeness**: the plan and the conversation, not a summary.

Two consequences:
- **Export, don't summarise.** Session records are exported unedited, never reconstructed or paraphrased ([implementation-plan.md](../implementation-plan.md) §8). A readable rendering may sit beside the raw files, but it does not replace them.
- **Include the planning.** Phases 1–3 (data feasibility, architecture, roadmap) are the plan. The implementation sessions (M0–M12, plus this submission work) are "everything else relevant".

Only the owner can produce the export: the records are on his machine and in his own accounts. Claude does not copy transcripts into the repository, because they may contain private data that the owner must review first.

## 2. What exists

### Claude Code (this machine)

Claude Code stores each session as JSON Lines under `%USERPROFILE%\.claude\projects\`. For this project there is **one project folder**, `c--projects-moveo-weather-agent` (no separate worktree folders exist; worktree and milestone agents ran as subagents of the main session).

As of 2026-12-03 03:57 (+02:00):

```text
%USERPROFILE%\.claude\projects\c--projects-moveo-weather-agent\
  4a6f10e5-f27d-4398-8e9d-57631cbaa83f.jsonl     main session, started 2026-12-02 11:36: Phases 1–3 planning,
                                                 M0–M12 orchestration, every owner instruction and approval
                                                 (about 63 MB and still growing)
  4a6f10e5-f27d-4398-8e9d-57631cbaa83f\
    subagents\agent-*.jsonl                      53 subagent transcripts: milestone/worktree agents, reviews,
    subagents\agent-*.meta.json                  QA, the evaluation audit, this submission agent (about 135 MB
                                                 in total; the largest file is about 28 MB)
    tool-results\                                large tool outputs that the transcripts refer to (about 2 MB)
  memory\                                        project memory: MEMORY.md and 7 notes (standing instructions)
```

Check again at export time: the main file and the subagent count grow until the last session ends.

### Other AI conversations named in the project records

- **ChatGPT:** the decision record says the owner and ChatGPT reviewed the Phase 1 report (D1–D14), the agent design (D15–D21), the Phase 3 architecture (D22–D30) and the product decisions (P1–P9). The project memory also notes later reviews through GitHub. These conversations are in the owner's ChatGPT account.
- **claude.ai or any other assistant:** none is named in the repository. If the owner used one for planning, it belongs in the export too.

### Already in the repository (link, don't duplicate)

- [implementation-plan.md](../implementation-plan.md): the plan.
- [decisions.md](../decisions.md) and [product-decisions.md](../product-decisions.md): every decision and its approval.
- [progress-log.md](../progress-log.md): what was done and verified, per milestone.
- [CLAUDE.md](../../CLAUDE.md), [dev-workflow.md](../dev-workflow.md) and `.claude/`: how the agent was instructed.
- [audit/eval-audit-2026-12-02.md](../audit/eval-audit-2026-12-02.md): the evaluation audit.

## 3. Export steps

Do this **after the last Claude Code session has finished**, so the export is complete.

### Step 1: Claude Code raw transcripts (complete and authoritative)

In PowerShell, from the repository root:

```powershell
$src = "$env:USERPROFILE\.claude\projects\c--projects-moveo-weather-agent"
$dst = "docs\ai-session\claude-code"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item "$src\*.jsonl" $dst
Copy-Item "$src\4a6f10e5-f27d-4398-8e9d-57631cbaa83f\subagents" "$dst\subagents" -Recurse
Copy-Item "$src\4a6f10e5-f27d-4398-8e9d-57631cbaa83f\tool-results" "$dst\tool-results" -Recurse   # optional
Copy-Item "$src\memory" "$dst\memory" -Recurse                                                      # optional
```

**Size.** GitHub rejects files over 100 MB and warns above 50 MB, and the main transcript is already about 63 MB. Compress it, and optionally the subagent folder, instead of trimming:

```powershell
Compress-Archive "$dst\4a6f10e5-f27d-4398-8e9d-57631cbaa83f.jsonl" "$dst\main-session.zip"
Remove-Item "$dst\4a6f10e5-f27d-4398-8e9d-57631cbaa83f.jsonl"
Compress-Archive "$dst\subagents" "$dst\subagents.zip"; Remove-Item "$dst\subagents" -Recurse     # optional
```

If an archive is still over 100 MB, share it as a release asset or a cloud-drive link instead, and list the link in `INDEX.md`.

### Step 2: a readable copy of the main conversation (recommended for reviewers)

In the main Claude Code session, run `/export` and save it as `docs/ai-session/claude-code/main-session.txt`. It is a plain-text rendering of the main thread only; the JSONL files stay the complete record.

### Step 3: ChatGPT (and any other assistant)

Choose one:
- **Share links:** in each relevant conversation, Share → Copy link, and list the links in `INDEX.md`. This is easiest; check that each link opens while signed out.
- **Data export:** Settings → Data controls → Export data. Copy only the relevant conversations' files into `docs/ai-session/chatgpt/`, unedited.

For claude.ai, use Settings → Privacy → Export data, or a share link per conversation, in the same way.

### Step 4: write `docs/ai-session/INDEX.md`

Add one row per file or link:

```markdown
| File / link | Date | Phase / milestone | What it covers | Related commits |
|---|---|---|---|---|
| claude-code/main-session.zip | 2026-12-02..03 | Phases 1–3, M0–M12, M9 | Main orchestrating session (planning and implementation) | all |
| claude-code/main-session.txt | 2026-12-03 | same | Readable /export of the main thread | — |
| claude-code/subagents/ (or .zip) | 2026-12-02..03 | M1–M12 | One transcript per milestone, review, QA and audit agent | see progress-log.md |
| <ChatGPT share link> | 2026-12-02 | Phase 1–3 | Reviews behind D1–D30 and P1–P9 | — |
```

Say in the index that the files are unedited, and note any redaction (step 5).

### Step 5: secrets and privacy review (before committing)

The repository is public. Search the export for secrets and private data **before** `git add`:

```powershell
# key and token patterns
$files = Get-ChildItem docs\ai-session -Recurse -File
$files | Select-String -Pattern 'AIza[0-9A-Za-z_-]{30,}','sk-ant-[A-Za-z0-9_-]{20,}','rnd_[A-Za-z0-9]{20,}','ghp_[A-Za-z0-9]{30,}','BEGIN [A-Z ]*PRIVATE KEY' -List
# your actual secret values: type them only in this local command, never in a file
$files | Select-String -SimpleMatch -Pattern '<your ACCESS_TOKEN>','<your GOOGLE_API_KEY>' -List
# personal data: e-mail addresses and international phone numbers (review the matches; ids can look like numbers)
$files | Select-String -Pattern '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}','\+\d{1,3}[ -]?\d[\d -]{7,}\d' -List
```

`Select-String` cannot search inside the zip files: run it before compressing (step 1), or search the extracted copy.

- **If a key or the access token appears:** revoke or rotate it at the provider first (Google AI Studio, Render → Environment), then decide whether to redact. Mark any redaction as `[REDACTED: reason]` and note it in `INDEX.md`. Never edit a transcript silently.
- **What the transcripts are known to contain:** local Windows paths (with the Windows account name), the git author name and e-mail address (from `git log` output), and everything typed or pasted into the chat. Claude never read `backend/.env`, and the access token was entered by the owner in Render, but verify with the commands above.
- `python scripts/check.py` skips files over 2 MB in its secrets scan, so the search above is the real check for the transcripts.

### Step 6: commit

Commit with the prefix `M9:`, run `python scripts/check.py`, then push (owner).

## 4. Expected layout

```text
docs/ai-session/
  INDEX.md                         required: one row per file or link (date, phase/milestone, content, commits)
  claude-code/
    main-session.zip               the main JSONL session, unchanged (zipped for size)
    main-session.txt               /export of the main conversation (readable)
    subagents/ or subagents.zip    every subagent transcript (+ .meta.json), unchanged
    tool-results/                  optional: large tool outputs referenced by the transcripts
    memory/                        optional: project memory notes
  chatgpt/                         exported conversation files (unchanged), or no folder and share links in INDEX.md
```
