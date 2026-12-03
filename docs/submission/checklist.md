# Final submission checklist

What is ready, what the orchestrator fills in after the last fixes, and what only the owner can do. The requirement-by-requirement mapping is in [requirements-traceability.md](requirements-traceability.md). The draft message to Moveo is in [submission-message.md](submission-message.md).

**Deadline:** the brief asks for the deliverables "within 24 hours". The brief was saved on 2026-12-02 at 10:58 (+02:00), so the window ends on **2026-12-03 at 10:58 (+02:00)**.

## 1. Deliverables

| Deliverable (brief) | Where | State |
|---|---|---|
| Source code with instructions to run it | This repository; [README](../../README.md) "Run locally" | Ready |
| Runnable live in the follow-up interview | Live URL and local run; scripted no-key mode; [demo-script.md](../demo-script.md) | Ready; rehearsal by the owner |
| Deployed to a URL (preferred) | https://weather-risk-analyst-hr6l.onrender.com (access token) | Live: final deploy `dep-dc8dm36c6qcc73emb6tg` at `87b9042`, verified |
| Short design/architecture document: components, repository structure, data storage | [docs/design.md](../design.md); complete version [architecture.md](../architecture.md) | Ready |
| Small evaluation set and a way to run it | `backend/evals/`, `python -m app.cli run-evals`; [evaluation-summary.md](evaluation-summary.md) | Ready: final regression 14/16 (`20261203T022136Z`), accepted by the owner |
| **Full AI session: the plan and everything relevant (mandatory)** | `docs/ai-session/`; [ai-session-export.md](ai-session-export.md) | **Owner action (§3)**: not in the repository yet |

## 2. Orchestrator, after the last fixes (done 2026-12-03)

- [x] Merged the parallel tracks (D81 UI fixes, D82 alerts, D83 answers) and the documentation branch; `python scripts/check.py` green (pytest 1,044, npm test 111) and E2E 43/43 on the final commit `87b9042`.
- [x] Final test counts in the README "Current counts" and design.md §7.
- [x] Final regression `evals-20261203T022136Z-gemini-3.6-flash-LOW`: 14/16, $0.2472, median 11.0 s; evaluation-summary.md §3, eval-reports-index.md and the README filled in; both failures explained.
- [x] Docker image smoke-tested; final deploy `dep-dc8dm36c6qcc73emb6tg` at `87b9042`; deploy.md and the README updated.
- [x] Post-deploy checks: health, 401 without the token, bundle identical to the local build, one real question, data survived the restart.
- [x] Alerts webhook verified on the live URL (401 without or with a wrong token; 200 with an `AlertCheckResult` when authenticated).
- [x] Hosted Memphis hub relocated to Memphis, TN (Shelby County, FIPS 47157, South); rankings re-checked.
- [x] README screenshots (4, from the live final build).
- [x] No `TODO(final)` markers remain.

## 3. Owner actions

- [ ] **AI-session export (mandatory).** Follow [ai-session-export.md](ai-session-export.md):
  1. Wait until the last Claude Code session has ended.
  2. Copy `%USERPROFILE%\.claude\projects\c--projects-moveo-weather-agent\4a6f10e5-…\` (the main `.jsonl`, the 53+ subagent transcripts and, optionally, `tool-results\` and `memory\`) into `docs/ai-session/claude-code/`, unedited.
  3. Add a `/export` text copy of the main conversation.
  4. Add the ChatGPT conversations (share links or the data export) behind D1–D30 and P1–P9, plus any other planning chats.
  5. Run the secrets and privacy search (step 5) **before** committing. The repository is public.
  6. Zip the main transcript (about 63 MB; GitHub warns above 50 MB and rejects files above 100 MB).
  7. Write `docs/ai-session/INDEX.md`.
- [x] **Evaluation gaps decided (2026-12-03):** the owner accepted the final 14/16 regression; E02 and E07 are documented in [evaluation-summary.md](evaluation-summary.md) §3, with no change to rules or prompts.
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
- [x] No stray temporary files are tracked (no scratch files or temp configs); the only images are the four README screenshots in `docs/screenshots/`.
