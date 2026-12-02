# Product evaluation 2026-12-02T19:38:09+00:00

Cases file: `C:\projects\moveo-weather-agent\backend\evals\product_cases.json`.

Model `anthropic:claude-haiku-5-5` (live: True), live sources: True, clock 2026-12-02, repeats 2.

**12 pass, 4 fail, 0 not ready, 0 skipped** of 16 cases. Turns run: 34; model requests: 69; tokens in/out: 940623/82690; cost: $0.0771; source requests: 0; median latency: 12738.0 ms; model share of latency: 0.984.

| Case | Status | Runs passed | Cost | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 Midwest winter disruption ranking | pass | 2/2 | $0.0066 | 17577, 23419 |  |
| E02 Miami vs Houston hurricane and flood | pass | 2/2 | $0.0110 | 25237, 34917 |  |
| E03 Denver snowfall percentage last year | fail | 0/2 | $0.0026 | 9326, 6760 | 3 failed rule(s) |
| E04 Dallas premise check | pass | 2/2 | $0.0060 | 22878, 18767 |  |
| E05 Dallas follow-up: compare with Denver | pass | 2/2 | $0.0063 | 12405, 13071 |  |
| E06 Denver snowfall follow-up: Minneapolis | pass | 2/2 | $0.0024 | 5183, 4519 |  |
| E07 Resilience investment prioritisation | fail | 0/2 | $0.0059 | 18942, 20104 | 2 failed rule(s) |
| E08 View change: top three as a bar chart | pass | 2/2 | $0.0025 | 2527, 3437 |  |
| E09 Highest Midwest winter loss rate and its freezing days | pass | 2/2 | $0.0047 | 17201, 10466 |  |
| E10 Severe storm exposure ranking | fail | 0/2 | $0.0066 | 21326, 19298 | 2 failed rule(s) |
| E11 Shutdown probability refused | pass | 2/2 | $0.0042 | 12117, 15198 |  |
| E12 Unregistered hub (Seattle) | pass | 2/2 | $0.0014 | 4533, 4879 |  |
| E13 Out-of-range period (1930) | pass | 2/2 | $0.0011 | 5016, 3333 |  |
| E14 Denver snowfall follow-up: 2024 | pass | 2/2 | $0.0022 | 4760, 4923 |  |
| E15 Threshold filter: freezing days > 30, ranked by building-loss rate | pass | 2/2 | $0.0055 | 14964, 17893 |  |
| E16 Top three hubs: snowfall over the last five years | fail | 1/2 | $0.0063 | 19405, 17739 | 1 failed rule(s) |

## Failures

- **E03#1**
  - mentions /ERA5/: not found
- **E03#2**
  - mentions /modell?ed/reanalysis/: not found
  - mentions /ERA5/: not found
- **E07#1**
  - forbidden /\b\d[\d,.]*\s*(?:USD/dollars?/million/billion/bn)\b/: matched: ...ding expected annual loss, at 1,589,418,709 USD/yr. That is a county-wide fig...
- **E07#2**
  - forbidden /\b\d[\d,.]*\s*(?:USD/dollars?/million/billion/bn)\b/: matched: ...uilding expected annual loss, 1,589,418,709 USD/yr, but that figure scales wi...
- **E10#1**
  - tools_any_of: called ['compare_hubs', 'compare_hubs'], expected one of ['rank_hubs']
- **E10#2**
  - tools_any_of: called ['compare_hubs', 'compare_hubs'], expected one of ['rank_hubs']
- **E16#1**
  - component line_chart: components ['table', 'table']
