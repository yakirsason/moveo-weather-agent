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
  sectionSummary,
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
  await expect(page.getByText('8 active hubs in 3 Census regions')).toBeVisible()
  for (const name of GOLDEN_ORDER) await expect(page.getByText(name, { exact: true })).toBeVisible()
  await expect(page.getByText('FEMA National Risk Index')).toBeVisible()
  await expect(page.getByText('Open-Meteo Historical Weather (ERA5)')).toBeVisible()
  await page.waitForLoadState('networkidle')
  // No model request on load: only the registry, health and the conversation list (navigation) are read.
  const onLoad = new Set(['GET /api/hubs', 'GET /api/health', 'GET /api/conversations'])
  expect(apiCalls.length).toBeGreaterThan(0)
  expect(
    apiCalls.every((c) => onLoad.has(c)),
    apiCalls.join(', '),
  ).toBe(true)

  const ranking = await clickPrompt(page, page, 'Which distribution hubs are most at risk?')
  expect(ranking.run.status).toBe('complete')
  expect(toolCalls(ranking.run)).toEqual(['rank_hubs'])
  await expect(chart(ranking.answer, 'bar_chart')).toBeVisible()
  const table = await readTable(tableFigure(ranking.answer).getByRole('table'))
  expect(table.rows.map((r) => r[table.headers.indexOf('Hub')])).toEqual(GOLDEN_ORDER)
  await expect(ranking.answer).toContainText('Houston, TX ranks first')
  // The Sources disclosure names its count ("Sources 2"): one entry per cited source.
  const sourceCount = ranking.run.sources?.length ?? 0
  expect(sourceCount).toBeGreaterThan(0)
  await expect(
    sectionSummary(ranking.answer, new RegExp(`^Sources\\s*${sourceCount}$`)),
  ).toBeVisible()
  const limitations = await openSection(ranking.answer, /^Limitations/)
  await expect(limitations).toContainText(/not a (probability|forecast)/i)

  const why = await clickPrompt(page, ranking.answer, 'Why is Houston ranked first?')
  expect(why.run.status).toBe('complete')
  expect(toolCalls(why.run)).toEqual(['analyze_hub'])
  await expect(why.answer).toContainText('Houston, TX')
  const breakdownId = why.run.components[0].evidence_id
  expect(why.run.components[0].type).toBe('breakdown')
  // The answer is grounded in the evidence this turn's tool call produced. It is linked through the
  // component (its figure names the evidence), not cited as an id in the prose (D45, QA-10).
  const analyzed = (why.run.trace?.events ?? []).find((e) => e.name === 'analyze_hub')
  expect(analyzed?.evidence_id).toBe(breakdownId)
  const breakdown = why.answer.locator('figure').first()
  await expect(breakdown).toContainText(`Evidence ${breakdownId}`)
  expect(why.run.answer_markdown ?? '').not.toMatch(/\bE\d+\b/)
  // Breakdown bars, largest driver first: Inland Flooding (0.130 %/yr, E02 golden for Houston).
  const bars = breakdown.getByRole('listitem')
  await expect(bars.first()).toContainText('Inland Flooding')
  await expect(bars.first()).toContainText('0.130')
  await expect(sectionSummary(why.answer, /^Sources/)).toBeVisible()
  await expect(sectionSummary(why.answer, /^Limitations/)).toBeVisible()
})
