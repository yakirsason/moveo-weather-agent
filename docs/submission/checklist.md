# Submission checklist

Every item of the assignment brief ("Weather Risk Intelligence Agent"), where it is satisfied, and its status. Status values: **Done** (implemented and verified), **Placeholder** (structure ready, final content pending), **Owner action**, **Not in scope** (decided, with the decision ID).

## Example questions

| Brief | Where | Verified by | Status |
|---|---|---|---|
| Which hubs in the Midwest are most exposed to winter disruption? | `rank_hubs` with region Midwest; Winter building-loss index, winter hazard frequencies or ERA5 weather metrics, depending on the dimension asked | Eval E01, E09; engine golden test (Detroit > St. Louis > Chicago > Minneapolis on the Winter index) | Done |
| Compare Miami and Houston in terms of hurricane and flood exposure. | `compare_hubs` with per-hazard building-loss rates (hurricane, inland flooding, coastal flooding) | Eval E02; golden values from `research/data-feasibility/results/miami_vs_houston.json` | Done |
| What percentage of days in Denver last year had snowfall? | `snowfall_percentage` over ERA5, period resolved by the clock (2025 on 2026-12-02): 9.32 %, coverage 100 % | Eval E03, E06, E14; engine/period tests | Done |
| Why is the Dallas hub's weather disruption risk high? | `analyze_hub` breakdown (hazard shares, ranks among hubs) plus a premise check (Dallas is 5th of 8) | Eval E04, E05 | Done |

## The agent should

| Brief | Where | Status |
|---|---|---|
| Use public APIs to gather weather and hazard data | `backend/app/sources/`: FEMA National Risk Index v1.20 (ArcGIS), Open-Meteo archive (ERA5), Open-Meteo Geocoding and US Census Geocoder (hub onboarding) | Done |
| Rank or compare hubs based on defined logic or KPI | Building-loss prioritization index (sum of 10 hazard building-loss rates, with dominant hazard) for Physical Asset Risk; per-metric Disruption Exposure; `backend/app/engine.py`, `metrics.py`; [design.md](../design.md) §2 | Done |
| Explain its reasoning clearly | Narrative + evidence components + premise check + caveats + sources + limitations + Analysis Trace (every model request and tool call, with arguments) | Done |
| Support conversational follow-up questions | Pydantic AI message history + evidence index + evidence reuse (`agent.py`, `store.py`); eval E05, E06, E08, E14; E2E J5 | Done |

## Requirements

| Brief | Where | Status |
|---|---|---|
| Deterministic scoring or ranking logic (not only LLM output) | `engine.py` (pure); every number shown comes from stored evidence; output validator `grounding.py` rejects ungrounded numbers (D20, D36) | Done |
| Chat interface | React workspace `frontend/` (welcome, chat, conversation sidebar, hubs) | Done |
| Voice (bonus) | Approved; being built on a parallel track | **Placeholder:** in progress |
| Scheduled or webhook alert when a hub's risk score changes (bonus) | Approved; being built on a parallel track | **Placeholder:** in progress |
| Agent exposed through an API that the chat uses | FastAPI `backend/app/main.py`, `POST /api/conversations/{id}/messages`; OpenAPI schema → generated TypeScript types (`frontend/src/api/`) | Done |
| Structured output (JSON schema) between LLM and code | Tool argument schemas and `AgentAnswer` in `backend/app/contracts.py`, enforced by Pydantic AI; output validator with one repair ([design.md](../design.md) §1) | Done |
| Small evaluation set and a way to run it | `backend/evals/product_cases.json` (16 cases), `python -m app.cli run-evals`; reports in `backend/reports/` ([index by round](eval-reports-index.md)); [evaluation-summary.md](evaluation-summary.md) | Done; final comparison and holdout: **Placeholder** |
| Clearly communicate assumptions, uncertainty and scoping | Per-answer limitations, coverage, caveats, premise checks; README "Assumptions and limitations"; [research findings](../../research/data-feasibility/findings.md) §9 | Done |

## Deliverables

| Brief | Where | Status |
|---|---|---|
| Source code | This repository | Done |
| Instructions to run it | [README.md](../../README.md) "Quick start" (verified on a fresh worktree: venv + install, `npm ci`, both servers, scripted mode, checks, E2E) | Done |
| Able to run the agent live in the follow-up interview | Local run + `warm-cache`; scripted fallback mode without a key; [demo-script.md](../demo-script.md) | Done (rehearsal with the final model: **Owner action**) |
| Deploy to a URL (preferred, not mandatory) | Separate deployment-preparation track (M9a) | **Placeholder**: pending M9a and owner approval |
| Design document: system architecture (components and how they talk) | [docs/design.md](../design.md) §3–§4; full detail in [architecture.md](../architecture.md) | Done |
| Design document: repository structure | [docs/design.md](../design.md) §8; README "Repository map" | Done |
| Design document: data storage choice | [docs/design.md](../design.md) §5 (SQLite, and why) | Done |
| **Full session with the AI agent: the plan and everything relevant (mandatory)** | `docs/ai-session/` with `INDEX.md`; instructions in [ai-session-export.md](ai-session-export.md). Supporting records already in the repository: [progress-log.md](../progress-log.md), [decisions.md](../decisions.md), [implementation-plan.md](../implementation-plan.md), [CLAUDE.md](../../CLAUDE.md), [dev-workflow.md](../dev-workflow.md) | **Owner action** (export not yet present) |

## Before submitting (owner)

- [ ] Final model chosen; README "Model selection" and [evaluation-summary.md](evaluation-summary.md) §4–§6 filled in; round-3 reports committed and [eval-reports-index.md](eval-reports-index.md) rechecked.
- [ ] Voice and alert bonuses: merged and described in the README, design.md and this checklist, or marked as not delivered.
- [ ] AI-session export added under `docs/ai-session/` ([instructions](ai-session-export.md)).
- [ ] Deployment decision (URL or local only); README updated either way.
- [ ] `python scripts/check.py` and `npm run e2e` green on the final commit.
- [ ] Demo rehearsed with the final model after `warm-cache` ([demo-script.md](../demo-script.md)).
- [ ] `git status` clean and no secrets committed (`backend/.env` stays local).
- [ ] Final merge to `main` and push (owner approval).
