// J3 Historical analysis: Denver snowfall last year (2025 = 9.32 %) -> "And 2024?" -> the last five years as a
// yearly line chart with the descriptive-only caveat. Asserted values come from recorded ERA5 responses only
// (Denver 2024 and 2025); the launcher's synthetic series for 2021-2023 is never asserted.
import { expect, test } from '@playwright/test'
import {
  ask,
  chart,
  chartFigure,
  openAnalyst,
  openSection,
  readTable,
  toolCalls,
} from './support.ts'

test('J3: Denver snowfall 2025, then 2024, then the last five years as a line chart', async ({
  page,
}) => {
  await openAnalyst(page)
  const lastYear = await ask(page, 'What percentage of days in Denver last year had snowfall?')
  expect(lastYear.run.status).toBe('complete')
  const card = lastYear.answer.locator('figure').first()
  await expect(card).toContainText('Denver, CO')
  await expect(card).toContainText(/9\.32\s*%/)
  await expect(card).toContainText('2025')
  await expect(card).toContainText('Coverage 365/365 days')
  await expect(lastYear.answer).toContainText('Modelled ERA5')

  const y2024 = await ask(page, 'And 2024?')
  expect(y2024.run.status).toBe('complete')
  expect(toolCalls(y2024.run)).toHaveLength(1)
  const card24 = y2024.answer.locator('figure').first()
  await expect(card24).toContainText('2024')
  await expect(card24).toContainText(/7\.92\s*%/) // 29 of 366 days (recorded ERA5)

  const five = await ask(page, 'Show the last five years')
  expect(five.run.status).toBe('complete')
  await expect(chart(five.answer, 'line_chart')).toBeVisible()
  // M12 (UI review M5): a single-hub line chart names its hub in a one-entry legend.
  const legend = chartFigure(five.answer, 'line_chart').getByRole('list', { name: 'Legend' })
  await expect(legend.getByRole('listitem')).toHaveText(['Denver, CO'])
  await expect(five.answer).toContainText('descriptive only, not an established trend')
  const limitations = await openSection(five.answer, /^Limitations/)
  await expect(limitations).toContainText('descriptive only, not statistically established trends')
  // D74 U18: a yearly series with one metric is a pivoted table: one row per hub, one column per year,
  // the metric and unit in the caption; the cells are the same formatted values.
  const shown = five.answer.getByRole('table')
  await expect(shown.locator('caption')).toContainText('Snow-day share')
  const table = await readTable(shown)
  expect(table.headers).toEqual(['Hub', '2021', '2022', '2023', '2024', '2025'])
  expect(table.rows).toHaveLength(1)
  const denver = table.rows[0]
  expect(denver[0]).toBe('Denver, CO')
  const value = (year: string) => denver[table.headers.indexOf(year)]
  expect(value('2024')).toBe('7.92')
  expect(value('2025')).toBe('9.32')
})
