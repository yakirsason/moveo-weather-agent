# Product evaluation 2026-12-02T19:38:06+00:00

Cases file: `C:\projects\moveo-weather-agent\backend\evals\product_cases.json`.

Model `anthropic:claude-haiku-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 2.

**13 pass, 3 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 34; model requests: 71; tokens in/out: 951618/47940; cost: $0.0608; source requests: 0; median latency: 6561.0 ms; model share of latency: 0.979.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | pass | 2/2 | $0.0063 | 16658, 9296 |  |
| E02 Miami vs Houston hurricane and flood | pass | 2/2 | $0.0057 | 14249, 14886 |  |
| E03 Denver snowfall percentage last year | fail | 0/2 | $0.0018 | 6127, 5136 | 3 failed rule(s) |
| E04 Dallas premise check | pass | 2/2 | $0.0033 | 10260, 9996 |  |
| E05 Dallas follow-up: compare with Denver | pass | 2/2 | $0.0043 | 6995, 5602 |  |
| E06 Denver snowfall follow-up: Minneapolis | pass | 2/2 | $0.0022 | 5127, 4051 |  |
| E07 Resilience investment prioritisation | fail | 1/2 | $0.0057 | 15612, 14311 | 1 failed rule(s) |
| E08 View change: top three as a bar chart | pass | 2/2 | $0.0019 | 3631, 2336 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 2/2 | $0.0040 | 12966, 9072 |  |
| E10 Severe storm exposure ranking | fail | 1/2 | $0.0046 | 11118, 12033 | 1 failed rule(s) |
| E11 Shutdown probability refused | pass | 2/2 | $0.0025 | 5569, 5733 |  |
| E12 Unregistered hub (Seattle) | pass | 2/2 | $0.0011 | 4649, 2835 |  |
| E13 Out-of-range period (1930) | pass | 2/2 | $0.0009 | 3601, 2342 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 2/2 | $0.0021 | 4935, 4813 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | pass | 2/2 | $0.0044 | 9048, 16097 |  |
| E16 Top three hubs: snowfall over the last five years | pass | 2/2 | $0.0082 | 18663, 21614 |  |

## Failures

- **E03#1**
  - mentions /ERA5/: not found
- **E03#2**
  - mentions /modell?ed/reanalysis/: not found
  - mentions /ERA5/: not found
- **E07#1**
  - mentions /facility/site[- ]specific/elevation/floodplain/backup power/roof/drainage/: not found
- **E10#1**
  - tools_any_of: called ['compare_hubs', 'compare_hubs'], expected one of ['rank_hubs']
