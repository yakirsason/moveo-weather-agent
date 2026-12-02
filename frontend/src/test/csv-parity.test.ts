// CSV parity (docs/architecture.md §5.7, J8): formatting an exported CSV value with the shared formatter
// gives exactly the text the UI displays for the same cell. The fixtures are written by the backend
// (backend/tests/test_presentation.py checks they are current), so this crosses the real Python->TS boundary.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import type { Cell, ResolvedTable } from '../api/client.ts'
import { formatCell, formatNumber } from '../format.ts'

const fixture = (name: string): unknown =>
  JSON.parse(readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf-8'))
const components = fixture('parity-components.json') as ResolvedTable[]
const csvByEvidence = fixture('parity-csv.json') as Record<string, string>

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

for (const component of components) {
  test(`CSV parity for ${component.evidence_id} (${component.type})`, () => {
    const exported = parseCsv(csvByEvidence[component.evidence_id])
    let compared = 0
    for (const row of component.rows) {
      for (const col of component.columns) {
        const shown = row.cells[col.key]
        const line = exported.find(
          (e) =>
            e.hub_id === row.hub_id &&
            e.column_key === col.key &&
            e.hazard === (row.hazard ?? '') &&
            e.period === (row.period_label ?? ''),
        )
        assert.ok(line, `CSV has ${row.hub_id} ${col.key}`)
        const fromCsv: Cell = {
          value: line.value === '' ? null : Number(line.value),
          status: line.status as Cell['status'],
        }
        assert.equal(fromCsv.value, shown.value ?? null, 'full precision round-trips exactly')
        assert.equal(formatCell(fromCsv, col), formatCell(shown, col))
        compared++
      }
    }
    assert.equal(compared, exported.length, 'CSV has exactly the displayed rows and columns')
    assert.ok(compared > 0)
  })
}

test('loss rates keep small differences; other units use fixed decimals (QA-07)', () => {
  const rate = { decimals: 4, significant_digits: 3 }
  assert.equal(formatNumber(0.1894784115786227, rate), '0.189')
  assert.equal(formatNumber(0.0007213238364324791, rate), '0.000721')
  assert.equal(formatNumber(0.0005341163902734463, rate), '0.000534')
  assert.equal(formatNumber(9.315068493150685, { decimals: 2 }), '9.32')
  assert.equal(formatNumber(34, { decimals: 0 }), '34')
})

test('missing data is never shown as zero (D10)', () => {
  const spec = { decimals: 2 }
  assert.equal(formatCell({ value: null, status: 'insufficient_data' }, spec), 'Insufficient data')
  assert.equal(formatCell({ value: null, status: 'unavailable' }, spec), 'Unavailable')
  assert.equal(formatCell({ value: 0, status: 'zero' }, spec), '0')
})
