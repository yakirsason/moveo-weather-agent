import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ResolvedTable } from '../api/client.ts'
import {
  columnText,
  componentTitle,
  dateRange,
  metricLabel,
  niceTicks,
  periodText,
  rankText,
  subtitleParts,
} from '../display.ts'
import { formatShare } from '../format.ts'

test('periods read as words, not ISO ranges', () => {
  assert.equal(periodText('2025-01-01', '2025-12-31'), '2025')
  assert.equal(periodText('2021-01-01', '2025-12-31'), '2021–2025')
  assert.equal(periodText('2024-02-01', '2024-02-29'), 'Feb 2024')
  assert.equal(periodText('2026-01-01', '2026-12-01'), '1 Jan – 1 Dec 2026')
  assert.equal(dateRange('2025-12-15', '2026-01-03'), '15 Dec 2025 – 3 Jan 2026')
  assert.equal(dateRange('2026-03-04', '2026-03-04'), '4 Mar 2026')
})

test('column labels split into metric and readable period', () => {
  const ytd = {
    label: 'Snow days — 2026-01-01..2026-12-01',
    period: { start: '2026-01-01', end: '2026-12-01' },
  }
  assert.equal(metricLabel(ytd), 'Snow days')
  assert.equal(columnText(ytd), 'Snow days, 1 Jan – 1 Dec 2026')
  assert.equal(columnText(ytd, { withPeriod: false }), 'Snow days')
  const fema = { label: 'Building loss rate - Hurricane', period: null }
  assert.equal(metricLabel(fema), 'Building loss rate - Hurricane')
  assert.equal(columnText(fema), 'Building loss rate - Hurricane')
})

test('titles name the period only when columns differ in period', () => {
  const column = {
    key: 'snowfall_percentage:2021-2025',
    label: 'Snow-day share — 2021-2025',
    unit: '%',
    decimals: 2,
    period: { start: '2021-01-01', end: '2025-12-31' },
  }
  const base = { type: 'table', title: column.label, evidence_id: 'E1', columns: [column] }
  const series = { ...base, matrix_kind: 'time_series', rows: [] } as unknown as ResolvedTable
  const ranking = { ...base, matrix_kind: 'ranking', rows: [] } as unknown as ResolvedTable
  assert.equal(componentTitle(series), 'Snow-day share')
  assert.equal(componentTitle(ranking), 'Snow-day share')
  const other = {
    ...column,
    key: 'snowfall_percentage:2024',
    label: 'Snow-day share — 2024',
    period: { start: '2024-01-01', end: '2024-12-31' },
  }
  const twoPeriods = {
    ...base,
    title: `${column.label}, ${other.label}`,
    columns: [column, other],
    matrix_kind: 'comparison',
    rows: [],
  } as unknown as ResolvedTable
  assert.equal(componentTitle(twoPeriods), 'Snow-day share, 2021–2025, Snow-day share, 2024')
})

test('subtitle parts with ISO ranges in words', () => {
  assert.deepEqual(subtitleParts('% | 2025-01-01 to 2025-12-31 | Open-Meteo ERA5'), [
    '%',
    '1 Jan – 31 Dec 2025',
    'Open-Meteo ERA5',
  ])
  assert.deepEqual(subtitleParts(null), [])
})

test('axis ticks are round numbers that cover the data', () => {
  assert.deepEqual(niceTicks(0, 260), [0, 100, 200, 300])
  assert.deepEqual(niceTicks(0, 0.189), [0, 0.05, 0.1, 0.15, 0.2])
  assert.deepEqual(niceTicks(0, 12.3), [0, 5, 10, 15])
  assert.deepEqual(niceTicks(-3, 8), [-5, 0, 5, 10])
  assert.deepEqual(niceTicks(0, 0), [0, 1])
})

test('D50: ranks among hubs and shares of the index read plainly', () => {
  assert.equal(rankText({ rank: 1, of: 8, tied_with: [] }), '1st of 8 hubs')
  assert.equal(rankText({ rank: 2, of: 8, tied_with: ['miami'] }), 'tied 2nd of 8 hubs')
  assert.equal(rankText({ rank: null, of: 7, tied_with: [] }), null)
  assert.equal(formatShare(0.6174), '62%')
  assert.equal(formatShare(0.003), '<1%') // a real but tiny share is never shown as 0%
  assert.equal(formatShare(0), '0%')
})
