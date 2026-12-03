// D74 U24 (in-cell bars) and U25 (ranks, shares and coverage in words): display only, from the evidence's
// own cells, ranks and shares; nothing here is a new number shown to the user.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Cell } from '../api/client.ts'
import { barWidths, ordinal, partialCoverageText, rankTitle, shareText } from '../display.ts'

const value = (v: number): Cell => ({ value: v, status: 'value' })

test('bar widths: each value relative to the largest in its column', () => {
  assert.deepEqual(barWidths([value(2), value(4), value(1)]), [0.5, 1, 0.25])
})

test('bar widths: no bar for missing, insufficient, not applicable, zero or negative (D10)', () => {
  const cells: (Cell | undefined)[] = [
    value(10),
    { value: null, status: 'insufficient_data' },
    { value: null, status: 'not_applicable' },
    { value: null, status: 'unavailable' },
    { value: 0, status: 'zero' },
    value(0),
    value(-3),
    undefined,
    value(5),
  ]
  assert.deepEqual(barWidths(cells), [1, null, null, null, null, null, null, null, 0.5])
})

test('bar widths: a column with no positive value has no bars', () => {
  assert.deepEqual(barWidths([value(0), { value: null, status: 'not_applicable' }]), [null, null])
  assert.deepEqual(barWidths([]), [])
})

test('ordinals', () => {
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 101, 111, 112].map(ordinal), [
    '1st',
    '2nd',
    '3rd',
    '4th',
    '11th',
    '12th',
    '13th',
    '21st',
    '22nd',
    '23rd',
    '101st',
    '111th',
    '112th',
  ])
})

test('a rank tooltip is a sentence, ties named', () => {
  const names = new Map([['miami', 'Miami, FL']])
  assert.equal(
    rankTitle({ rank: 3, of: 9, tied_with: [] }, 'Chicago', 'Inland Flooding', names),
    'Chicago ranks 3rd highest of the 9 active hubs with a value for Inland Flooding',
  )
  assert.equal(
    rankTitle({ rank: 2, of: 8, tied_with: ['miami'] }, 'Houston', 'Hurricane', names),
    'Houston ranks 2nd highest of the 8 active hubs with a value for Hurricane, tied with Miami',
  )
  assert.equal(rankTitle({ rank: null, of: 7, tied_with: [] }, 'X', 'Y', names), undefined)
})

test("a share reads as part of the hub's total; none for a hazard without a value", () => {
  assert.equal(shareText(0.889, value(0.13)), "89% of this hub's total")
  assert.equal(shareText(0.003, value(0.0004)), "under 1% of this hub's total")
  assert.equal(shareText(0, { value: null, status: 'not_applicable' }), null)
  assert.equal(shareText(0, { value: null, status: 'insufficient_data' }), null)
  assert.equal(shareText(null, value(1)), null)
})

test('chart coverage only when partial', () => {
  const cov = (valid: number, expected: number): Cell =>
    ({
      ...value(1),
      coverage: { valid_days: valid, expected_days: expected },
    }) as Cell
  assert.equal(partialCoverageText(cov(366, 366)), null)
  assert.equal(partialCoverageText(cov(83, 90)), 'partial: 83 of 90 days')
  assert.equal(partialCoverageText(value(1)), null)
})
