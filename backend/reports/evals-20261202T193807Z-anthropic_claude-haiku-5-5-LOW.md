# Product evaluation 2026-12-02T19:38:07+00:00

Cases file: `C:\projects\moveo-weather-agent\backend\evals\product_cases.json`.

Model `anthropic:claude-haiku-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 2.

**10 pass, 6 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 34; model requests: 68; tokens in/out: 905696/29904; cost: $0.0490; source requests: 0; median latency: 6025.5 ms; model share of latency: 0.971.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | fail | 1/2 | $0.0048 | 7987, 10483 | 1 failed rule(s) |
| E02 Miami vs Houston hurricane and flood | pass | 2/2 | $0.0049 | 11607, 11771 |  |
| E03 Denver snowfall percentage last year | fail | 0/2 | $0.0017 | 4943, 5715 | 3 failed rule(s) |
| E04 Dallas premise check | pass | 2/2 | $0.0026 | 6460, 6017 |  |
| E05 Dallas follow-up: compare with Denver | pass | 2/2 | $0.0041 | 5806, 5498 |  |
| E06 Denver snowfall follow-up: Minneapolis | fail | 0/2 | $0.0008 | 2226, 2039 | 10 failed rule(s) |
| E07 Resilience investment prioritisation | fail | 0/2 | $0.0042 | 15110, 7915 | 3 failed rule(s) |
| E08 View change: top three as a bar chart | pass | 2/2 | $0.0018 | 2670, 2044 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 2/2 | $0.0025 | 6034, 6988 |  |
| E10 Severe storm exposure ranking | fail | 1/2 | $0.0049 | 11547, 8183 | 1 failed rule(s) |
| E11 Shutdown probability refused | pass | 2/2 | $0.0009 | 2499, 2936 |  |
| E12 Unregistered hub (Seattle) | pass | 2/2 | $0.0008 | 1953, 2389 |  |
| E13 Out-of-range period (1930) | pass | 2/2 | $0.0009 | 2870, 2936 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 2/2 | $0.0030 | 7623, 6825 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | pass | 2/2 | $0.0040 | 8346, 9056 |  |
| E16 Top three hubs: snowfall over the last five years | fail | 1/2 | $0.0054 | 9995, 13666 | 1 failed rule(s) |

## Failures

- **E01#2**
  - mentions /physical/asset/building (?:damage/loss)/property/: not found
- **E03#1**
  - mentions /ERA5/: not found
- **E03#2**
  - mentions /modell?ed/reanalysis/: not found
  - mentions /ERA5/: not found
- **E06#1**
  - tools_any_of: 0 successful tool calls < 1
  - evidence any snowfall_percentage/snowfall_days ['minneapolis'] 2025-01-01..2025-12-31: E1: hubs ['minneapolis'] missing
  - value minneapolis/snowfall_percentage@2025-01-01..2025-12-31: no matching evidence cell
  - coverage minneapolis/snowfall_percentage@2025-01-01..2025-12-31 = 365/365: evidence coverage missing
  - narrative number 14.24657534 /%/percent/per ?cent/: numbers in text: ['2025']
- **E06#2**
  - tools_any_of: 0 successful tool calls < 1
  - evidence any snowfall_percentage/snowfall_days ['minneapolis'] 2025-01-01..2025-12-31: no evidence in the run
  - value minneapolis/snowfall_percentage@2025-01-01..2025-12-31: no matching evidence cell
  - coverage minneapolis/snowfall_percentage@2025-01-01..2025-12-31 = 365/365: evidence coverage missing
  - narrative number 14.24657534 /%/percent/per ?cent/: numbers in text: ['2025']
- **E07#1**
  - tools_any_of: called ['compare_hubs'], expected one of ['rank_hubs']
  - mentions /facility/site[- ]specific/elevation/floodplain/backup power/roof/drainage/: not found
- **E07#2**
  - mentions /facility/site[- ]specific/elevation/floodplain/backup power/roof/drainage/: not found
- **E10#2**
  - tools_any_of: called ['compare_hubs', 'compare_hubs'], expected one of ['rank_hubs']
- **E16#1**
  - component line_chart: components ['bar_chart', 'table']
