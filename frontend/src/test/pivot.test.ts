// D74 U18: a period-grouped table with one metric is shown hubs × periods. The cells are the component's own
// (nothing computed), missing data keeps its status (D10), and anything that is not a plain series keeps the
// long layout. The CSV is unchanged (long format): csv-parity.test.ts compares per cell.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Cell, ResolvedTable } from '../api/client.ts'
import { MAX_PIVOT_PERIODS, periodPivot } from '../display.ts'
import { formatCell } from '../format.ts'

const column = { key: 'total_precipitation', label: 'Total precipitation', unit: 'mm', decimals: 1 }
const v = (value: number): Cell => ({ value, status: 'value' })
const row = (hub: string, period: string, cell: Cell, extra: object = {}) => ({
  hub_id: hub.toLowerCase(),
  hub_name: `${hub}, XX`,
  period_label: period,
  cells: { total_precipitation: cell },
  ...extra,
})
type Table = Pick<ResolvedTable, 'columns' | 'rows' | 'matrix_kind'>
const table = (rows: object[], columns: object[] = [column]) =>
  ({ matrix_kind: 'time_series', columns, rows }) as unknown as Table

test('one row per hub and one column per period, in evidence order, with the same cells', () => {
  const insufficient: Cell = { value: null, status: 'insufficient_data' }
  const partial: Cell = {
    value: 811.2,
    status: 'value',
    coverage: { valid_days: 300, expected_days: 365 },
  }
  const component = table([
    row('Chicago', '2021', v(900.04)),
    row('Chicago', '2022', partial),
    row('Detroit', '2021', insufficient),
    row('Detroit', '2022', v(0)),
  ])
  const pivot = periodPivot(component)
  assert.ok(pivot)
  assert.deepEqual(pivot.periods, ['2021', '2022'])
  assert.deepEqual(
    pivot.hubs.map((h) => h.hub_name),
    ['Chicago, XX', 'Detroit, XX'],
  )
  // the very same cell objects: status and coverage travel with them
  assert.equal(pivot.hubs[0].cells[1], component.rows[1].cells.total_precipitation)
  assert.deepEqual(
    pivot.hubs.map((h) => h.cells.map((c) => formatCell(c, column))),
    [
      ['900.0', '811.2'],
      ['Insufficient data', '0.0'],
    ],
  )
})

test('a hub without a row for a period gets no cell ("—"), never 0', () => {
  const pivot = periodPivot(
    table([
      row('Chicago', '2021', v(1)),
      row('Chicago', '2022', v(2)),
      row('Detroit', '2022', v(3)),
    ]),
  )
  assert.ok(pivot)
  assert.equal(pivot.hubs[1].cells[0], undefined)
  assert.equal(formatCell(pivot.hubs[1].cells[0], column), '—')
})

test('anything other than a plain one-metric series keeps the long layout', () => {
  const two = [column, { ...column, key: 'freezing_days', label: 'Freezing days' }]
  assert.equal(periodPivot(table([row('Chicago', '2021', v(1))], two)), null) // two metrics
  assert.equal(periodPivot(table([{ ...row('Chicago', '2021', v(1)), period_label: null }])), null)
  assert.equal(periodPivot(table([row('Chicago', '2021', v(1), { rank: 1 })])), null)
  assert.equal(periodPivot(table([row('Chicago', '2021', v(1), { hazard: 'HRCN' })])), null)
  assert.equal(
    periodPivot(table([row('Chicago', '2021', v(1)), row('Chicago', '2021', v(2))])),
    null,
  )
  const many = Array.from({ length: MAX_PIVOT_PERIODS + 1 }, (_, i) =>
    row('Chicago', `P${i}`, v(i)),
  )
  assert.equal(periodPivot(table(many)), null)
  assert.equal(periodPivot(table([])), null)
})
