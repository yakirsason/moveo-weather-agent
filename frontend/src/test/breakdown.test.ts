// D74 U19: a breakdown is compact by default (the top four hazards with a value) and shows every hazard when
// expanded; rows are the evidence's own, in its order. CSV parity is unaffected (csv-parity.test.ts compares
// the component's cells, which do not change).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Cell } from '../api/client.ts'
import { BREAKDOWN_TOP, breakdownRows } from '../display.ts'

const p = (label: string, cell: Cell) => ({ label, cell })
const points = [
  p('Inland Flooding', { value: 0.13, status: 'value' }),
  p('Hurricane', { value: 0.051, status: 'value' }),
  p('Coastal Flooding', { value: null, status: 'not_applicable' }),
  p('Tornado', { value: 0.0075, status: 'value' }),
  p('Cold Wave', { value: null, status: 'insufficient_data' }),
  p('Hail', { value: 0, status: 'zero' }),
  p('Strong Wind', { value: 0.0004, status: 'value' }),
  p('Heat Wave', { value: null, status: 'unavailable' }),
]

test('collapsed by default: the first four hazards that hold a value, in evidence order', () => {
  const shown = breakdownRows(points, false)
  assert.equal(shown.length, BREAKDOWN_TOP)
  assert.deepEqual(
    shown.map((r) => r.label),
    ['Inland Flooding', 'Hurricane', 'Tornado', 'Hail'],
  )
  assert.equal(shown[0], points[0]) // the same objects: nothing recomputed
})

test('expanded: every hazard, including not-applicable and missing rows, in evidence order', () => {
  assert.deepEqual(breakdownRows(points, true), points)
})

test('a short breakdown shows everything either way', () => {
  const short = points.slice(0, 2)
  assert.deepEqual(breakdownRows(short, false), short)
})
