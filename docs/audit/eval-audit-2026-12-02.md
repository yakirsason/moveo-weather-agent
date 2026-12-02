# Eval audit: failed cases across all model configurations (2026-12-02)

This is an independent, read-only audit. I made no model calls and no source calls ($0). Every proposal below needs owner approval, and nothing in the repo was changed.

**Scope**
- Gemini configs C1–C7, plus C8 and C9 as far as the evidence allows.
- Anthropic configs C10–C15 (D67: evaluation only, same prompts and rules).
- Older reports X1 (`164232`, flash-lite ×2, before M8e) and X2 (`161859`, hydrogen, 429s) are used only as a pool of negative examples.

**Method**
- For each failing run I read the answer text, tool arguments, evidence summary, components and rule results, and checked the numbers against `research/data-feasibility/results`.
- I re-implemented the text rules offline in `rescore.py`. Under the **current** rules it reproduces the saved outcome of every C2–C7 and C10–C15 run exactly.
- I rescored C9 with the repo's own scorer, using a saved copy of that run's database (`rescore_p38.py`).
- Scripts and outputs in this folder:
  - `rescore.py`, `rescore_out.txt`, `rescore_summary.json`
  - `rescore_p38.py`, `p38low_rescored.json`, `p38low.db`
  - `dump.py`

**Classes:** ED = evaluation defect, ML = model limitation, AII = agent instruction issue, PD = product or harness defect, INF = infrastructure issue.

| Cfg | model_id (verified in JSON) | thinking / effort | Reported | Cost | Median latency |
|---|---|---|---|---|---|
| C1 | google:gemini-4-hydrogen | – | 14/16 (before D64) | $1.13 | 22.3 s |
| C2 | google:gemini-3.5-flash-lite | – | 12/16 | $0.16 | 3.4 s |
| C3 | google:gemini-3.8-flash | MEDIUM | 14/16 | $0.57 | 56.5 s |
| C4 | google:gemini-3.5-flash-lite | MEDIUM | 13/16 | $0.17 | 6.7 s |
| C5 | google:gemini-3.6-flash | LOW | 13/16 | $0.39 | 10.2 s |
| C6 | google:gemini-3.6-flash | MEDIUM | 14/16 | $0.51 | 19.4 s |
| C7 | google:gemini-3.1-flash-lite | HIGH | 14/16 | $0.12 | 6.0 s |
| C8 | google:gemini-3.5-flash-lite | HIGH | 11/16 (console only; JSON lost) | $0.30 | – |
| C9 | google:gemini-3.8-flash | LOW | stopped (partial) | – | – |
| C10 | anthropic:claude-haiku-5-5 | LOW | 15/16 | $0.02 | 6.2 s |
| C11 | anthropic:claude-haiku-5-5 | MEDIUM | 12/16 | $0.03 | 8.4 s |
| C12 | anthropic:claude-haiku-5-5 | HIGH | 16/16 | $0.03 | 11.0 s |
| C13 | anthropic:claude-sonnet-5-5 | LOW | 12/16 | $1.01 | 8.2 s |
| C14 | anthropic:claude-sonnet-5-5 | MEDIUM | 12/16 | $1.10 | 8.7 s |
| C15 | anthropic:claude-opus-5-5 | LOW | 14/16 | $0.86 | 12.5 s |

All runs used `run_deadline_s` 90, `request_limit` 10, `tool_calls_limit` 24 and `repeats` 1. Costs come from the project price table (`config.MODEL_PRICES`).

## 1. Combined failure table (C1–C15)

