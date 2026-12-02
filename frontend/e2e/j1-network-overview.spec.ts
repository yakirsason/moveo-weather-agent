// J1 Network overview: welcome without a model request -> ranking (golden order) -> "Why is Houston ranked
// first?" with the hazard breakdown, evidence citations, sources and limitations.
import { expect, test } from '@playwright/test'
import {
  chart,
  clickPrompt,
  GOLDEN_ORDER,
  openAnalyst,
  openSection,
  readTable,
  tableFigure,
  toolCalls,
} from './support.ts'

test('J1: network overview, ranking and the drivers of the top hub', async ({ page }) => {
  const apiCalls: string[] = []
  page.on('request', (r) => {
    if (new URL(r.url()).pathname.startsWith('/api/'))
      apiCalls.push(`${r.method()} ${new URL(r.url()).pathname}`)
  })

  await openAnalyst(page)
  await expect(page.getByText('8 active hubs across 3 Census regions')).toBeVisible()
  for (const name of GOLDEN_ORDER) await expect(page.getByText(name, { exact: true })).toBeVisible()
  await expect(page.getByText('FEMA National Risk Index')).toBeVisible()
  await expect(page.getByText('Open-Meteo Historical Weather (ERA5)')).toBeVisible()
  await page.waitForLoadState('networkidle')
  // No model request on load: only the registry and health endpoints are read.
  expect(
    apiCalls.every((c) => c === 'GET /api/hubs' || c === 'GET /api/health'),
    apiCalls.join(', '),
  ).toBe(true)

  const ranking = await clickPrompt(page, page, 'Which distribution hubs are most at risk?')
  expect(ranking.run.status).toBe('complete')
  expect(toolCalls(ranking.run)).toEqual(['rank_hubs'])
  await expect(chart(ranking.answer, 'bar_chart')).toBeVisible()
  const table = await readTable(tableFigure(ranking.answer).getByRole('table'))
  expect(table.rows.map((r) => r[table.headers.indexOf('Hub')])).toEqual(GOLDEN_ORDER)
  await expect(ranking.answer).toContainText('Houston, TX ranks first')
  await expect(ranking.answer.locator('summary', { hasText: /^Sources \(\d+\)$/ })).toBeVisible()
  const limitations = await openSection(ranking.answer, /^Limitations/)
  await expect(limitations).toContainText(/not a (probability|forecast)/i)

  const why = await clickPrompt(page, ranking.answer, 'Why is Houston ranked first?')
  expect(why.run.status).toBe('complete')
  expect(toolCalls(why.run)).toEqual(['analyze_hub'])
  await expect(why.answer).toContainText('Houston, TX')
  const breakdownId = why.run.components[0].evidence_id
  expect(why.run.components[0].type).toBe('breakdown')
  await expect(why.answer).toContainText(`(${breakdownId})`) // the narrative cites its evidence
  // Breakdown bars, largest driver first: Inland Flooding.
  const bars = why.answer.locator('figure').first().getByRole('listitem')
  await expect(bars.first()).toContainText('Inland Flooding')
  await expect(why.answer.locator('summary', { hasText: /^Sources/ })).toBeVisible()
  await expect(why.answer.locator('summary', { hasText: /^Limitations/ })).toBeVisible()
})
