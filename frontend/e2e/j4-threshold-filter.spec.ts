// J4 Multi-step decision support: highest-risk hubs -> "which had more than 30 freezing days last year?" (a
// deterministic filter whose exclusions are named with their reason) -> compare two of the remaining hubs.
// The final "What should we do?" step needs a real model (recommendations); it is covered by the live
// evaluation (E07), not by this scripted suite.
import { expect, test } from '@playwright/test'
import {
  ask,
  chart,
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
  const excluded = filtered.answer.locator('figure').filter({ hasText: 'Not ranked (3)' }).first()
  await expect(excluded).toBeVisible()
  const dallas = excluded.getByRole('listitem').filter({ hasText: 'Dallas, TX' })
  await expect(dallas).toContainText('29') // Dallas had 29 freezing days: named with its reason
  await expect(excluded.getByRole('listitem').filter({ hasText: 'Houston, TX' })).toBeVisible()
  await expect(excluded.getByRole('listitem').filter({ hasText: 'Miami, FL' })).toBeVisible()
  await expect(filtered.answer).toContainText('Only hubs that meet the threshold are ranked')

  const compare = await ask(page, 'Compare St. Louis and Denver')
  expect(compare.run.status).toBe('complete')
  expect(toolCalls(compare.run)).toEqual(['compare_hubs'])
  await expect(chart(compare.answer, 'bar_chart')).toBeVisible()
  await expect(compare.answer).toContainText('St. Louis, MO and Denver, CO')
})
