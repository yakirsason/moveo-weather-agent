// CSV parity (docs/architecture.md §5.7, J8): formatting an exported CSV value with the shared formatter
// gives exactly the text the UI displays for the same cell. The fixtures are written by the backend
// (backend/tests/test_presentation.py checks they are current), so this crosses the real Python->TS boundary.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import type { Cell, ResolvedTable } from '../api/client.ts'
import {
  type CategoryTotal,
  categoryTotals,
  formatCell,
  formatNumber,
  formatShare,
  HAZARD_LABELS,
} from '../format.ts'

const fixture = (name: string): unknown =>
  JSON.parse(readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf-8'))
const components = fixture('parity-components.json') as ResolvedTable[]
const csvByEvidence = fixture('parity-csv.json') as Record<string, string>

// QA-18: CSV data rows carry readable statuses; a failed source adds ": source failed (...)".
const CSV_STATUS: Record<string, Cell['status']> = {
  Value: 'value',
  Zero: 'zero',
  'Not applicable': 'not_applicable',
  'Insufficient data': 'insufficient_data',
  Unavailable: 'unavailable',
}

/** RFC 4180 subset: quoted fields with "" escapes; '#' comment lines are skipped. */
function parseCsv(text: string): Record<string, string>[] {
  const lines = text.split('\n').filter((l) => l && !l.startsWith('#'))
  const split = (line: string): string[] => {
    const out: string[] = []
    let field = ''
    let quoted = false
    for (let i = 0; i < line.length; i++) {
      const ch = line[i]
      if (quoted) {
        if (ch === '"' && line[i + 1] === '"') {
          field += '"'
          i++
        } else if (ch === '"') quoted = false
        else field += ch
      } else if (ch === '"') quoted = true
      else if (ch === ',') {
        out.push(field)
        field = ''
      } else field += ch
    }
    out.push(field)
    return out
  }
  const [header, ...rows] = lines.map(split)
  return rows.map((r) => Object.fromEntries(header.map((h, i) => [h, r[i]])))
}

/** [D79] The CSV keeps each column's self-contained label ("Building loss per $1M"), while the view shows a
 * short header ("Hurricane"); the '# Column <key>: <label> [<unit>]' lines map one to the other. */
function csvLabels(text: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const line of text.split('\n')) {
    const m = /^# Column (\S+): (.+?) \[/.exec(line)
    if (m) out[m[1]] = m[2]
  }
  return out
}

for (const component of components) {
  test(`CSV parity for ${component.evidence_id} (${component.type})`, () => {
    const exported = parseCsv(csvByEvidence[component.evidence_id])
    const labels = csvLabels(csvByEvidence[component.evidence_id])
    let compared = 0
    for (const row of component.rows) {
      for (const col of component.columns) {
        const shown = row.cells[col.key]
        const line = exported.find(
          (e) =>
            e.hub_name === row.hub_name &&
            e.metric === labels[col.key] &&
            e.hazard === (row.hazard ? HAZARD_LABELS[row.hazard] : '') &&
            e.period === (row.period_label ?? ''),
        )
        assert.ok(line, `CSV has ${row.hub_id} ${col.key}`)
        const fromCsv: Cell = {
          value: line.value === '' ? null : Number(line.value),
          status: CSV_STATUS[line.status.split(':')[0]],
        }
        assert.ok(fromCsv.status, `readable CSV status ${line.status}`)
        assert.doesNotMatch(line.value, /e/i, 'plain decimals, no scientific notation (QA-18)')
        assert.equal(fromCsv.value, shown.value ?? null, 'full precision round-trips exactly')
        assert.equal(formatCell(fromCsv, col), formatCell(shown, col))
        // D50: a breakdown's share and rank in the CSV equal what the component shows
        const standing = row.hazard ? component.breakdown?.hazards?.[row.hazard] : undefined
        if (standing && col.key === 'building_loss_rate') {
          assert.equal(
            line.share_of_index === '' ? '' : formatShare(Number(line.share_of_index)),
            standing.share == null ? '' : formatShare(standing.share),
          )
          const rank = standing.rank?.rank
          assert.equal(line.rank_among_hubs, rank == null ? '' : `${rank} of ${standing.rank!.of}`)
        }
        compared++
      }
    }
    assert.equal(compared, exported.length, 'CSV has exactly the displayed rows and columns')
    assert.ok(compared > 0)
  })
}

