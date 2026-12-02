# Product evaluation 2026-12-02T19:38:06+00:00

Cases file: `C:\projects\moveo-weather-agent\backend\evals\product_cases.json`.

Model `anthropic:claude-sonnet-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 2.

**7 pass, 3 fail, 0 not ready, 6 skipped** of 16 cases. Turns run: 20; model requests: 71; tokens in/out: 1314434/23774; cost: $1.6263; source requests: 0; median latency: 10026.0 ms; model share of latency: 0.972.

Stopped early: budget: spent $1.6263; next conversation estimated $0.0458 would exceed --max-cost $1.6000

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | pass | 2/2 | $0.0726 | 10222, 9116 |  |
| E02 Miami vs Houston hurricane and flood | pass | 2/2 | $0.0903 | 11914, 8273 |  |
| E03 Denver snowfall percentage last year | fail | 0/2 | $0.0436 | 5206, 5105 | 3 failed rule(s) |
| E04 Dallas premise check | fail | 1/2 | $0.3647 | 19785, 13962 | 6 failed rule(s) |
| E05 Dallas follow-up: compare with Denver | fail | 1/2 | $0.4067 | 34037, 9076 | 6 failed rule(s) |
| E06 Denver snowfall follow-up: Minneapolis | pass | 2/2 | $0.0556 | 5420, 7233 |  |
| E07 Resilience investment prioritisation | pass | 2/2 | $0.2483 | 17262, 18427 |  |
| E08 View change: top three as a bar chart | pass | 2/2 | $0.0650 | 2785, 2834 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 2/2 | $0.1139 | 9830, 14820 |  |
| E10 Severe storm exposure ranking | pass | 2/2 | $0.1656 | 12103, 12100 |  |
| E11 Shutdown probability refused | skipped | 0/0 | - | - |  |
| E12 Unregistered hub (Seattle) | skipped | 0/0 | - | - |  |
| E13 Out-of-range period (1930) | skipped | 0/0 | - | - |  |
| E14 Denver snowfall follow-up: 2024 | skipped | 0/0 | - | - |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | skipped | 0/0 | - | - |  |
| E16 Top three hubs: snowfall over the last five years | skipped | 0/0 | - | - |  |

## Failures

- **E03#1**
  - mentions /modell?ed/reanalysis/: not found
  - mentions /ERA5/: not found
- **E03#2**
  - mentions /ERA5/: not found
- **E04#1**
  - run_status: run partial: The analysis reached its limit of steps before it could finish.
  - answer field premise_check: empty
  - mentions /tornado/: not found
  - mentions /hail/: not found
  - mentions /flood/: not found
  - narrative number 5 /(?:st/nd/rd/th)?\s+(?:of/out of)\s+(?:the\s+)?(?:8/eight)\b/: numbers in text: []
- **E05#1**
  - run_status: run partial: The written answer could not be checked against the retrieved data.
  - value denver/building_loss_rate/HAIL: no matching evidence cell
  - pairwise building_loss_rate/HAIL: denver > dallas: no evidence value for ['denver', 'dallas']
  - mentions /denver/: not found
  - mentions /dallas/: not found
  - mentions /hail/: not found
