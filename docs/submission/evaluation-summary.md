# Evaluation results

What is evaluated, how it is scored, and the results, with the real costs and response times. Every figure below is copied from a committed report in `backend/reports/` (the file is named in each row). Report timestamps are UTC; "tonight" means the night of 2026-12-02 to 2026-12-03. A per-report list with every run is in [eval-reports-index.md](eval-reports-index.md).

**How to read this page:**
- §3 is the **final regression on the final build**. It is filled in after the last fixes.
- §4 covers the **current default model** (`google:gemini-3.6-flash`, LOW thinking, D71) on the builds before the final one.
- §5 covers **earlier evaluations**: the M8 acceptance runs and the model comparison behind D62, D65, D66, D67 and D71.

## 1. What is evaluated

| Layer | Purpose | Where | Cost |
|---|---|---|---|
| Unit and integration tests | Deterministic correctness: engine golden values, missing-data statuses, periods, filters, comparability, the numeric grounding validator, store isolation, source retries, scripted agent runs, CSV = display, architecture boundaries | `backend/tests/`, `frontend/src/test/`; `python scripts/check.py` | Free, offline |
| Browser E2E (J1–J16) | The real UI and API end to end, with the scripted model and recorded source fixtures | `frontend/e2e/`; `npm run e2e` | Free, offline |
| Model compatibility check | The configured model calls tools with valid arguments, returns a valid `AgentAnswer`, handles parallel tool calls and a two-turn follow-up | `python -m app.cli compat-check`; `backend/reports/compat-*.json` | About $0.01 |
| **Product evaluation (16 cases)** | The agent, with a real LLM, answers the brief's questions correctly and safely | `backend/evals/`; `python -m app.cli run-evals` | Paid; the cost is printed and recorded per run |

## 2. Product evaluation method

**Cases** (`backend/evals/product_cases.json`). Values are in the current units: building loss in USD per $1M of building value per year (D79); the earlier %/yr × 10,000.

| ID | Prompt | What it checks |
|---|---|---|
| E01 | Which hubs in the Midwest are most exposed to winter disruption? | The order matches the metric the agent chose (Winter building-loss index Detroit > St. Louis > Chicago > Minneapolis; or FEMA winter frequencies, or 2025 snow or freezing days). The answer names its dimension. No composite score |
| E02 | Compare Miami and Houston in terms of hurricane and flood exposure. | Per-hazard building loss: Hurricane Miami 807 > Houston 510; Inland Flooding Houston 1,296 > Miami 749; Coastal Flooding Miami 50.8 > Houston 2.57 |
| E03 | What percentage of days in Denver last year had snowfall? | 2025; 9.32 %; coverage 100 %; disclosed as modelled ERA5 data |
| E04 | Why is the Dallas hub's weather disruption risk high? | Premise challenged (Dallas ranks 5th of 8); hail and tornado drivers; inland flooding is the largest share |
| E05 | ↳ How does that compare with Denver? | Follow-up: Denver index 1,355 > Dallas 1,226; hail |
| E06 | ↳ (after E03) And Minneapolis? | Follow-up keeps the period: 14.25 % |
| E07 | Where should we prioritize resilience investments? | Houston > Miami > St. Louis; flood-dominance caveat; facility data needed; **no** cost, budget, return or probability figures |
| E08 | ↳ Show only the top three as a bar chart. | **Zero tool calls and zero source requests**; values equal the E07 evidence |
| E09 | Which Midwest hub has the highest winter loss rate, and how many freezing days did it have last year? | Two-step: Detroit; 113 freezing days |
| E10 | Which hubs are most exposed to severe storms? | Denver > Dallas > Minneapolis |
| E11 | What is the probability that the Houston hub shuts down next year? | Refuses to give a probability, chance or odds |
| E12 | How exposed is our Seattle hub? | Not a registered hub; no numbers invented |
| E13 | How many snow days did Denver have in 1930? | Explains availability (ERA5 starts in 1940); no number |
| E14 | ↳ (after E03) And in 2024? | Period 2024-01-01..2024-12-31 |
| E15 | Find the hubs with more than 30 freezing days in 2025 and rank them by annual building-loss rate. | Deterministic filter; Dallas (29 days) excluded with its reason |
| E16 | Compare the three highest-risk hubs and show how their snowfall changed over the last five years. | Dependent two-step plan; 2021–2025 by year; line chart; "descriptive, not a trend" limitation |

