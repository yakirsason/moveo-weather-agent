// J8 Export: the CSV link of a displayed table is fetched in the page; formatting each exported value with
// the app's shared formatter (the precision the CSV header states) gives exactly the displayed text, and the
// header carries the evidence id, dataset version, period and attribution.
import { expect, test, type Locator, type Page } from '@playwright/test'
import type { Cell, ResolvedTable } from '../src/api/client.ts'
import { metricLabel } from '../src/display.ts'
import { formatCell, type NumberSpec } from '../src/format.ts'
import {
  ask,
  clickPrompt,
  columnByHub,
  openAnalyst,
  readTable,
  tableFigure,
  type Run,
} from './support.ts'

type Csv = { comments: string[]; rows: Record<string, string>[] }

// QA-18: data rows carry readable statuses; a failed source adds ": source failed (...)" after the word.
const CSV_STATUS: Record<string, Cell['status']> = {
  Value: 'value',
  Zero: 'zero',
  'Not applicable': 'not_applicable',
  'Insufficient data': 'insufficient_data',
  Unavailable: 'unavailable',
}

/** QA-18 / D39: no machine keys or scientific notation in data rows; hub ids only in "# Hub" lines. */
function expectReadableRows(csv: Csv, hubIds: string[]): void {
  for (const row of csv.rows) {
    expect(row, 'no hub_id column in data rows').not.toHaveProperty('hub_id')
    expect(Object.keys(CSV_STATUS), `readable status ${row.status}`).toContain(
      row.status.split(':')[0],
    )
    expect(row.value, 'plain decimals').not.toMatch(/e/i)
    expect(row).toHaveProperty('share_of_index') // D50 columns (filled for hub breakdowns only)
    expect(row).toHaveProperty('rank_among_hubs')
  }
  for (const id of hubIds) {
    expect(csv.comments.some((c) => c.startsWith(`# Hub ${id}: `))).toBe(true)
  }
}

/** RFC 4180 subset (quoted fields, "" escapes); '#' lines are the header comments. */
function parseCsv(text: string): Csv {
  const lines = text.replace(/^﻿/, '').split('\n')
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
  const [header, ...data] = lines.filter((l) => l && !l.startsWith('#')).map(split)
  return {
    comments: lines.filter((l) => l.startsWith('#')),
    rows: data.map((r) => Object.fromEntries(header.map((h, i) => [h, r[i]]))),
  }
}

/** The display precision the CSV header states for a column label. */
function displaySpec(csv: Csv, label: string): NumberSpec {
  const line = csv.comments.find((c) => c.startsWith('# Column ') && c.includes(`: ${label} [`))
  expect(line, `CSV header describes the column ${label}`).toBeTruthy()
  const digits = /displayed with (\d+) significant digits/.exec(line ?? '')
  const decimals = /displayed with (\d+) decimals/.exec(line ?? '')
  // D79: "whole numbers from 100" (min 0 decimals), "at least 1 decimal", "values below 0.01 as <0.01"
  const whole = /whole numbers from/.test(line ?? '')
  const atLeast = /at least (\d+) decimal/.exec(line ?? '')
  const floor = /values below ([\d.]+) as </.exec(line ?? '')
  return digits
    ? {
        decimals: 0,
        significant_digits: Number(digits[1]),
        min_decimals: whole ? 0 : atLeast ? Number(atLeast[1]) : null,
        display_floor: floor ? Number(floor[1]) : null,
      }
    : { decimals: Number(decimals?.[1] ?? NaN) }
}

/** Download the table's CSV in the page (same origin, through the app's /api proxy). */
async function exportCsv(page: Page, answer: Locator): Promise<{ href: string; csv: Csv }> {
  return figureCsv(page, tableFigure(answer))
}

/** Download the CSV of one component figure (its own CSV link). */
async function figureCsv(page: Page, figure: Locator): Promise<{ href: string; csv: Csv }> {
  const link = figure.getByRole('link', { name: 'CSV' })
  const href = (await link.getAttribute('href')) ?? ''
  expect(href).toMatch(/^\/api\/conversations\/[^/]+\/evidence\/E\d+\.csv/)
  const text = await page.evaluate(async (url) => {
    const res = await fetch(url)
    if (!res.ok) throw new Error(`CSV export failed: HTTP ${res.status}`)
    return res.text()
  }, href)
  return { href, csv: parseCsv(text) }
}

/** The table component of a run (the one the CSV link belongs to). */
function tableOf(run: Run): ResolvedTable {
  const table = run.components.find((c) => c.type === 'table')
  expect(table, 'the answer has a table').toBeTruthy()
  return table!
}

/** Every exported value, formatted with the shared formatter, equals the text shown in the table. The CSV
 * names a column by its full label ("Freezing days — 2025"); the table header shows the metric name (the
 * period is stated in the subtitle when all columns share it), resolved with the app's own `metricLabel`. */
