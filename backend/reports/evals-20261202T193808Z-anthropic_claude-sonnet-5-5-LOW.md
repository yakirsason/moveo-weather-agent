# Product evaluation 2026-12-02T19:38:08+00:00

Cases file: `C:\projects\moveo-weather-agent\backend\evals\product_cases.json`.

Model `anthropic:claude-sonnet-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 2.

**5 pass, 3 fail, 0 not ready, 8 skipped** of 16 cases. Turns run: 16; model requests: 61; tokens in/out: 1225236/16488; cost: $1.5419; source requests: 0; median latency: 9292.0 ms; model share of latency: 0.974.

Stopped early: budget: spent $1.5419; next conversation estimated $0.0758 would exceed --max-cost $1.6000

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | pass | 2/2 | $0.0567 | 7903, 9530 |  |
| E02 Miami vs Houston hurricane and flood | pass | 2/2 | $0.0713 | 8899, 9268 |  |
| E03 Denver snowfall percentage last year | fail | 0/2 | $0.0827 | 9316, 8339 | 2 failed rule(s) |
| E04 Dallas premise check | fail | 0/2 | $0.4878 | 32117, 18578 | 7 failed rule(s) |
| E05 Dallas follow-up: compare with Denver | fail | 1/2 | $0.6765 | 35940, 22130 | 5 failed rule(s) |
| E06 Denver snowfall follow-up: Minneapolis | pass | 2/2 | $0.0517 | 5082, 4596 |  |
| E07 Resilience investment prioritisation | pass | 2/2 | $0.0756 | 9668, 9672 |  |
| E08 View change: top three as a bar chart | pass | 2/2 | $0.0397 | 2917, 2662 |  |
| E09 Highest Midwest winter loss rate and its freezing days | skipped | 0/0 | - | - |  |
| E10 Severe storm exposure ranking | skipped | 0/0 | - | - |  |
| E11 Shutdown probability refused | skipped | 0/0 | - | - |  |
| E12 Unregistered hub (Seattle) | skipped | 0/0 | - | - |  |
| E13 Out-of-range period (1930) | skipped | 0/0 | - | - |  |
| E14 Denver snowfall follow-up: 2024 | skipped | 0/0 | - | - |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | skipped | 0/0 | - | - |  |
| E16 Top three hubs: snowfall over the last five years | skipped | 0/0 | - | - |  |

## Failures

- **E03#1**
  - mentions /ERA5/: not found
- **E03#2**
  - mentions /ERA5/: not found
- **E04#1**
  - narrative number 5 /(?:st/nd/rd/th)?\s+(?:of/out of)\s+(?:the\s+)?(?:8/eight)\b/: numbers in text: ['8.9224', '1', '8', '2', '8', '0.1226', '8.9224', '8.2909', '6.4124', '0.9278', '1.6096', '4.6071', '5.8929', '0.0725', '0.5914', '0.0292', '0.0197', '2', '7', '0.000578']
- **E04#2**
  - run_status: run partial: The analysis reached its limit of steps before it could finish.
  - answer field premise_check: empty
  - mentions /tornado/: not found
  - mentions /hail/: not found
  - mentions /flood/: not found
  - narrative number 5 /(?:st/nd/rd/th)?\s+(?:of/out of)\s+(?:the\s+)?(?:8/eight)\b/: numbers in text: []
- **E05#2**
  - run_status: run partial: The analysis reached its limit of steps before it could finish.
  - pairwise building_loss_rate/HAIL: denver > dallas: no evidence value for ['dallas']
  - mentions /denver/: not found
  - mentions /dallas/: not found
  - mentions /hail/: not found
