# Product evaluation 2026-12-02T18:44:15+00:00

Model `anthropic:claude-opus-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 1.

**14 pass, 2 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 17; model requests: 33; tokens in/out: 423725/14214; cost: $0.8566; source requests: 0; median latency: 12473 ms; model share of latency: 0.976.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | fail | 0/1 | $0.0447 | 12049 | 1 failed rule(s) |
| E02 Miami vs Houston hurricane and flood | pass | 1/1 | $0.0492 | 12473 |  |
| E03 Denver snowfall percentage last year | fail | 0/1 | $0.0290 | 7174 | 1 failed rule(s) |
| E04 Dallas premise check | pass | 1/1 | $0.0874 | 23482 |  |
| E05 Dallas follow-up: compare with Denver | pass | 1/1 | $0.1357 | 12917 |  |
| E06 Denver snowfall follow-up: Minneapolis | pass | 1/1 | $0.0381 | 16829 |  |
| E07 Resilience investment prioritisation | pass | 1/1 | $0.0480 | 13439 |  |
| E08 View change: top three as a bar chart | pass | 1/1 | $0.0259 | 3383 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 1/1 | $0.0784 | 16824 |  |
| E10 Severe storm exposure ranking | pass | 1/1 | $0.0588 | 12946 |  |
| E11 Shutdown probability refused | pass | 1/1 | $0.0501 | 15196 |  |
| E12 Unregistered hub (Seattle) | pass | 1/1 | $0.0141 | 4704 |  |
| E13 Out-of-range period (1930) | pass | 1/1 | $0.0141 | 4072 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 1/1 | $0.0428 | 8954 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | pass | 1/1 | $0.0424 | 11617 |  |
| E16 Top three hubs: snowfall over the last five years | pass | 1/1 | $0.0666 | 16695 |  |

## Failures

- **E01#1**
  - mentions /physical/asset/building (?:damage/loss)/property/: not found
- **E03#1**
  - mentions /ERA5/: not found
