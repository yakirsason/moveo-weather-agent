// J4 Multi-step decision support: highest-risk hubs -> "which had more than 30 freezing days last year?" (a
// deterministic filter whose exclusions are named with their reason) -> compare two of the remaining hubs.
// The final "What should we do?" step needs a real model (recommendations); it is covered by the live
// evaluation (E07), not by this scripted suite.
import { expect, test } from '@playwright/test'
import {
  ask,
  chart,
  chartFigure,
  clickPrompt,
  GOLDEN_ORDER,
  openAnalyst,
  readTable,
  toolCalls,
} from './support.ts'

test('J4: ranking, freezing-day threshold with named exclusions, then a comparison', async ({
  page,
}) => {
  await openAnalyst(page)
  const ranking = await clickPrompt(page, page, 'Which distribution hubs are most at risk?')
  const all = await readTable(ranking.answer.getByRole('table'))
  expect(all.rows.map((r) => r[all.headers.indexOf('Hub')])).toEqual(GOLDEN_ORDER)

  const filtered = await ask(page, 'Which of them had more than 30 freezing days last year?')
  expect(filtered.run.status).toBe('complete')
  expect(toolCalls(filtered.run)).toEqual(['rank_hubs'])
  const table = await readTable(filtered.answer.getByRole('table'))
  // E15 golden order of the hubs with > 30 freezing days in 2025, by the building-loss index.
  expect(table.rows.map((r) => r[table.headers.indexOf('Hub')])).toEqual([
    'St. Louis, MO',
    'Denver, CO',
    'Chicago, IL',
    'Minneapolis, MN',
    'Detroit, MI',
  ])
  // The three hubs below the threshold are listed under the table as "Not ranked", each with its reason.
  expect(table.excluded.map((e) => e.hub).sort()).toEqual([
    'Dallas, TX',
    'Houston, TX',
    'Miami, FL',
  ])
  const dallas = table.excluded.find((e) => e.hub === 'Dallas, TX')
  expect(dallas?.text).toContain('29') // Dallas had 29 freezing days: named with its reason
  // QA-05: the chart shows the same evidence as the table, so the exclusions are listed once (table only).
  await expect(chart(filtered.answer, 'bar_chart')).toBeVisible()
  expect(filtered.run.components.map((c) => c.type)).toEqual(['bar_chart', 'table'])
  expect(new Set(filtered.run.components.map((c) => c.evidence_id)).size).toBe(1)
  await expect(filtered.answer.getByText('Not ranked', { exact: true })).toHaveCount(3)
  await expect(chartFigure(filtered.answer, 'bar_chart')).toHaveCount(1)
  await expect(chartFigure(filtered.answer, 'bar_chart')).not.toContainText('Not ranked')
  await expect(filtered.answer).toContainText('Only hubs that meet the threshold are ranked')

  const compare = await ask(page, 'Compare St. Louis and Denver')
  expect(compare.run.status).toBe('complete')
  expect(toolCalls(compare.run)).toEqual(['compare_hubs'])
  await expect(chart(compare.answer, 'bar_chart')).toBeVisible()
  await expect(compare.answer).toContainText('St. Louis, MO and Denver, CO')
})
