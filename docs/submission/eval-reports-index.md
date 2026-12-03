# Evaluation reports index

Every compatibility and evaluation report in `backend/reports/`, grouped by round. Each `.json` has a Markdown twin (`.md`) with the per-case table and the failed rules. Values are copied from each report's `summary` (pass/fail are **cases** that passed every run; cost is the run's total estimated USD; median is the median turn latency). All product evaluations use the 16 cases of `backend/evals/product_cases.json`, clock 2026-12-02, live sources from a warm cache, and limits of 10 requests, 24 tool calls and 90 s, unless noted.

Holdout results are deliberately **not** listed: the holdout set and its reports are kept outside the repository (D71 records the result, 30/32). Methodology, interpretation and the explanation of each recent failure: [evaluation-summary.md](evaluation-summary.md); failure classification of rounds 1–2: [audit](../audit/eval-audit-2026-12-02.md).

## Compatibility checks (`python -m app.cli compat-check`, 4 scenarios)

| Report | Model | Thinking | Passed | Cost |
|---|---|---|---|---|
| `compat-20261202T115243Z.json` | google:gemini-4-hydrogen | default | 4/4 | $0.0206 |
| `compat-20261202T163932Z.json` | google:gemini-3.5-flash-lite | default | 4/4 | $0.0029 |
| `compat-20261202T173738Z.json` | google:gemini-3.5-flash-lite | default | 4/4 | $0.0030 |
| `compat-20261202T175453Z.json` | google:gemini-3.8-flash | MEDIUM | 4/4 | $0.0112 |
| `compat-20261202T201234Z.json` | google:gemini-3.6-flash | LOW | 4/4 | $0.0102 |

## Hydrogen: interim runs and the first acceptance run

| Report | Model | Thinking | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T133608Z.json` | google:gemini-4-hydrogen | default | 1 | 2 / 0 (E07, E09 only) | $0.0802 | 23.3 s | Early smoke run |
| `evals-20261202T161859Z.json` | google:gemini-4-hydrogen | default | 2 | 4 / 12 | $0.7591 | 6.4 s | **Not comparable:** from E04#2 on, HTTP 429 (Google spending cap); every run that reached the model passed |
| `evals-20261202T171841Z.json` | google:gemini-4-hydrogen | default | 1 | 14 / 2 | $1.1262 | 22.3 s | Both failures were rule conflicts, fixed by D64 |

## Flash-lite runs

| Report | Model | Thinking | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T164232Z.json` | google:gemini-3.5-flash-lite | default | 2 | 4 / 12 | $0.3484 | 4.2 s | Before the M8e fixes (D36 date false positive, D63 rules) |
| `evals-20261202T173743Z.json` | google:gemini-3.5-flash-lite | default | 1 | 12 / 4 | $0.1623 | 3.4 s | After M8e and D64 (D65 default at the time) |

## Model comparison, round 1 (Gemini, 1 run per case)

| Report | Model | Thinking | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T175503Z-gemini-3.8-flash-MEDIUM.json` | google:gemini-3.8-flash | MEDIUM | 1 | 14 / 2 | $0.5746 | 56.5 s | Application default (D66); E04, E07 hit the 90 s deadline |
| `evals-20261202T180019Z-gemini-3.5-flash-lite-MEDIUM.json` | google:gemini-3.5-flash-lite | MEDIUM | 1 | 13 / 3 | $0.1731 | 6.7 s | |
| `evals-20261202T180650Z-gemini-3.6-flash-LOW.json` | google:gemini-3.6-flash | LOW | 1 | 13 / 3 | $0.3897 | 10.2 s | |
| `evals-20261202T180651Z-gemini-3.1-flash-lite-HIGH.json` | google:gemini-3.1-flash-lite | HIGH | 1 | 14 / 2 | $0.1157 | 6.0 s | |
| `evals-20261202T180651Z-gemini-3.6-flash-MEDIUM.json` | google:gemini-3.6-flash | MEDIUM | 1 | 14 / 2 | $0.5089 | 19.4 s | |
| `evals-20261202T180650Z-gemini-3.5-flash-lite-HIGH.stdout.txt` (no JSON) | google:gemini-3.5-flash-lite | HIGH | 1 | 11 / 5 | $0.3027 | n/a | Console output only: the JSON was overwritten by a parallel run with the same timestamp (runner fixed) |
| `evals-20261202T180650Z-gemini-3.8-flash-LOW-partial-recovered.json` | google:gemini-3.8-flash | LOW | 1 | unscored | n/a | n/a | Stopped by the owner (too slow); turns recovered from the runner's temporary database, not scored |

## Claude round (Anthropic, evaluation only per D67; 1 run per case)

| Report | Model | Thinking | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T184411Z-anthropic_claude-haiku-5-5-LOW.json` | anthropic:claude-haiku-5-5 | LOW | 1 | 15 / 1 | $0.0213 | 6.2 s | |
| `evals-20261202T184414Z-anthropic_claude-haiku-5-5-MEDIUM.json` | anthropic:claude-haiku-5-5 | MEDIUM | 1 | 12 / 4 | $0.0260 | 8.4 s | |
| `evals-20261202T184414Z-anthropic_claude-haiku-5-5-HIGH.json` | anthropic:claude-haiku-5-5 | HIGH | 1 | 16 / 0 | $0.0295 | 11.0 s | Not stable over 2 runs (see recheck) |
| `evals-20261202T184414Z-anthropic_claude-sonnet-5-5-LOW.json` | anthropic:claude-sonnet-5-5 | LOW | 1 | 12 / 4 | $1.0124 | 8.2 s | Repeated-call loop hit the request limit (fixed by D69 P3) |
| `evals-20261202T184415Z-anthropic_claude-sonnet-5-5-MEDIUM.json` | anthropic:claude-sonnet-5-5 | MEDIUM | 1 | 12 / 4 | $1.0976 | 8.7 s | Same loop |
| `evals-20261202T184415Z-anthropic_claude-opus-5-5-LOW.json` | anthropic:claude-opus-5-5 | LOW | 1 | 14 / 2 | $0.8566 | 12.5 s | |