// [M12, D73] The breakdown shows each category total with the hazards it covers; the CSV lists the same
// totals as '#' lines ("# Severe Storm building-loss index (Tornado + Hail + Strong Wind): 43.219 $ per $1M/yr").
test('CSV parity for breakdown category totals', () => {
  const withTotals = components.filter(
    (c) => Object.keys(c.breakdown?.category_totals ?? {}).length,
  )
  assert.ok(withTotals.length > 0, 'the fixture has a breakdown with category totals')
  for (const component of withTotals) {
    const shown = categoryTotals(component)
    assert.ok(shown, 'the breakdown shows its category totals')
    const lines = csvByEvidence[component.evidence_id]
      .split('\n')
      .map((l) => /^# (.+) building-loss index \((.+)\): (.+)$/.exec(l))
      .filter((m) => m != null)
    assert.deepEqual(
      lines.map((m) => m![1]),
      shown.totals.map((t) => t.category),
      'same categories, same order',
    )
    for (const [i, m] of lines.entries()) {
      const t: CategoryTotal = shown.totals[i]
      assert.equal(m![2], t.hazards, `${t.category}: same hazards named`)
      const exported = m![3]
      const unit = ` ${shown.column.unit}`
      const fromCsv: Cell = exported.endsWith(unit)
        ? { value: Number(exported.slice(0, -unit.length)), status: 'value' }
        : { value: null, status: CSV_STATUS[exported.split(':')[0]] }
      assert.ok(fromCsv.status, `readable CSV status ${exported}`)
      assert.equal(fromCsv.value, t.cell.value ?? null, 'full precision round-trips exactly')
      assert.equal(formatCell(fromCsv, shown.column), t.text, `${t.category}: same text`)
    }
  }
})

test('category totals are copied from the evidence, never computed (D73, D10)', () => {
  const column = {
    key: 'building_loss_rate',
    label: 'Building loss per $1M',
    unit: '$ per $1M/yr',
    decimals: 2,
    significant_digits: 3,
    min_decimals: 0,
    display_floor: 0.01,
  } as ResolvedTable['columns'][number]
  const component = {
    columns: [column],
    breakdown: {
      hub_id: 'dallas',
      category_totals: {
        'Severe Storm': { value: 493.4567, status: 'value' },
        Winter: { value: null, status: 'insufficient_data' },
        Heat: { value: 0, status: 'zero' },
      },
    },
  } satisfies Pick<ResolvedTable, 'columns' | 'breakdown'>
  const shown = categoryTotals(component)
  assert.ok(shown)
  assert.deepEqual(
    shown.totals.map((t) => [t.category, t.hazards, t.text]),
    // the fixed category order (as in the CSV), whatever order the JSON object has
    [
      ['Winter', 'Winter Weather + Cold Wave + Ice Storm', 'Insufficient data'],
      ['Severe Storm', 'Tornado + Hail + Strong Wind', '493'],
      ['Heat', 'Heat Wave', '0'],
    ],
  )
  assert.equal(shown.totals[1].cell, component.breakdown.category_totals['Severe Storm'])
  // No totals, or a view without the building-loss-rate column: nothing to show.
  assert.equal(categoryTotals({ columns: [column], breakdown: { hub_id: 'dallas' } }), null)
  assert.equal(
    categoryTotals({
      ...component,
      columns: [{ ...column, key: 'building_expected_annual_loss' }],
    }),
    null,
  )
})

test('loss rates keep small differences; other units use fixed decimals (QA-07)', () => {
  const rate = { decimals: 4, significant_digits: 3 } // %/yr evidence stored before D79
  assert.equal(formatNumber(0.1894784115786227, rate), '0.189')
  assert.equal(formatNumber(0.0007213238364324791, rate), '0.000721')
  assert.equal(formatNumber(0.0005341163902734463, rate), '0.000534')
  assert.equal(formatNumber(0.09996, rate), '0.100')
  assert.equal(formatNumber(9.315068493150685, { decimals: 2 }), '9.32')
  assert.equal(formatNumber(34, { decimals: 0 }), '34')
})

test('missing data is never shown as zero (D10)', () => {
  const spec = { decimals: 2 }
  assert.equal(formatCell({ value: null, status: 'insufficient_data' }, spec), 'Insufficient data')
  assert.equal(formatCell({ value: null, status: 'unavailable' }, spec), 'Unavailable')
  assert.equal(formatCell({ value: 0, status: 'zero' }, spec), '0')
})

test('D79: loss per $1M in whole dollars from $100, <0.01 below a cent; frequencies 1 decimal', () => {
  const loss = { decimals: 2, significant_digits: 3, min_decimals: 0, display_floor: 0.01 }
  assert.equal(formatNumber(1894.784115786227, loss), '1,895') // ALRB 0.001894784 x 1,000,000
  assert.equal(formatNumber(1890, loss), '1,890') // 0.189 %/yr
  assert.equal(formatNumber(245.4, loss), '245')
  assert.equal(formatNumber(2.6912, loss), '2.69') // 0.000269 %/yr
  assert.equal(formatNumber(0.6302, loss), '0.630')
  assert.equal(formatNumber(0.0123, loss), '0.0123')
  assert.equal(formatNumber(0.004, loss), '<0.01')
  assert.equal(formatCell({ value: 0, status: 'zero' }, loss), '0')
  assert.equal(formatCell({ value: null, status: 'not_applicable' }, loss), 'Not applicable')
  assert.equal(formatCell({ value: null, status: 'insufficient_data' }, loss), 'Insufficient data')
  const freq = { decimals: 3, significant_digits: 2, min_decimals: 1 }
  assert.equal(formatNumber(14.59880820330166, freq), '14.6')
  assert.equal(formatNumber(2, freq), '2.0')
  assert.equal(formatNumber(0.2689, freq), '0.27')
})