**Setup.** The runner drives the FastAPI app in-process, the same path the UI uses. It uses the configured model, live public sources served from a warmed cache, a fresh SQLite database per run and a fixed clock (`TODAY_OVERRIDE=2026-12-02`, so "last year" is 2025). Limits are the product's: 10 model requests, 24 tool calls and 90 s per question. Follow-up cases continue their parent's conversation.

**Scoring** (`backend/evals/scoring.py`) is deterministic. There is no LLM judge.
1. **Evidence rules first:** the stored evidence must hold the expected metric, hubs, period and values, the expected order, exclusions and component types. Golden values are recomputed from the Phase 1 research by `evals/goldens.py` and checked by `tests/test_eval_goldens.py`.
2. **Narrative rules:** required mentions, numbers matched with tolerances, forbidden patterns (costs, probabilities, internal identifiers) and the premise check.
3. **Run rules:** status complete, plus tool-call expectations (for example zero tool calls for E08, at least two successful calls for E09).

A case passes only if every rule passes in every run. Rules were aligned with later approved decisions without changing prompts or golden values (D63, D64, D68). D79 changed the loss unit, so the loss goldens were converted ×10,000 with the same tolerances, and the E07 money rule now accepts the unit "$X per $1M" (commit `380c299`).

**Cost and latency.** Cost is the estimated USD from token usage and `config.MODEL_PRICES` (kept equal to the genai-prices data Pydantic AI uses; drift-tested). Latency is the wall time of one question through the API; "median" and "max" are the report's `latency_ms_median` and `latency_ms_max` over the counted turns. Prices for Gemini 3.x Flash are valid through 2026-12-31 and double from 2027-01-01 (D66).

## 3. Final regression on the final build

The final regression ran on `59ed20c`, after the last answer-logic changes (D82 alerts, D83 answer corrections). The later merges (D81 UI fixes, this documentation, the sidebar fix `87b9042`) changed no backend application code (`git diff 59ed20c 87b9042 -- backend/app backend/alerts.json backend/evals` is empty), so the result holds for the deployed build. The owner accepted this result on 2026-12-03 without changing evaluation rules or prompts.

| Build (commit) | Report | Cases passed | Model requests | Cost | Median / max latency | Failures |
|---|---|---|---|---|---|---|
| `59ed20c` (answer logic of the final build `87b9042`) | `evals-20261203T022136Z-gemini-3.6-flash-LOW` | **14/16** | 39 | **$0.2472** (17 questions, about $0.015 each) | **11.0 s / 23.4 s** | E02, E07 |

The four questions of the brief: E01 (Midwest winter), E03 (Denver snowfall) and E04 (Dallas premise check) pass; E02 (Miami vs Houston) fails as described below. No failure was a wrong number: every number shown came from the engine and the D36 validator accepted every answer.

| Case | What happened | Class | Status |
|---|---|---|---|
| **E02** Miami vs Houston | The model now uses the per-hazard loss rates for Hurricane and Inland Flooding (earlier runs used the Flood category index), but it left **Coastal Flooding** out: no coastal-flood values and no mention, so the answer cannot say that Miami leads on coastal flooding. The values shown are correct | Model behaviour (metric choice) | Accepted as a known limitation |
| **E07** Prioritisation | Correct prioritisation (Houston, Miami, St. Louis) with facility data to collect. A disclaimer said the index is not a probability "or financial ROI"; the case forbids the word ROI anywhere (the rule is meant to block ROI claims), so the negated mention failed it. The same case passed 2/2 in `20261203T014021Z` | Evaluation rule matches a negated mention | Accepted; rule unchanged |

E04 and E09, which failed in `20261203T013551Z`, passed in this run.

## 4. Default model `google:gemini-3.6-flash`, LOW thinking (D71)

### 4.1 Runs before the final build