async function expectParity(answer: Locator, component: ResolvedTable, csv: Csv): Promise<void> {
  const table = await readTable(tableFigure(answer).getByRole('table'))
  expect(csv.rows).toHaveLength(table.rows.length)
  // D79: the view shows short headers ("All hazards"); the CSV keeps the self-contained label, and its
  // '# Column <key>: <label> [<unit>]' lines say which column key each label belongs to.
  const keyOf = new Map(
    csv.comments
      .map((c) => /^# Column (\S+): (.+?) \[/.exec(c))
      .filter((m) => m != null)
      .map((m) => [m[2], m[1]]),
  )
  for (const row of csv.rows) {
    const column = component.columns.find((c) => c.key === keyOf.get(row.metric))
    expect(column, `the table has the CSV column ${row.metric}`).toBeTruthy()
    const shown = columnByHub(table, metricLabel(column!)).get(row.hub_name)
    const status = CSV_STATUS[row.status.split(':')[0]]
    expect(status, `readable status ${row.status}`).toBeTruthy()
    const cell = { value: row.value === '' ? null : Number(row.value), status } as Cell
    expect(formatCell(cell, displaySpec(csv, row.metric)), row.hub_name).toBe(shown)
  }
}

test('J8: CSV of the building-loss ranking equals the displayed values; header has id, version, attribution', async ({
  page,
}) => {
  await openAnalyst(page)
  const ranking = await clickPrompt(page, page, 'Which distribution hubs are most at risk?')
  const { csv } = await exportCsv(page, ranking.answer)
  const eid = ranking.run.components.find((c) => c.type === 'table')?.evidence_id
  expect(csv.comments[0]).toMatch(new RegExp(`^# Evidence ${eid} \\(ranking\\)`))
  expect(csv.comments.some((c) => /^# Column .*\| source FEMA NRI December 2025 \|/.test(c))).toBe(
    true,
  )
  expect(
    csv.comments.some((c) =>
      /^# Source FEMA National Risk Index.* \| version December 2025 \|/.test(c),
    ),
  ).toBe(true)
  expect(
    csv.comments.some((c) =>
      c.startsWith('# Attribution: This product uses the Federal Emergency Management Agency'),
    ),
  ).toBe(true)
  const shown = ranking.run.components.find((c) => c.type === 'table')
  expect(csv.rows.map((r) => r.hub_name)).toEqual(shown?.rows.map((r) => r.hub_name))
  expectReadableRows(csv, shown?.rows.map((r) => r.hub_id) ?? [])
  await expectParity(ranking.answer, tableOf(ranking.run), csv)
})

test('J8: CSV of a weather ranking carries the period and the Open-Meteo attribution', async ({
  page,
}) => {
  await openAnalyst(page)
  const weather = await ask(page, 'Rank the hubs by freezing days in 2025')
  expect(weather.run.status).toBe('complete')
  const { csv } = await exportCsv(page, weather.answer)
  expect(
    csv.comments.some((c) => /^# Column .*\| period 2025-01-01 to 2025-12-31 \|/.test(c)),
  ).toBe(true)
  expect(csv.comments.some((c) => /^# Source .*Open-Meteo.*\| version ERA5/.test(c))).toBe(true)
  expect(csv.comments.some((c) => c.startsWith('# Attribution:') && c.includes('Open-Meteo'))).toBe(
    true,
  )
  const dallas = csv.rows.find((r) => r.hub_name === 'Dallas, TX')
  expect(Number(dallas?.value)).toBe(29) // recorded ERA5 2025 (E15 golden)
  expect(csv.rows.find((r) => r.hub_name === 'Miami, FL')?.status).toBe('Zero') // a real 0, shown as 0
  expectReadableRows(
    csv,
    tableOf(weather.run).rows.map((r) => r.hub_id),
  )
  await expectParity(weather.answer, tableOf(weather.run), csv)
})

// [M12, D73] The breakdown shows each hazard category's total (building-loss index) under its hazard list;
// the breakdown's CSV lists the same totals as '#' lines, in the same order, and formatting each exported
// value with the shared formatter gives exactly the displayed text.
test('J8: the category totals of a breakdown equal its CSV export', async ({ page }) => {
  await openAnalyst(page)
  const ranking = await clickPrompt(page, page, 'Which distribution hubs are most at risk?')
  const why = await clickPrompt(page, ranking.answer, 'Why is Houston ranked first?')
  expect(why.run.components[0].type).toBe('breakdown')
  const figure = why.answer.locator('figure').first()
  const { csv } = await figureCsv(page, figure)
  const lines = csv.comments
    .map((c) => /^# (.+) building-loss index \((.+)\): (.+)$/.exec(c))
    .filter((m) => m != null)
  expect(lines.map((m) => m[1])).toEqual(['Winter', 'Flood', 'Hurricane', 'Severe Storm', 'Heat'])
  const spec = displaySpec(csv, 'Building loss per $1M')
  // D74 U19: the totals sit in a closed "Category totals" disclosure.
  await figure.locator('summary', { hasText: 'Category totals' }).click()
  const shown = figure.getByRole('list', { name: 'Category totals' }).getByRole('listitem')
  await expect(shown).toHaveCount(lines.length)
  for (const [i, [, category, hazards, exported]] of lines.entries()) {
    const cell = (
      exported.endsWith(' $ per $1M/yr')
        ? { value: Number(exported.slice(0, -' $ per $1M/yr'.length)), status: 'value' }
        : { value: null, status: CSV_STATUS[exported.split(':')[0]] }
    ) as Cell
    expect(cell.status, `readable status ${exported}`).toBeTruthy()
    const item = shown.nth(i)
    await expect(item).toContainText(category)
    await expect(item).toContainText(hazards)
    await expect(item).toContainText(formatCell(cell, spec))
  }
})
