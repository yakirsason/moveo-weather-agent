// D74 U17: the Analysis trace shows a readable line per tool call; the JSON arguments stay under "Details".
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ResolvedTable } from '../api/client.ts'
import { argumentSummary, traceNames } from '../traceSummary.ts'

const components = [
  {
    hub_names: { miami: 'Miami, FL', houston: 'Houston, TX' },
    rows: [],
    columns: [
      { key: 'maximum_wind_gust:2021-01-01..2025-12-31', label: 'Maximum wind gust — 2021–2025' },
      { key: 'building_loss_rate:HRCN', label: 'Building loss rate - Hurricane' },
      { key: 'hazard_frequency:HRCN', label: 'Hurricane frequency' },
    ],
  },
] as unknown as Pick<ResolvedTable, 'columns' | 'rows' | 'hub_names'>[]
const names = traceNames(components)

test('a comparison reads as hubs, metric, period and grouping', () => {
  const args = JSON.stringify({
    hubs: { hub_ids: ['miami', 'houston'] },
    metrics: [{ metric_id: 'maximum_wind_gust', period: { relative: 'last_n_years', n: 5 } }],
    group_by: 'year',
  })
  assert.equal(
    argumentSummary('compare_hubs', args, names),
    'Miami, Houston · Maximum wind gust · last 5 years · by year',
  )
})

test('hazard metrics, explicit periods, filters and limits are named in words', () => {
  const ranking = JSON.stringify({
    metric: { metric_id: 'building_loss_rate', hazard: 'HRCN' },
    hubs: {
      region: 'South',
      filters: [
        {
          metric: {
            metric_id: 'freezing_days',
            period: { start: '2025-01-01', end: '2025-12-31' },
          },
          op: 'gt',
          value: 30,
        },
      ],
    },
    limit: 3,
    order: 'asc',
  })
  assert.equal(
    argumentSummary('rank_hubs', ranking, names),
    'South hubs · where Freezing days (2025) > 30 · Building loss rate - Hurricane · top 3 · lowest first',
  )
  const mixed = JSON.stringify({
    hubs: { hub_ids: ['st_louis'] },
    metrics: [
      { metric_id: 'total_snowfall', period: { start: '2024-01-01', end: '2024-12-31' } },
      { metric_id: 'total_snowfall', period: { relative: 'year_to_date' } },
    ],
  })
  // An id the run does not name is made readable, never shown raw.
  assert.equal(
    argumentSummary('compare_hubs', mixed, names),
    'St louis · Total snowfall (2024), Total snowfall (year to date)',
  )
})

test('other tools, unreadable arguments and unknown tools', () => {
  assert.equal(
    argumentSummary('analyze_hub', '{"hub_id": "houston"}', names),
    'Houston · hazard breakdown',
  )
  assert.equal(argumentSummary('get_hubs', '{}', names), 'all hubs')
  assert.equal(argumentSummary('get_metrics', '{}', names), 'metric catalog')
  assert.equal(argumentSummary('compare_hubs', '{"hubs": {"hub_ids": ["mia', names), null) // cut
  assert.equal(argumentSummary('some_new_tool', '{"a": 1}', names), null)
  assert.equal(argumentSummary('get_hubs', null, names), null)
})