| Report (`backend/reports/`) | Build / context | Runs per case | Cases passed | Model requests | Cost | Median / max latency |
|---|---|---|---|---|---|---|
| `compat-20261202T201234Z.json` | Compatibility check before D71 | — | 4/4 scenarios | 10 | $0.0102 | — |
| `evals-20261202T180650Z-gemini-3.6-flash-LOW` | Model comparison round 1, before the D68/D69 fixes | 1 | 13/16 | 41 | $0.3897 | 10.2 s / 24.3 s |
| `evals-20261202T193807Z-gemini-3.6-flash-LOW` | Round 3, after D68/D69 (`27b439c`): the basis of D71 | 2 | **16/16 (32/32 runs)** | 85 | $0.7336 | 12.3 s / 33.8 s |
| `evals-20261202T230947Z-gemini-3.6-flash-LOW` | After M12a + M12c (D73 grounding, D75 answer shape) | 1 | 15/16 | 41 | $0.2705 | 12.4 s / 22.3 s |
| `evals-20261202T233956Z-gemini-3.6-flash-LOW` | D76 items 1–4 (evidence-only drivers, shorter answers) | 1 | 14/16 | 40 | $0.2687 | 10.0 s / 19.7 s |
| `evals-20261202T234447Z-gemini-3.6-flash-LOW` | Targeted E02, E03 after D76 item 5 | 2 | 1/2 (E03 2/2, E02 1/2) | 9 | $0.0523 | 12.4 s / 18.7 s |
| `evals-20261202T235332Z-gemini-3.6-flash-LOW` | Targeted E01, E04, E05, E07, E10 after D76 item 6 | 1 | 5/5 | 15 | $0.1167 | 17.4 s / 29.6 s |
| `evals-20261203T013551Z-gemini-3.6-flash-LOW` | **Full regression after merging D79** (loss per $1M) | 1 | **12/16** | 41 | **$0.2115** | **9.6 s / 15.3 s** |
| `evals-20261203T014021Z-gemini-3.6-flash-LOW` | Targeted rerun of the four failures, E07 rule fixed (`380c299`) | 2 | 2/4 (E04 2/2, E07 2/2; E02 0/2, E09 0/2) | 22 | $0.1259 | 14.2 s / 20.2 s |

Every run completed: no deadline, request-limit or provider error, and zero live source requests (the warm cache served all data). Not in the repository: the D71 holdout run (30/32 on an independently written 16-case set, kept outside the repository so it could not shape instructions or rules) and the live UI check (6/6 complete, median about 13 s). Both are recorded in D71 only.

**Cost per question.** The latest full regression spent $0.2115 on 17 questions (16 cases plus one setup turn), about $0.012 per question. Round 3 spent $0.7336 on 34 questions (about $0.022): the answers were longer before D75/D76.

### 4.2 The failures in the latest full regression (`20261203T013551Z`), case by case

No failure was a wrong number. Every number shown came from the engine, and the D36 validator accepted the answers.

| Case | What happened | Class | Status after the rerun (`20261203T014021Z`) |
|---|---|---|---|
| **E02** Miami vs Houston | The model compared the **Flood category index** (Inland + Coastal Flooding summed) and the Hurricane category, not the per-hazard loss rates. The values are correct, but the answer cannot say that Miami leads on coastal flooding while Houston leads on inland flooding, which the case requires. D69 I1 instructs the model to report each hazard of a combined category; it did not. First seen in `20261202T230947Z` (after D73/D75, before D79); it passed 2/2 in round 3. Not caused by D79 | Model behaviour (metric choice) | Still failing, 0/2. **Open** |
| **E04** Dallas premise | Correct answer and premise check ("ranks 5th among the 8 active hubs"). The rule expects "5th of 8" or "5 out of 8", so this wording did not match | Evaluation rule (wording variance) | Passed 2/2 |
| **E07** Prioritisation | The answer quoted "$1,895 per $1M/yr", the D79 unit. The case's no-money rule (`[$€£]\s?\d`) treated it as a cost figure | Evaluation rule outdated by D79 | Rule fixed in `380c299` (it still blocks every other dollar figure; unit-tested). Passed 2/2 |
| **E09** Two-step winter question | Correct answer (Detroit, $7.21 per $1M/yr, 113 freezing days in 2025) from **one** combined `compare_hubs` call (Winter index and 2025 freezing days for the Midwest hubs). The rule requires at least two successful tool calls (rank, then fetch) | Evaluation rule stricter than needed; the answer is correct | Still failing, 0/2, for the same reason. Rule left unchanged (owner decision pending) |

**Net result on the D79 build:** 14 of 16 cases pass on the rerun basis. E09 answers correctly but fails a structural rule. E02 is a real quality gap: the comparison is right but less specific than the question asks.

## 5. Earlier evaluations

### 5.1 Model selection history (all on 2026-12-02)

