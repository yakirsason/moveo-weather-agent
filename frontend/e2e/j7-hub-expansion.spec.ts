// J7 Hub expansion: add "Memphis" through the resolver (recorded Open-Meteo Geocoding, Census and FEMA
// responses) -> explicit candidate selection -> validation (FIPS 47157, FEMA record, weather availability) ->
// activate -> the analyst compares Memphis with Dallas through the same tools. The hub is archived afterwards
// so the shared E2E database is back to the 8 seed hubs.
import { expect, test } from '@playwright/test'
import { ask, chart, nav, openAnalyst, showView, toolCalls } from './support.ts'

let addedHubId: string | null = null

test.afterAll(async ({ request }) => {
  if (addedHubId) await request.delete(`/api/hubs/${addedHubId}`)
})

test('J7: add Memphis, validate it, activate it and compare it with Dallas', async ({ page }) => {
  await openAnalyst(page)
  await showView(page, 'Hubs')
  await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
  await page.getByRole('button', { name: 'Add hub' }).click()

  // M12e (D77): autocomplete in the location dialog (US places only); nothing is chosen automatically.
  await page.getByRole('combobox', { name: 'Location search' }).fill('Memphis')
  const candidate = page.getByRole('option', { name: 'Memphis, TN · Shelby County' })
  await expect(candidate).toBeVisible()
  await expect(page.getByRole('option').first()).toHaveAccessibleName('Memphis, TN · Shelby County')
  await expect(page.getByRole('button', { name: 'Activate hub' })).toHaveCount(0)

  const validation = page.waitForResponse((r) => r.url().endsWith('/api/hubs/validate'))
  await candidate.click()
  expect((await validation).ok()).toBe(true)
  const checks = page.getByRole('list', { name: 'Validation checks' }).getByRole('listitem')
  await expect(checks).toHaveCount(7)
  await expect(checks.filter({ hasText: 'County (FIPS)' })).toContainText('47157')
  await expect(checks.filter({ hasText: 'FEMA NRI record' })).toContainText('✓')
  await expect(checks.filter({ hasText: 'Weather data (Open-Meteo)' })).toContainText('✓')

  const created = page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/hubs',
  )
  await page.getByRole('button', { name: 'Activate hub' }).click()
  const hub = (await (await created).json()) as {
    hub_id: string
    name: string
    county_fips: string
  }
  addedHubId = hub.hub_id
  expect(hub.county_fips).toBe('47157')
  await expect(page.getByRole('dialog')).toHaveCount(0) // the dialog closes after activation
  await expect(page.getByRole('table').getByText(hub.name, { exact: true })).toBeVisible()

  // The new hub is in the analyst's catalog automatically (no coordinates from the model).
  await showView(page, 'Analyst')
  await nav(page).getByRole('button', { name: 'New analysis' }).click()
  await expect(page.getByText('9 active hubs · Midwest 4 · South 4 · West 1')).toBeVisible()
  const compare = await ask(page, 'How does Memphis compare with Dallas?')
  expect(compare.run.status).toBe('complete')
  expect(toolCalls(compare.run)).toEqual(['compare_hubs'])
  await expect(chart(compare.answer, 'bar_chart')).toBeVisible()
  await expect(compare.answer).toContainText(`Comparison of ${hub.name} and Dallas, TX`)
  const hubIds = compare.run.components[0].rows.map((r) => r.hub_id)
  expect(hubIds).toEqual([hub.hub_id, 'dallas'])
})