## Recheck of the two strongest candidates (2 runs per case)

| Report | Model | Thinking | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T184952Z-anthropic_claude-haiku-5-5-HIGH.json` | anthropic:claude-haiku-5-5 | HIGH | 2 | 11 / 5 | $0.0728 | 10.3 s | |
| `evals-20261202T184952Z-gemini-3.6-flash-MEDIUM.json` | google:gemini-3.6-flash | MEDIUM | 2 | 5 / 11 | $0.5134 | 6.6 s | **Invalid:** HTTP 429 (spending cap) from E09#2 on |

## Round 3: after D68/D69 (build `27b439c`, 2 runs per case)

Committed in `9eb6c35`. The default at the time (`gemini-3.8-flash` MEDIUM, D66) has no round-3 report; this round led to D71 (`gemini-3.6-flash` LOW).

| Report | Model | Thinking | Runs/case | Pass / fail / skipped | Cost | Median | Note |
|---|---|---|---|---|---|---|---|
| `evals-20261202T193806Z-gemini-3.5-flash-lite-MINIMAL.json` | google:gemini-3.5-flash-lite | MINIMAL | 2 | 11 / 5 / 0 | $0.3160 | 4.6 s | |
| `evals-20261202T193806Z-gemini-3.5-flash-lite-MEDIUM.json` | google:gemini-3.5-flash-lite | MEDIUM | 2 | 14 / 2 / 0 | $0.3368 | 7.3 s | |
| `evals-20261202T193806Z-gemini-3.1-flash-lite-HIGH.json` | google:gemini-3.1-flash-lite | HIGH | 2 | 10 / 6 / 0 | $0.1453 | 6.2 s | |
| `evals-20261202T193807Z-gemini-3.6-flash-LOW.json` | google:gemini-3.6-flash | LOW | 2 | 16 / 0 / 0 | $0.7336 | 12.3 s | |
| `evals-20261202T193807Z-anthropic_claude-haiku-5-5-LOW.json` | anthropic:claude-haiku-5-5 | LOW | 2 | 10 / 6 / 0 | $0.0490 | 6.0 s | |
| `evals-20261202T193806Z-anthropic_claude-haiku-5-5-MEDIUM.json` | anthropic:claude-haiku-5-5 | MEDIUM | 2 | 13 / 3 / 0 | $0.0608 | 6.6 s | |
| `evals-20261202T193809Z-anthropic_claude-haiku-5-5-HIGH.json` | anthropic:claude-haiku-5-5 | HIGH | 2 | 12 / 4 / 0 | $0.0771 | 12.7 s | |
| `evals-20261202T193808Z-anthropic_claude-sonnet-5-5-LOW.json` | anthropic:claude-sonnet-5-5 | LOW | 2 | 5 / 3 / 8 | $1.5419 | 9.3 s | **Incomplete:** stopped by its `--max-cost` budget ($1.60); 8 cases skipped |
| `evals-20261202T193806Z-anthropic_claude-sonnet-5-5-MEDIUM.json` | anthropic:claude-sonnet-5-5 | MEDIUM | 2 | 7 / 3 / 6 | $1.6263 | 10.0 s | **Incomplete:** stopped by its `--max-cost` budget ($1.60); 6 cases skipped |

## Default model after D71: regressions on the M12 builds (`gemini-3.6-flash` LOW)

| Report | Context | Runs/case | Pass / fail | Cost | Median | Note |
|---|---|---|---|---|---|---|
| `evals-20261202T230947Z-gemini-3.6-flash-LOW.json` | After M12a + M12c (D73, D75) | 1 | 15 / 1 | $0.2705 | 12.4 s | E02 (Flood category index instead of per-hazard values) |
| `evals-20261202T233956Z-gemini-3.6-flash-LOW.json` | D76 items 1–4 | 1 | 14 / 2 | $0.2687 | 10.0 s | E02 (coastal flooding not named), E03 (ERA5 not named; fixed by D76 item 5) |
| `evals-20261202T234447Z-gemini-3.6-flash-LOW.json` | E02, E03 after D76 item 5 | 2 | 1 / 1 | $0.0523 | 12.4 s | E03 2/2; E02 1/2 |
| `evals-20261202T235332Z-gemini-3.6-flash-LOW.json` | E01, E04, E05, E07, E10 after D76 item 6 | 1 | 5 / 0 | $0.1167 | 17.4 s | |
| `evals-20261203T013551Z-gemini-3.6-flash-LOW.json` | Full regression after merging D79 | 1 | 12 / 4 | $0.2115 | 9.6 s | E02 (metric choice), E04 (rank wording), E07 (money rule vs the D79 unit), E09 (one combined tool call) |
| `evals-20261203T014021Z-gemini-3.6-flash-LOW.json` | Rerun of the four, E07 rule fixed (`380c299`) | 2 | 2 / 2 | $0.1259 | 14.2 s | E04 2/2, E07 2/2; E02 0/2, E09 0/2 |
| `evals-20261203T022136Z-gemini-3.6-flash-LOW.json` | **Final regression** on the final answer logic (`59ed20c`; deployed build `87b9042` has the same backend code) | 1 | 14 / 2 | $0.2472 | 11.0 s | E02 (coastal flooding omitted), E07 (no-ROI rule matched a disclaimer); accepted by the owner |