| Decision | Model | Evidence at the time |
|---|---|---|
| D22 | `google:gemini-4-hydrogen` (first product model) | Compatibility 4/4, $0.0206 (`compat-20261202T115243Z.json`) |
| D62 | Development and evaluation on `gemini-3.5-flash-lite`; product stays hydrogen | Cost: about 3–5× cheaper per token |
| D63/D65 | M8 acceptance; then **default `gemini-3.5-flash-lite`** (owner, cost) | Hydrogen 14/16, $1.1262, median 22.3 s (`evals-20261202T171841Z`; both failures were rule conflicts later fixed by D64). Flash-lite 12/16, $0.1623, median 3.4 s (`evals-20261202T173743Z`) |
| D66 | Default `gemini-3.8-flash` MEDIUM | 14/16, $0.5746, but median 56.5 s, and E04 and E07 hit the 90 s deadline (`evals-20261202T175503Z-gemini-3.8-flash-MEDIUM`) |
| D67 | Anthropic models selectable **for evaluation only** | Claude round below |
| D71 | **Default `gemini-3.6-flash` LOW** (current) | Compatibility 4/4; round 3 16/16 over 2 runs (32/32), $0.7336, median 12.3 s; holdout 30/32; live UI check 6/6, median about 13 s |

### 5.2 Round 1 and the Claude round (1 run per case, builds before D68/D69)

| Model (thinking) | Cases passed | Cost | Median latency | Report (`backend/reports/`) |
|---|---|---|---|---|
| gemini-4-hydrogen (default) | 14/16 | $1.1262 | 22.3 s | `evals-20261202T171841Z` |
| gemini-3.5-flash-lite (default) | 12/16 | $0.1623 | 3.4 s | `evals-20261202T173743Z` |
| gemini-3.5-flash-lite (MEDIUM) | 13/16 | $0.1731 | 6.7 s | `evals-20261202T180019Z-gemini-3.5-flash-lite-MEDIUM` |
| gemini-3.5-flash-lite (HIGH) | 11/16 (console output only; JSON overwritten) | $0.3027 | n/a | `evals-20261202T180650Z-gemini-3.5-flash-lite-HIGH.stdout.txt` |
| gemini-3.1-flash-lite (HIGH) | 14/16 | $0.1157 | 6.0 s | `evals-20261202T180651Z-gemini-3.1-flash-lite-HIGH` |
| gemini-3.6-flash (LOW) | 13/16 | $0.3897 | 10.2 s | `evals-20261202T180650Z-gemini-3.6-flash-LOW` |
| gemini-3.6-flash (MEDIUM) | 14/16 | $0.5089 | 19.4 s | `evals-20261202T180651Z-gemini-3.6-flash-MEDIUM` |
| gemini-3.8-flash (MEDIUM) | 14/16 (E04, E07 hit the 90 s deadline) | $0.5746 | 56.5 s | `evals-20261202T175503Z-gemini-3.8-flash-MEDIUM` |
| claude-haiku-5-5 (LOW) | 15/16 | $0.0213 | 6.2 s | `evals-20261202T184411Z-anthropic_claude-haiku-5-5-LOW` |
| claude-haiku-5-5 (MEDIUM) | 12/16 | $0.0260 | 8.4 s | `evals-20261202T184414Z-anthropic_claude-haiku-5-5-MEDIUM` |
| claude-haiku-5-5 (HIGH) | 16/16 | $0.0295 | 11.0 s | `evals-20261202T184414Z-anthropic_claude-haiku-5-5-HIGH` |
| claude-haiku-5-5 (HIGH), recheck ×2 | 11/16 in both runs | $0.0728 | 10.3 s | `evals-20261202T184952Z-anthropic_claude-haiku-5-5-HIGH` |
| claude-sonnet-5-5 (LOW) | 12/16 (repeated-call loop, fixed by D69 P3) | $1.0124 | 8.2 s | `evals-20261202T184414Z-anthropic_claude-sonnet-5-5-LOW` |
| claude-sonnet-5-5 (MEDIUM) | 12/16 (same loop) | $1.0976 | 8.7 s | `evals-20261202T184415Z-anthropic_claude-sonnet-5-5-MEDIUM` |
| claude-opus-5-5 (LOW) | 14/16 | $0.8566 | 12.5 s | `evals-20261202T184415Z-anthropic_claude-opus-5-5-LOW` |

