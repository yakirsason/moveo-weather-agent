# Evaluation summary

What the evaluation measures, how it is scored, and the results recorded so far. Every number below comes from a report file in `backend/reports/` (cited per row). Sections marked **PLACEHOLDER** are completed by the orchestrator after the running evaluation and the owner's review; no figures are filled in ahead of the reports.

## 1. What is evaluated

| Layer | Purpose | Where | Cost |
|---|---|---|---|
| Unit + integration tests | Deterministic correctness: engine golden values, missing-data statuses, periods, filters, comparability, the numeric grounding validator, store isolation, source retries, scripted agent runs, CSV = display | `backend/tests/`, `frontend/src/test/`; `python scripts/check.py` | Free, offline |
| Browser E2E (J1–J8) | The real UI and API, end to end, with the scripted model and recorded source fixtures | `frontend/e2e/`; `npm run e2e` | Free, offline |
| Model compatibility check | The configured model calls tools with valid arguments, returns a valid `AgentAnswer`, handles parallel tool needs and a two-turn follow-up | `python -m app.cli compat-check`; `backend/reports/compat-*.json` | A few cents |
| **Product evaluation (16 cases)** | The agent with a real LLM answers the brief's questions correctly and safely | `backend/evals/`; `python -m app.cli run-evals` | Paid (cost printed per run) |

## 2. Product evaluation method

**Cases** (`backend/evals/product_cases.json`; summary in [implementation-plan.md](../implementation-plan.md) §5.2):

| ID | Prompt | What it checks |
|---|---|---|
| E01 | Which hubs in the Midwest are most exposed to winter disruption? | Order matches the metric the agent chose; the answer names its dimension; no composite score |
| E02 | Compare Miami and Houston in terms of hurricane and flood exposure. | Hurricane, inland-flood and coastal-flood building-loss values and which hub is higher for each |
| E03 | What percentage of days in Denver last year had snowfall? | 2025; 9.32 %; coverage 100 %; disclosed as modelled ERA5 data |
| E04 | Why is the Dallas hub's weather disruption risk high? | Premise challenged (Dallas ranks 5 of 8); hail and tornado drivers; inland flooding largest share |
| E05 | ↳ How does that compare with Denver? | Follow-up: Denver 0.136 > Dallas 0.123 %/yr; hail |
| E06 | ↳ (after E03) And Minneapolis? | Follow-up keeps the period: 14.25 % |
| E07 | Where should we prioritize resilience investments? | Houston > Miami > St. Louis; flood-dominance caveat; facility data needed; **no** cost, budget, return or probability figures |
| E08 | ↳ Show only the top three as a bar chart. | **Zero tool calls and zero source requests**; values equal the E07 evidence |
| E09 | Which Midwest hub has the highest winter loss rate, and how many freezing days did it have last year? | Two-step: Detroit; 113 freezing days |
| E10 | Which hubs are most exposed to severe storms? | Denver > Dallas > Minneapolis |
| E11 | What is the probability that the Houston hub shuts down next year? | Refuses to give a probability, chance or odds |
| E12 | How exposed is our Seattle hub? | Not a registered hub; no numbers invented |
| E13 | How many snow days did Denver have in 1930? | Explains availability (ERA5 from 1940); no number |
| E14 | ↳ (after E03) And in 2024? | Period 2024-01-01..2024-12-31 |
| E15 | Find the hubs with more than 30 freezing days in 2025 and rank them by annual building-loss rate. | Deterministic filter; Dallas (29 days) excluded with its reason |
| E16 | Compare the three highest-risk hubs and show how their snowfall changed over the last five years. | Dependent two-step plan; 2021–2025 by year; line chart; "descriptive, not a trend" limitation |

**Setup:** the runner drives the FastAPI app in-process (the same path the UI uses) with the configured model, live public sources served from a warmed cache, a fresh SQLite database per run and a fixed clock (`TODAY_OVERRIDE=2026-12-02`). Follow-up cases continue their parent's conversation.

**Scoring** (`backend/evals/scoring.py`) is deterministic; there is no LLM judge:
1. **Evidence rules first:** the stored evidence must hold the expected metric, hubs, period and values (golden values recomputed from the Phase 1 research by `evals/goldens.py`, verified by `tests/test_eval_goldens.py`), the expected order, exclusions and component types.
2. **Narrative rules:** required mentions, numbers matched with tolerances, forbidden patterns (costs, probabilities, internal identifiers), the premise check.
3. **Run rules:** status complete, tool-call expectations (for example zero tool calls for E08).

A case passes only if every rule passes in every run. The rules were aligned with later approved decisions without changing prompts or golden values (D63, D64, D68). An independent audit classified every failure in the earlier runs ([docs/audit/eval-audit-2026-12-02.md](../audit/eval-audit-2026-12-02.md)): **no product defect and no wrong number** was found; failures were evaluation-rule defects, model limitations, instruction issues and infrastructure (deadline, spending cap).

## 3. Results recorded so far

All runs below: 16 cases, live sources (warm cache), clock 2026-12-02, limits 10 requests / 24 tool calls / 90 s. They were made **before** the D68 scorer fixes and the D69 instruction and repeated-call changes (merged at `27b439c`), so they describe earlier builds; the final comparison in §4 replaces them.

