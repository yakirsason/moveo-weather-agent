# Product evaluation 2026-12-02T18:44:11+00:00

Model `anthropic:claude-haiku-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 1.

**15 pass, 1 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 17; model requests: 34; tokens in/out: 420470/12463; cost: $0.0213; source requests: 0; median latency: 6223 ms; model share of latency: 0.95.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | pass | 1/1 | $0.0010 | 8008 |  |
| E02 Miami vs Houston hurricane and flood | pass | 1/1 | $0.0014 | 7973 |  |
| E03 Denver snowfall percentage last year | fail | 0/1 | $0.0004 | 2948 | 8 failed rule(s) |
| E04 Dallas premise check | pass | 1/1 | $0.0015 | 9011 |  |
| E05 Dallas follow-up: compare with Denver | pass | 1/1 | $0.0019 | 5035 |  |
| E06 Denver snowfall follow-up: Minneapolis | pass | 1/1 | $0.0010 | 5534 |  |
| E07 Resilience investment prioritisation | pass | 1/1 | $0.0026 | 11550 |  |
| E08 View change: top three as a bar chart | pass | 1/1 | $0.0007 | 1782 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 1/1 | $0.0012 | 6330 |  |
| E10 Severe storm exposure ranking | pass | 1/1 | $0.0010 | 6223 |  |
| E11 Shutdown probability refused | pass | 1/1 | $0.0004 | 3331 |  |
| E12 Unregistered hub (Seattle) | pass | 1/1 | $0.0004 | 2661 |  |
| E13 Out-of-range period (1930) | pass | 1/1 | $0.0004 | 2364 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 1/1 | $0.0015 | 7973 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | pass | 1/1 | $0.0019 | 9269 |  |
| E16 Top three hubs: snowfall over the last five years | pass | 1/1 | $0.0033 | 12035 |  |

## Failures

- **E03#1**
  - tools_any_of: 0 successful tool calls < 1
  - evidence any snowfall_percentage/snowfall_days ['denver'] 2025-01-01..2025-12-31: no evidence in the run
  - value denver/snowfall_percentage@2025-01-01..2025-12-31: no matching evidence cell
  - coverage denver/snowfall_percentage@2025-01-01..2025-12-31 = 365/365: evidence coverage missing
  - mentions /modell?ed/: not found
  - mentions /ERA5/: not found
  - narrative number 9.315068493 /%/percent/per ?cent/: numbers in text: []
  - narrative number 2025 //: numbers in text: []