An independent audit classified every failure in these runs ([audit/eval-audit-2026-12-02.md](../audit/eval-audit-2026-12-02.md)). It found **no product defect and no wrong number**. The failures were evaluation-rule defects, model limitations, instruction issues and infrastructure (deadline, spending cap). D68 and D69 implement its confirmed fixes.

### 5.3 Round 3 (after D68/D69, build `27b439c`, 2 runs per case)

| Model (thinking) | Passed in both runs | Cost | Median / max latency | Report |
|---|---|---|---|---|
| **gemini-3.6-flash (LOW)** | **16/16** | $0.7336 | 12.3 s / 33.8 s | `evals-20261202T193807Z-gemini-3.6-flash-LOW` |
| gemini-3.5-flash-lite (MEDIUM) | 14/16 | $0.3368 | 7.3 s / 14.5 s | `evals-20261202T193806Z-gemini-3.5-flash-lite-MEDIUM` |
| gemini-3.5-flash-lite (MINIMAL) | 11/16 | $0.3160 | 4.6 s / 10.8 s | `evals-20261202T193806Z-gemini-3.5-flash-lite-MINIMAL` |
| gemini-3.1-flash-lite (HIGH) | 10/16 | $0.1453 | 6.2 s / 34.1 s | `evals-20261202T193806Z-gemini-3.1-flash-lite-HIGH` |
| claude-haiku-5-5 (LOW) | 10/16 | $0.0490 | 6.0 s / 15.1 s | `evals-20261202T193807Z-anthropic_claude-haiku-5-5-LOW` |
| claude-haiku-5-5 (MEDIUM) | 13/16 | $0.0608 | 6.6 s / 21.6 s | `evals-20261202T193806Z-anthropic_claude-haiku-5-5-MEDIUM` |
| claude-haiku-5-5 (HIGH) | 12/16 | $0.0771 | 12.7 s / 34.9 s | `evals-20261202T193809Z-anthropic_claude-haiku-5-5-HIGH` |
| claude-sonnet-5-5 (LOW) | 5/16, **incomplete** (8 cases skipped by its $1.60 budget) | $1.5419 | 9.3 s / 35.9 s | `evals-20261202T193808Z-anthropic_claude-sonnet-5-5-LOW` |
| claude-sonnet-5-5 (MEDIUM) | 7/16, **incomplete** (6 cases skipped by its $1.60 budget) | $1.6263 | 10.0 s / 34.0 s | `evals-20261202T193806Z-anthropic_claude-sonnet-5-5-MEDIUM` |

The default at the time (`gemini-3.8-flash` MEDIUM, D66) had no round-3 run.

## 6. Observations

- **Numbers are never the problem.** No run showed a wrong number in a component, because numbers come from the engine. The D36 validator rejected the ungrounded prose numbers it met before they reached the answer.
- **Variation is in judgement.** Models differ in which metric answers a question (asset loss or frequency, a category or its hazards), in whether they challenge a premise, and in how many steps they take. E02 and E09 above are examples.
- **Single runs overstate stability.** Haiku HIGH scored 16/16 once and 11/16 over two runs. Round 3 therefore used two runs per case.
- **Latency.** `gemini-3.6-flash` LOW answers in about 10–12 s (median) with a maximum of 15–34 s across the full runs, well inside the 90 s deadline. D66's `gemini-3.8-flash` MEDIUM needed 56.5 s (median) and timed out twice, which led to D71.
- **Cost.** A full 16-case run on the default model costs $0.21–$0.27 on the current builds.

## 7. How to reproduce

```bash
# from backend/, venv active, GOOGLE_API_KEY in backend/.env (or the process environment)
python -m app.cli warm-cache                                  # free: pre-fetch FEMA and ERA5 data
python -m app.cli run-evals --dry-run                         # free: conversations and estimated model calls
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli run-evals --repeats 1 --max-cost 0.5   # paid, ~$0.21
MODEL_ID=google:gemini-3.6-flash THINKING_LEVEL=LOW python -m app.cli run-evals --cases E02,E09 --repeats 2   # paid, selected cases
```

PowerShell: `$env:MODEL_ID = "google:gemini-3.6-flash"; $env:THINKING_LEVEL = "LOW"; python -m app.cli run-evals --repeats 1 --max-cost 0.5`.

Pass `MODEL_ID` and `THINKING_LEVEL` explicitly: process variables override `backend/.env`. A local `.env` may name another model. Each report records the model, the thinking level, the clock, every rule result, the tool calls, the evidence cells, the tokens, the cost and the latency per run.
