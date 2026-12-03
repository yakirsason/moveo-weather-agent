# Final submission checklist

What is ready, what the orchestrator fills in after the last fixes, and what only the owner can do. The requirement-by-requirement mapping is in [requirements-traceability.md](requirements-traceability.md). The draft message to Moveo is in [submission-message.md](submission-message.md).

**Deadline:** the brief asks for the deliverables "within 24 hours". The brief was saved on 2026-12-02 at 10:58 (+02:00), so the window ends on **2026-12-03 at 10:58 (+02:00)**.

## 1. Deliverables

| Deliverable (brief) | Where | State |
|---|---|---|
| Source code with instructions to run it | This repository; [README](../../README.md) "Run locally" | Ready |
| Runnable live in the follow-up interview | Live URL and local run; scripted no-key mode; [demo-script.md](../demo-script.md) | Ready; rehearsal by the owner |
| Deployed to a URL (preferred) | https://weather-risk-analyst-hr6l.onrender.com (access token) | Live; final deploy pending (§2) |
| Short design/architecture document: components, repository structure, data storage | [docs/design.md](../design.md); complete version [architecture.md](../architecture.md) | Ready |
| Small evaluation set and a way to run it | `backend/evals/`, `python -m app.cli run-evals`; [evaluation-summary.md](evaluation-summary.md) | Ready; final regression pending (§2) |
| **Full AI session: the plan and everything relevant (mandatory)** | `docs/ai-session/`; [ai-session-export.md](ai-session-export.md) | **Owner action (§3)**: not in the repository yet |

## 2. Orchestrator, after the last fixes (TODO(final) markers)

- [ ] Merge the parallel tracks (m12i UX, m12j alerts, m12k answers) and this documentation branch; `python scripts/check.py` and `npm run e2e` green on the final `main`.
- [ ] Fill in the final test counts: [README](../../README.md#tests) "Current counts" and [design.md](../design.md) §7.
- [ ] Run the final regression (`MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli run-evals --repeats 1`). Commit the report, fill in [evaluation-summary.md](evaluation-summary.md) §3, [eval-reports-index.md](eval-reports-index.md) (last row) and the README "Evaluations" bullet, and explain every failure.
- [ ] Deploy the final `main` to Render (manual deploy). Fill in the deploy id and commit in [deploy.md](../deploy.md) and the README "Live demo" comment.
- [ ] Post-deploy checks ([deploy.md](../deploy.md) §5): health shows `google:gemini-3.6-flash`, `api_key_configured: true`, `access: token_required`; `/` without the token returns 401; one real question completes.
- [ ] Verify the alerts webhook end to end on the live URL: `POST /api/alerts/check` without the token returns 401; with `Authorization: Bearer <token>` it returns 200 and an `AlertCheckResult`. Record the evidence in the README "Alerts" comment and [requirements-traceability.md](requirements-traceability.md) (bonus row).
- [ ] Update `STATE.md` and append the progress log.
- [ ] Search all docs for `TODO(final)`: none may remain.

## 3. Owner actions

- [ ] **AI-session export (mandatory).** Follow [ai-session-export.md](ai-session-export.md):
  1. Wait until the last Claude Code session has ended.
  2. Copy `%USERPROFILE%\.claude\projects\c--projects-moveo-weather-agent\4a6f10e5-…\` (the main `.jsonl`, the 53+ subagent transcripts and, optionally, `tool-results\` and `memory\`) into `docs/ai-session/claude-code/`, unedited.
  3. Add a `/export` text copy of the main conversation.
  4. Add the ChatGPT conversations (share links or the data export) behind D1–D30 and P1–P9, plus any other planning chats.
  5. Run the secrets and privacy search (step 5) **before** committing. The repository is public.
  6. Zip the main transcript (about 63 MB; GitHub warns above 50 MB and rejects files above 100 MB).
  7. Write `docs/ai-session/INDEX.md`.
- [ ] **Screenshots:** capture the list in the README "Screenshots" placeholder (or remove the section).
- [ ] **Decide on the open evaluation gaps:** E02 (the model compares the combined Flood index instead of each flood hazard) and E09 (a correct answer from one combined tool call fails the two-call rule). Accept and document them as they are, or ask for a fix.
- [ ] **Confirm the Google spending cap or budget alert** on the project the live key belongs to, because reviewers will make paid calls.
- [ ] **Access token:** send it to Moveo separately (not in the repository or the e-mail body if avoidable); rotate it after the review.
- [ ] **Rehearse the demo** ([demo-script.md](../demo-script.md)) on the live URL with the final deploy. If you show a network alert, restore any hub you archive afterwards.
- [ ] **Final approval:** review the final `main` (README, design, traceability, evaluation results), then merge or push (the orchestrator has standing approval to merge and push after review and green checks).
- [ ] **Send the submission** ([submission-message.md](submission-message.md)) within the 24-hour window.

## 4. Repository hygiene (checked 2026-12-03)

- [x] Secrets scan of the tracked tree and of all 146 commits in history: no Google, Anthropic, Render, GitHub or AWS keys, private keys or token values; `backend/.env` was never committed (only `.env.example`). `python scripts/check.py` runs its own secrets scan.
- [x] No personal contact data in tracked files. The only e-mail addresses are the public `info@open-meteo.com` and `FEMA-NRI@fema.dhs.gov` in research evidence. The git commit metadata carries the author's name and e-mail address (normal for git; visible on GitHub).
- [x] Evaluation reports contain local Windows paths (the Windows user folder, temp and database paths). They are not secret, and they are kept unchanged as evidence.
- [x] `.gitignore` covers `.env`, `.env.*` (except `.env.example`), virtual environments, `node_modules`, `frontend/dist`, databases (`*.db`, `backend/data/`), caches, Playwright output, `.claude/settings.local.json` and `.claude/worktrees/`.
- [x] No stray temporary files are tracked (no screenshots, scratch files or temp configs).