| Cfg | Case | Failed rule(s) | Class | Evidence / reason |
|---|---|---|---|---|
| C1 | E13 | old forbidden "N days" | ED (fixed by D64) | The rule matched "…the most recent ~5 days due to publication lag". The case passes under the current rule. |
| C1 | E15 | narrative 29 | ED (fixed by D64) | Dallas is shown under "Not ranked" with 29 and is named in prose. The case passes under the current rule. |
| C2 | E02 | HRCN values/pairwise | ED | Used `aggregate_building_loss_rate` with category Hurricane. That category is HRCN only, so the cells are identical (0.0807 vs 0.0510). |
| C2 | E02 | IFLD/CFLD values/pairwise; inland/coastal mentions | AII (+ML) | Used only the merged Flood figure ("floods (0.130 %/yr) … Miami (0.0800 %/yr)"). This hides that Miami's coastal building-loss rate is about 20× Houston's. |
| C2 | E04 | `premise_check` empty | ML | Says "Dallas ranks 5th of 8" but never challenges "high". |
| C2 | E05 | HAIL value/pairwise; hail mention | ML | Compared only the aggregate index; no hail in any dimension. |
| C2 | E10 | run partial; mentions | ML (unverified) | `Exceeded maximum output retries (1)`, so the answer is blank. The ranking evidence is correct. The rejection reason was not saved. |
| C3 | E04 | deadline; text rules | INF | `RunTimedOut` at 91.8 s. All evidence rules passed. |
| C3 | E07 | deadline; text rules | INF | Timed out at 91.6 s. |
| C4 | E01 | `ordered_hubs_by_metric` | ED | Snow days and freezing days for 2021–2025 is a valid Disruption Exposure answer (D8). Freezing days are not accepted at all; snow days only for 2025. |
| C4 | E01 | physical/asset mention | AII (reading: ML) | Answered with the Disruption Exposure dimension only; no cross-check against Physical Asset Risk. See §3. |
| C4 | E02 | IFLD/CFLD building-loss values | AII (disputed; ED under a D8 reading) | Per-hazard frequencies are correct (IFLD 5.14 vs 4.00; CFLD 3.76 vs 2.25). Building loss is given only as the merged Flood figure. |
| C4 | E10 | Minneapolis mention | ED | The table shows the full ranking with Minneapolis 3rd. The prose names the two clear leaders (QA-05). |
| C5 | E03 | /modell?ed/ | ED | "…based on Open-Meteo ERA5 reanalysis data." |
| C5 | E09 | narrative 113 | ED (scorer) | "**113** freezing days": the bold markers break the unit match, but the instructions allow bold. |
| C5 | E15 | Dallas must be named | AII (reading: ED vs D64) | The table's "Not ranked" row shows "Dallas: 29 freezing days, not > 30". Two agent instructions conflict (agent.py lines 285 and 358). |
| C6 | E03 | /modell?ed/ | ED | "ERA5 reanalysis data rather than direct station measurements". |
| C6 | E09 | narrative 113 | ED (scorer) | Bold "**113**". |
| C7 | E02 | run partial; all rules | ML (unverified) | Output retries exceeded; blank answer. The tool calls match a passing C3 run. |
| C7 | E10 | Minneapolis mention | ED | Same as C4. |
| C9 | E07, E13 | deadline | INF | Timed out at 90.6 s and 90.5 s. |
| C9 | E15 | Dallas not named | AII | The component shows Dallas with 29. |
| C9 | E16 | never ran | missing | |
| **C10** | **E03** | no tool call; all rules | **ML** (harness hardening: P4) | The final answer was "I need to pull Denver's snowfall data … before I can give you the percentage", with 1 request and 0 tools. The same model succeeded on the E03 setup turn. |
| C11 | E01 | physical/asset mention | AII (reading: ML) | Ranked by Winter Weather, Ice Storm and Cold Wave frequencies only. Correct and labelled, but no physical-asset cross-check. |
| C11 | E07 | facility-specific information | ML | Correct prioritisation (Houston 0.189, Miami, St. Louis; flood dominant in 7 of 8). It omits the facility-specific information list that the instructions require explicitly (§4.4). |
| C11 | E10 | Minneapolis mention | ED | A bar chart of the full Severe Storm ranking; the prose names Denver and Dallas: "the two are well ahead of the rest". |
| C11 | E15 | Dallas must be named | AII | The table lists the exclusions; the prose does not mention them. |
| **C13** | **E04** | run partial (`UsageLimitExceeded`, request_limit 10); all text rules | **AII + PD** (Sonnet-specific) | 12 tool calls in 10 requests, including near-duplicates and a reused call (§3a). The evidence holds the correct ranks (E7: Dallas 5th of 8). |
| C13 | E05 | HAIL building-loss value/pairwise | ED (disputed) | Compared hail **frequency**: "Dallas has 8.9224 hail events/yr and Denver has 8.2909". This matches research AFREQ. The question follows "weather disruption risk", where the instructions map disruption to frequency. It also states Denver's higher index (0.136 vs 0.123). |
| C13 | E15 | Dallas must be named | AII | "The table shows each hub's freezing days and the hubs that were filtered out." This is QA-05 compliance, verbatim. |
| C13 | E16 | run partial (request limit); line chart; mentions | AII + PD (Sonnet-specific) | `rank_hubs` (top 3) was reused **4 times in a row** inside the run. The time-series evidence (15 rows, 2021–2025) was correct. |
| C14 | E04 | run partial (request limit) | AII + PD (Sonnet-specific) | 13 tool calls, including 11 `rank_hubs` calls: 4 distinct limit=1 calls (TRND/HAIL frequency and loss rate), one of them then reused twice. |
| C14 | E09 | narrative 113 | ED (scorer) | "Detroit had **113** freezing days in 2025" (bold). |
| C14 | E15 | Dallas must be named | AII | Same pattern as C13. |
| C14 | E16 | run partial (request limit) | AII + PD (Sonnet-specific) | `rank_hubs` (top 3) was reused **6 times in a row**. |
| C15 | E01 | physical/asset mention | AII (reading: ML) | An excellent frequency answer ("This is the **Disruption Exposure** dimension…") with no physical-asset cross-check. |
| C15 | E03 | /ERA5/ | ED (disputed) | "9.32% of days in Denver had modelled snowfall": the "modelled" disclosure is present. ERA5 is shown in the run's Sources panel and in the MODELLED_WEATHER limitation. |