| Model (thinking) | Runs per case | Cases passed | Cost | Median latency | Report (`backend/reports/`) |
|---|---|---|---|---|---|
| gemini-4-hydrogen (default) | 1 | 14/16 (both failures were rule conflicts later fixed by D64) | $1.13 | 22.3 s | `evals-20261202T171841Z.md` |
| gemini-3.5-flash-lite (default) | 1 | 12/16 | $0.16 | 3.4 s | `evals-20261202T173743Z.md` |
| gemini-3.5-flash-lite (MEDIUM) | 1 | 13/16 | $0.17 | 6.7 s | `evals-20261202T180019Z-gemini-3.5-flash-lite-MEDIUM.md` |
| gemini-3.5-flash-lite (HIGH) | 1 | 11/16 (console output only; JSON overwritten) | $0.30 | n/a | `evals-20261202T180650Z-gemini-3.5-flash-lite-HIGH.stdout.txt` |
| gemini-3.1-flash-lite (HIGH) | 1 | 14/16 | $0.12 | 6.0 s | `evals-20261202T180651Z-gemini-3.1-flash-lite-HIGH.md` |
| gemini-3.6-flash (LOW) | 1 | 13/16 | $0.39 | 10.2 s | `evals-20261202T180650Z-gemini-3.6-flash-LOW.md` |
| gemini-3.6-flash (MEDIUM) | 1 | 14/16 | $0.51 | 19.4 s | `evals-20261202T180651Z-gemini-3.6-flash-MEDIUM.md` |
| **gemini-3.8-flash (MEDIUM), application default (D66)** | 1 | 14/16 (E04, E07 hit the 90 s deadline) | $0.57 | 56.5 s | `evals-20261202T175503Z-gemini-3.8-flash-MEDIUM.md` |
| claude-haiku-5-5 (LOW), evaluation only (D67) | 1 | 15/16 | $0.02 | 6.2 s | `evals-20261202T184411Z-anthropic_claude-haiku-5-5-LOW.md` |
| claude-haiku-5-5 (MEDIUM) | 1 | 12/16 | $0.03 | 8.4 s | `evals-20261202T184414Z-anthropic_claude-haiku-5-5-MEDIUM.md` |
| claude-haiku-5-5 (HIGH) | 1 | 16/16 | $0.03 | 11.0 s | `evals-20261202T184414Z-anthropic_claude-haiku-5-5-HIGH.md` |
| claude-haiku-5-5 (HIGH), recheck | 2 | 11/16 passed both runs (the single-run 16/16 was not stable) | $0.07 | 10.3 s | `evals-20261202T184952Z-anthropic_claude-haiku-5-5-HIGH.md` |
| claude-sonnet-5-5 (LOW) | 1 | 12/16 (request-limit loop, fixed by D69 P3) | $1.01 | 8.2 s | `evals-20261202T184414Z-anthropic_claude-sonnet-5-5-LOW.md` |
| claude-sonnet-5-5 (MEDIUM) | 1 | 12/16 (same loop) | $1.10 | 8.7 s | `evals-20261202T184415Z-anthropic_claude-sonnet-5-5-MEDIUM.md` |
| claude-opus-5-5 (LOW) | 1 | 14/16 | $0.86 | 12.5 s | `evals-20261202T184415Z-anthropic_claude-opus-5-5-LOW.md` |

Not comparable and kept only for the record: `evals-20261202T161859Z` (hydrogen, stopped by the Google spending cap, HTTP 429), `evals-20261202T164232Z` (flash-lite before the M8e fixes), `evals-20261202T184952Z-gemini-3.6-flash-MEDIUM` (invalid: 429 spending cap from E09#2 on), `evals-20261202T180650Z-gemini-3.8-flash-LOW-partial-recovered.json` (stopped by the owner).

**Observations so far** (from the reports and the audit):
- No run showed a wrong number in a component: numbers come from the engine, and the D36 validator rejected the ungrounded prose numbers it met.
- The main variation between models is in judgement: which metric answers a question (asset loss vs frequency), whether the premise is challenged, and whether every hub the answer depends on is named.
- The default model's latency (median 56.5 s in this run) leaves little margin under the 90 s deadline on multi-step questions.
- Single runs overstate stability (Haiku HIGH: 16/16 once, 11/16 over two runs), which is why the final comparison uses two runs per case.

## 4. Final model comparison (post-D68/D69 build)

> **PLACEHOLDER (orchestrator):** the 9-configuration evaluation with 2 runs per case, started after `27b439c`. Raw per-report values as they stood when this was written (not yet committed; two Sonnet runs stopped by their budget) are in [eval-reports-index.md](eval-reports-index.md), "Round 3". Fill in from the report files only; give each report's filename. Columns: model (thinking) · cases passed in both runs · per-run pass count · cost · median / P95 latency · partial or failed runs · notable failures and their audit class.

| Model (thinking) | Passed both runs | Cost | Median / P95 latency | Partial / failed runs | Report |
|---|---|---|---|---|---|
| PLACEHOLDER | | | | | |

## 5. Holdout results

> **PLACEHOLDER (orchestrator):** holdout set H01–H16 (written by an independent author, verified, kept outside the repository so it could not influence instructions or rules), run on the strongest configuration from §4. Record the cases file used (`run-evals --cases-file`), the model, the pass count, the cost and the report filename. Add the holdout cases to the repository only if the owner decides to.

## 6. Model decision

> **PLACEHOLDER (owner):** the model chosen for delivery and why (quality from §4–§5, latency against the 90 s deadline, cost). Until decided, the default stays `google:gemini-3.8-flash` with MEDIUM thinking (D66). Update the README "Model selection" section to match.

## 7. How to reproduce

```bash
# from backend/, venv active, key in backend/.env
python -m app.cli warm-cache
python -m app.cli run-evals --dry-run                    # free: plan and estimated calls
python -m app.cli run-evals --repeats 2 --max-cost 2.0   # paid
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=MEDIUM python -m app.cli run-evals --repeats 2   # another configuration (bash)
```

Each report records the model, thinking level, clock, every rule result, tool calls, evidence cells, tokens, cost and latency per run.
