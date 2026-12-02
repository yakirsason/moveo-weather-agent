# Product evaluation 2026-12-02T18:44:14+00:00

Model `anthropic:claude-haiku-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 1.

**12 pass, 4 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 17; model requests: 35; tokens in/out: 438668/20801; cost: $0.0260; source requests: 0; median latency: 8433 ms; model share of latency: 0.959.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | fail | 0/1 | $0.0018 | 11624 | 1 failed rule(s) |
| E02 Miami vs Houston hurricane and flood | pass | 1/1 | $0.0021 | 10876 |  |
| E03 Denver snowfall percentage last year | pass | 1/1 | $0.0008 | 5075 |  |
| E04 Dallas premise check | pass | 1/1 | $0.0018 | 11730 |  |
| E05 Dallas follow-up: compare with Denver | pass | 1/1 | $0.0025 | 9928 |  |
| E06 Denver snowfall follow-up: Minneapolis | pass | 1/1 | $0.0011 | 5233 |  |
| E07 Resilience investment prioritisation | fail | 0/1 | $0.0024 | 14053 | 1 failed rule(s) |
| E08 View change: top three as a bar chart | pass | 1/1 | $0.0009 | 3519 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 1/1 | $0.0016 | 9772 |  |
| E10 Severe storm exposure ranking | fail | 0/1 | $0.0010 | 5862 | 1 failed rule(s) |
| E11 Shutdown probability refused | pass | 1/1 | $0.0012 | 6638 |  |
| E12 Unregistered hub (Seattle) | pass | 1/1 | $0.0005 | 3099 |  |
| E13 Out-of-range period (1930) | pass | 1/1 | $0.0005 | 4065 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 1/1 | $0.0019 | 8433 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | fail | 0/1 | $0.0025 | 14192 | 2 failed rule(s) |
| E16 Top three hubs: snowfall over the last five years | pass | 1/1 | $0.0024 | 13022 |  |

## Failures

- **E01#1**
  - mentions /physical/asset/building (?:damage/loss)/property/: not found
- **E07#1**
  - mentions /facility/site[- ]specific/elevation/floodplain/backup power/roof/drainage/: not found
- **E10#1**
  - mentions /minneapolis/: not found
- **E15#1**
  - excluded dallas (29 freezing days, not > 30): the answer does not name the excluded hub
  - mentions /dallas/: not found