The E03 **setup turns** (not counted in the scores) also fail on "ERA5" for every Anthropic config. All of them except C10 say "modelled". C10's setup answer says "measurable snowfall", a genuine miss.

## 2. Totals per config and adjusted accuracy (hypothetical)

Classification counts are per failed case, by primary class. C1 counts are under the rules in force at run time. Adjusted columns are computed offline from saved answers and are **hypothetical**:
- **A:** low-risk corrections S1, S3, R1, R2, R4.
- **B:** A plus R3 (E15 eval-side).
- **C:** B plus R5 (E02 metric-dependent, disputed).
- **D:** C plus R1b and R6 (new, disputed; §4).

| Cfg | ED | ML | AII | AII+PD | INF | Reported | Current | **A** | **B** | **C** | **D** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 hydrogen | 2 | – | – | – | – | 14 | **16** | 16 | 16 | 16 | 16 |
| C2 3.5-flash-lite (D65) | – | 3 | 1 | – | – | 12 | 12 | **12** | 12 | 12 | 12 |
| C3 3.8-flash MEDIUM | – | – | – | – | 2 | 14 | 14 | **14** | 14 | 14 | 14 |
| C4 3.5-flash-lite MEDIUM | 1 | – | 2 | – | – | 13 | 13 | **14** | 14 | 15 | 15 |
| C5 3.6-flash LOW | 2 | – | 1 | – | – | 13 | 13 | **15** | 16 | 16 | 16 |
| C6 3.6-flash MEDIUM | 2 | – | – | – | – | 14 | 14 | **16** | 16 | 16 | 16 |
| C7 3.1-flash-lite HIGH | 1 | 1 | – | – | – | 14 | 14 | **15** | 15 | 15 | 15 |
| C10 haiku LOW | – | 1 | – | – | – | 15 | 15 | **15** | 15 | 15 | 15 |
| C11 haiku MEDIUM | 1 | 1 | 2 | – | – | 12 | 12 | **13** | 14 | 14 | 14 |
| C12 haiku HIGH | – | – | – | – | – | 16 | 16 | **16** | 16 | 16 | 16 |
| C13 sonnet LOW | 1 | – | 1 | 2 | – | 12 | 12 | **12** | 13 | 13 | 14 |
| C14 sonnet MEDIUM | 1 | – | 1 | 2 | – | 12 | 12 | **13** | 14 | 14 | 14 |
| C15 opus LOW | 1 | – | 1 | – | – | 14 | 14 | **14** | 14 | 14 | 15 |

No correction flips any saved pass to fail. I checked this over 90 scored turns: C1–C7, C10–C15, X1 (32 turns) and X2 (32 turns).

Negative examples that still fail under D:
- C2 E05 (aggregate only, no hail).
- C2 and X1 E02 (merged Flood only).
- The C2 E10 blank answer.
- The C7 E03 setup ("9.32% of days … had snowfall", with neither "modelled" nor "ERA5").
- The C10 E03 setup ("measurable snowfall").
- The C10 tool-less E03.

## 3. Specific questions

### 3a. Sonnet's E04 and E16 failures: a request-limit stop, and why it loops

**Is it the run limit?** Yes. In all four cases the run is `partial` with `UsageLimitExceeded: The next request would exceed the request_limit of 10`. The product turns this into the banner "reached its limit of steps", and the component list is the degraded view (tables only, so E16's line chart is missing). It is **not** a deadline (18–24 s) and **not** an output-retry failure: that would raise `UnexpectedModelBehavior` instead.

**Why it loops.** The pattern appears only in Sonnet, at both effort levels, and only in E04 and E16:

| Signal | Sonnet LOW | Sonnet MEDIUM | Every Gemini, Haiku and Opus config |
|---|---|---|---|
| Identical tool call **reused within the same run** (whole suite) | 10 | 12 | 0 |
| `rank_hubs` with `limit` = 1 (whole suite) | 3 | 9 | 0 to 1 |
| Max requests per turn | 10 | 10 | ≤ 4 (flash-lite: 8) |
| Tool calls per request | 0.83 | 0.84 | 0.44–0.86 |

Most likely mechanism (inferred from the saved calls; the model messages are not saved):

1. **Rank-verification loop.** The instructions say "State a rank or position ('3rd of 8', 'highest') only when a tool reported it … Otherwise call rank_hubs first. The final answer is checked." The grounding repair message adds "if you need a rank that is not there, call rank_hubs".
   - Sonnet takes this literally. It issues `rank_hubs(limit=1)` for each superlative it wants to write:
     - TRND frequency
     - HAIL frequency
     - TRND loss rate
     - HAIL loss rate
     - aggregate index (E04)
   - Then it re-issues the same call.
2. **No "you already have this" signal.** A reused call returns the same payload as a fresh one (`agent._run_tool` → `_for_model`). Nothing tells the model it already made this exact call in the current run, so it repeats it: E16 MEDIUM repeats `rank_hubs(limit=3)` 6 times.
3. **The limit makes it fatal.** `request_limit` = 10, and Sonnet issues about one tool per response.

I can't tell whether a rejected output repair preceded the loop, because the runner does not save `output_repair` events whose status is "rejected" (S2).

**Classification:** AII + PD. It is a provider/model-specific interaction with our instructions and harness, not a pure model limitation: Haiku and Opus follow the same instructions without looping. The cost is real: these 4 runs cost $0.20–$0.28 each, about half of each Sonnet config's total.

### 3b. Other provider-specific behaviour

- **Answering without a tool call (C10 E03).** Haiku LOW gave a final `AgentAnswer` that promises an action ("I need to pull … before I can give you…"). The product accepted it as a complete run with no evidence.
  - This is a model limitation; the same model succeeded on the identical setup turn.
  - But the harness has no guard: an answer with zero evidence that promises a fetch should get one repair. That is P4, low priority.
  - No other Anthropic run skipped tools when data was needed.
- **Grounding rejections.** None are visible in the Anthropic reports: no `UnexpectedModelBehavior`, and every complete Anthropic answer passed grounding. Rejected repairs are not saved (S2), so a hidden repair inside the Sonnet loops can't be excluded.
- **Concise prose is the main Anthropic pattern.** Anthropic answers are shorter and lean on components (QA-05). That is exactly what trips the prose-only rules:
  - E15 "Dallas" fails in C11, C13 and C14.
  - E10 "Minneapolis" fails in C11.
  - E03 "ERA5" fails in C15 and in every Anthropic setup turn.

  These are mostly evaluation defects or the E15 instruction conflict, not model errors.
- **Haiku MEDIUM worse than LOW and HIGH.** This is noise in the composition, not an effort-specific defect:
  - C11's four failures: one ED (E10), one instruction conflict (E15), two omissions (no E01 cross-check, no E07 facility list).
  - Under A/B, C11 rises to 13/14. LOW (15) and HIGH (16) don't change because their failures are genuine (C10 E03) or absent.
  - With n = 1, the C11–C12 gap (2 cases under B) is within run-to-run variation. Nothing in the settings differs except `anthropic_effort`.

### 3c. E01, E02, E05 and E10: unfair rejection of valid metrics, or penalties for not repeating component content

- **E01.**
  - Rejecting the C4 snow/freezing-days ordering is an evaluation defect (R4).
  - The "physical/asset" mention fails in C4, C11 and C15. Each of those answers is a correct, labelled Disruption Exposure answer that never mentions the building-loss dimension.
  - The case requires the two dimensions to be distinguished "at least as a caveat" (the D8 headline insight). The instructions only say "say so when the dimensions disagree", which you can't know without checking both.
  - **Two readings:**
    - Instruction gap: add I4 ("for ranking questions, cross-check the other dimension in one sentence").
    - Model limitation: the 11 of 14 E01 runs that passed did this unprompted.
  - Either way, the rule itself reflects an approved product intent (D8) and should stay.
- **E02.**
  - Hurricane category vs per-hazard HRCN: ED (S3).
  - Merged Flood category: not a valid substitute, because it hides the 20× coastal gap. It is systematic on flash-lite (C2, C4, C7, X1×2); AII, fix I1.
  - Frequency-only per hazard: defensible but misses the divergence on coastal flooding (R5, disputed).
  - No Anthropic config failed E02.
- **E05 (new).**
  - Sonnet LOW compared hail **frequency**: Dallas 8.92 > Denver 8.29 (research AFREQ), the opposite order to the hail **loss rate** (Denver 0.0518 > Dallas 0.0292).
  - After "Why is the Dallas hub's weather **disruption** risk high?", frequency is the instruction-mandated dimension. The answer is correct, grounded, and also states the index comparison.
  - The rule accepts only `building_loss_rate` HAIL. That is the same E01-versus-E02 inconsistency, so ED (disputed), fix R6.
- **E10.** Yes, correct answers are penalised for not repeating component content: C4, C7 and C11 (bar chart). Fix R2.

## 4. Proposed corrections (all need owner approval)

### Scorer and runner

- **S1:** strip `*` emphasis before narrative-number matching. Keep the forbidden patterns on the raw text as well, and do not strip `_` (the FEMA field patterns depend on it).
  - Very low risk.
  - Flips E09 in C5, C6 and C14.
- **S2:** make reports complete:
  - keep `output_repair` events whose status is "rejected";
  - save per-run model-message excerpts;
  - save each component's `top_n`, hub filter and exclusion list;
  - save all evidence cells, not only the first column.

  Report names are already unique (commit a25d525). Without S2, the Sonnet loop and the C2/C7 blank answers can't be fully diagnosed.
- **S3:** a single-hazard category counts as equal to its hazard (Hurricane = HRCN, Heat = HWAV). Low risk.

### Rules (`product_cases.json`)

- **R1:** E03 accepts `modell?ed|reanalysis`. Low risk; flips E03 in C5 and C6.
- **R1b (new, disputed):** E03's "ERA5" is satisfied when the answer says modelled/reanalysis **and** the run displays the MODELLED_WEATHER limitation (which names Open-Meteo ERA5).
  - Medium-low risk: the "modelled, not station" disclosure stays required in prose, and only the dataset name may come from the Sources/Limitations panel (QA-05).
  - The opposing view: the instruction literally says "modelled ERA5 reanalysis… say so".
  - Flips C15 E03 and the Anthropic setup turns. Negative examples (C10 and C7 setups) still fail.
- **R2:** E10's "Minneapolis" is also satisfied by a displayed Severe Storm ranking component with Minneapolis in its top 3. Low-medium risk; flips C4, C7, C11 and X1 E10#2.
- **R3:** extend D64 to the hub name in E15 (a displayed "Not ranked" row for Dallas with 29 satisfies `must_mention` and the "dallas" mention).
  - Medium risk: the near-miss insight would live only in the table.
  - Flips C5, C9, C11, C13 and C14.
  - Alternative: fix I2 instead.
- **R4:** E01 accepts freezing days for 2025 (golden order Minneapolis 134 > Detroit 113 > Chicago 104 > St. Louis 82) and multi-year snow/freezing windows (structural). No case flips.
- **R5 (disputed):** E02 becomes metric-dependent (frequency relations HRCN Miami > Houston, IFLD Houston > Miami, CFLD Houston > Miami); the merged Flood figure is never accepted. Flips C4 E02. I prefer I1.
- **R6 (new, disputed):** E05 becomes metric-dependent for hail.
  - Building-loss rate: Denver > Dallas (as now).
  - Hazard frequency: Dallas > Denver (8.9224 vs 8.2909, from research AFREQ).
  - The aggregate-index pairwise and the "hail" mention stay.
  - Medium risk: an answer would pass without "Denver has the highest hail damage rate of the 8".
  - Flips C13 E05. Negative examples (C2 E05, X2 E05#2) still fail.

### Agent instructions

- **I1:** when a category combines hazards (Flood = Inland + Coastal Flooding), give the per-hazard values and say when they diverge. Also extend the "request one hazard at a time" message with an example.
- **I2:** resolve the E15 conflict between "don't restate excluded hubs" (lines 285–286) and "name the excluded hubs" (lines 358–359). For example: "name in prose only a hub that narrowly missed the threshold". Strong evidence: Sonnet LOW's "the table shows … the hubs that were filtered out" follows line 285 exactly.
- **I3 (optional):** reinforce `premise_check` (flash-lite E04).
- **I4:** for ranking questions, cross-check the other D8 dimension in one sentence. Affects E01 in C4, C11 and C15.
- **I5 (new, for the Sonnet loop):**
  - Say: "A rank or position in a ranking result you already hold is reported: cite it; never re-call a tool with the same arguments."
  - Soften the grounding repair hint "call rank_hubs" to "cite the existing ranking or call rank_hubs once".
  - Low risk.

### Product / harness

- **P1:** a single output repair wipes the whole answer (C2 E10, C7 E02). Decide after S2.
- **P2:** the 90 s deadline is kept; gemini-3.8-flash can't meet it.
- **P3 (new):** within one run, a repeated identical tool call should return a short notice instead of the full payload. For example: "Already retrieved in this run as E1 (same arguments); answer from it, do not call it again." Optionally stop the run after N identical calls. Tool-level, provider-neutral, low risk.

  Do **not** solve this by raising `request_limit`: that would hide the loop and multiply Sonnet's cost.
- **P4 (low priority):** reject (one repair) a final answer that has no evidence and announces a fetch ("I need to pull…", "let me retrieve…") for a data question.

**Numbers.** No wrong number was found in any failed answer. I checked:
- Flood category sums.
- Detroit's ice-storm share of 82.1 % (82.147).
- Denver's hail share of 77.8 % (77.77).
- C4's EAL total.
- Hail AFREQ for Dallas and Denver.
- Exclusion reasons.

No product defect in the numbers or grounding is confirmed. The Sonnet loop is a harness/instruction interaction (P3/I5).

## 5. Missing evidence

- **C8 (3.5-flash-lite HIGH):** the JSON and Markdown reports were overwritten, and the temp DB is gone.
  - Only the console output survives: 11/16, with failures on E03, E04, E07, E09 and E15 but no rule details. It can't be classified.
  - E02 passed in this config.
- **C9 (3.8-flash LOW):** stopped by the owner. Rescored offline from the DB copy: 12 of 15 run turns pass under current rules; E16 never ran. Source-request counts are unknown.
- **Anthropic configs:** the temp DBs (`evals-7_puur0w`, `evals-3vtjqf_a`, `evals-7jopf_8_`, `evals-qavxleot`, `evals-i0u6ktfa`, `evals-l86ia99u`) are gone. Model messages and rejected outputs were never saved, so the Sonnet-loop mechanism is inferred from tool-call sequences.
- **All configs:**
  - Component view details were not saved; R2/R3 infer exclusions from `Matrix.excluded`.
  - Only the first evidence column is saved.
  - Research has no goldens for 2021–2025.
- **The D64 hydrogen rerun:** no report exists. C1's 16/16 is my offline rescoring.
- **The recheck now running** (two candidates, repeats 2) is not included; it will be audited when its reports arrive.

## 6. What changes the model recommendation picture

- **Penalised by evaluation defects only:**
  - gemini-3.6-flash MEDIUM: 16/16 under A ($0.51, median 19 s).
  - claude-haiku-5-5 HIGH: already 16/16 ($0.03, median 11 s; evaluation only under D67).
- **Near-perfect under A or B:**
  - gemini-3.6-flash LOW: 15/16 under A, 16/16 under B.
  - gemini-3.1-flash-lite HIGH: 15/16.
  - claude-haiku-5-5 LOW: 15/16. Its one failure is genuine (the tool-less E03).
- **Sonnet 5.5:** penalised by a Sonnet-specific loop that our instructions and harness provoke, at both effort levels. With P3/I5 the loop would most likely be fixed, but that is unverified and needs a rerun. Its non-loop failures are mostly evaluation defects or the E15 conflict.

  At about $1 per suite, it is the most expensive config and gains nothing in quality over Haiku HIGH.
- **Opus 5.5 LOW:**
  - 14/16 now, 15 with R1b.
  - Its remaining E01 failure is the instruction gap (I4).
  - Cost $0.86.
- **gemini-3.5-flash-lite default (D65):** gets no relief; all 4 of its failures are genuine.
- **gemini-3.8-flash** (the D66 default): limited by the deadline (latency), not by quality.
- **Caveat:**
  - n = 1 per case; a difference of one or two cases is noise (compare Haiku LOW, MEDIUM and HIGH).
  - Any model change needs owner approval, and Anthropic is evaluation-only under D67.
  - Rerun shortlisted configs with `--repeats ≥ 2` after S1, S2, R1, R2 and (if approved) R3/I2 and P3/I5.
