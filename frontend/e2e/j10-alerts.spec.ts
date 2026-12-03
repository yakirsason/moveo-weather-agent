// J10 Alerts (D70, bonus A1; M12f UX, D78). Deterministic: recorded FEMA, Census and GeoNames fixtures and the
// e2e server's weather series; no model call.
//
// J10a walks the monitoring states on the real backend: not started -> Check now -> "Monitoring started"
// (baseline) -> "No changes" -> a hub is added (Memphis, TN: #7 of 9 on the building-loss index), so Minneapolis
// and Detroit move down one place: a network change, not a risk change -> the hub is relocated (Shelby County ->
// Davidson County), so its own value changes: a risk change with the previous and new value -> the hub is
// archived (network change again). The hub stays archived; the shared E2E database keeps its 8 active seed hubs.
// J10b shows incomplete data and a failed check with recorded responses (a source failure and partial ERA5
// coverage cannot be produced by the e2e server). J10c checks the page at 390 px.
import { expect, test, type Locator, type Page } from '@playwright/test'
import type { AlertCheckResult, AlertsView } from '../src/api/client.ts'
import { openAnalyst, showView } from './support.ts'

const INDEX = 'Building-loss index, all active hubs'
const FREEZE = 'Freezing days, last 90 days, all active hubs'
let addedHubId: string | null = null

test.afterAll(async ({ request }) => {
  if (addedHubId) await request.delete(`/api/hubs/${addedHubId}`) // 409 when already archived: fine
})

function headline(page: Page): Locator {
  return page.getByRole('status').filter({ hasText: /^(Monitoring|No changes|\d+ changes?|Nothing)/ })
}

/** A summary tile (label, figure, note) of the monitoring summary. */
function tile(page: Page, label: string): Locator {
  return page
    .locator('dl[aria-label="Monitoring summary"] > div')
    .filter({ has: page.locator('dt', { hasText: label }) })
}

/** The figure of a summary tile. */
function kpi(page: Page, label: string): Locator {
  return tile(page, label).locator('dd').first()
}

async function checkNow(page: Page): Promise<AlertCheckResult> {
  const response = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/api/alerts/check'),
  )
  await page.getByRole('button', { name: 'Check now' }).click()
  const result = (await (await response).json()) as AlertCheckResult
  await expect(page.getByRole('button', { name: 'Check now' })).toBeEnabled()
  return result
}

/** Every alert of the latest check is on screen once, marked New, and the counts agree. */
async function expectEveryNewAlertShown(page: Page, result: AlertCheckResult) {
  const events = result.events ?? []
  const fresh = page.locator('li[data-new="true"]')
  await expect(fresh).toHaveCount(events.length)
  const hubs = await fresh.locator('[data-hub]').allTextContents()
  expect(hubs.sort()).toEqual(events.map((e) => e.hub_name).sort())
  await expect(kpi(page, 'New alerts')).toHaveText(String(events.length))
  await expect(headline(page)).toContainText(
    `${events.length} ${events.length === 1 ? 'change' : 'changes'} in the last check`,
  )
}

function changeRow(page: Page, hub: string, kind?: string): Locator {
  const rows = page
    .getByRole('list', { name: 'Changes in the latest check with changes' })
    .getByRole('listitem')
    .filter({ has: page.locator('[data-hub]', { hasText: hub }) })
  return kind ? rows.filter({ hasText: kind }) : rows
}

test('J10a: baseline, no changes, a network change and a risk change', async ({ page, request }) => {
  const before = (await (await request.get('/api/alerts')).json()) as AlertsView
  expect(before.rules.every((r) => r.last_checked_at == null)).toBe(true) // the first check of this run

  await openAnalyst(page)
  await showView(page, 'Alerts')
  await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
  // Manual monitoring, stated from the configuration (no internal schedule exists).
  await expect(page.getByText('Manual checks.', { exact: true })).toBeVisible()
  await expect(page.getByText(/No automatic schedule is set up/)).toBeVisible()
  // Not started.
  await expect(headline(page)).toContainText('Monitoring has not started')
  await expect(kpi(page, 'Active rules')).toHaveText('2')
  await expect(kpi(page, 'Monitored hubs')).toHaveText('—')
  await expect(page.getByRole('region', { name: INDEX })).toContainText('Not started')

  // Initial baseline: monitoring started, nothing alerted, the rankings are collapsed.
  const baseline = await checkNow(page)
  expect(baseline.events ?? []).toEqual([])
  await expect(headline(page)).toContainText('Monitoring started')
  await expect(headline(page)).toContainText('Changes will appear after the next check')
  await expect(kpi(page, 'Monitored hubs')).toHaveText('8')
  await expect(kpi(page, 'New alerts')).toHaveText('0')
  const index = page.getByRole('region', { name: INDEX })
  await expect(index.getByText('Monitoring started', { exact: true })).toBeVisible()
  await expect(index).toContainText('Higher means more risk to facilities') // the rule in plain words
  await expect(index.getByRole('table')).toBeHidden() // collapsed by default
  await expect(index.getByText('Show current ranking (8 hubs)')).toBeVisible()

  // No changes.
  const same = await checkNow(page)
  expect(same.events ?? []).toEqual([])
  await expect(headline(page)).toContainText('No changes')
  await expect(index.getByText('No changes', { exact: true })).toBeVisible()

  // Network change: a hub is added; the hubs below it move down although their values are unchanged.
  const resolved = await (
    await request.post('/api/hubs/resolve', { data: { query: 'Memphis' } })
  ).json()
  const memphis = resolved.candidates.find((c: { admin1: string }) => c.admin1 === 'Tennessee')
  const created = await request.post('/api/hubs', { data: { candidate: memphis } })
  expect(created.status()).toBe(201)
  const hub = (await created.json()) as { hub_id: string; name: string }
  addedHubId = hub.hub_id

  const added = await checkNow(page)
  const shifted = (added.events ?? []).filter(
    (e) => e.rule_label === INDEX && e.changes.join() === 'rank',
  )
  expect(shifted.map((e) => e.hub_id)).toEqual(['minneapolis', 'detroit'])
  for (const e of shifted) {
    expect(e.rank_cause).toBe('hub_set')
    expect(e.hubs_joined).toEqual([hub.name])
    expect(e.previous?.display).toBe(e.current?.display)
  }
  await expectEveryNewAlertShown(page, added)
  await expect(kpi(page, 'Monitored hubs')).toHaveText('9')
  const detroit = changeRow(page, 'Detroit, MI')
  await expect(detroit).toContainText('Network change')
  await expect(detroit).not.toContainText('Risk change')
  await expect(detroit).toContainText(
    `Rank moved from 8th to 9th because ${hub.name} was added. Its value did not change.`,
  )
  await expect(detroit.locator('[data-figure="rank"]')).toHaveText(/Rank 8th of 8\s*→\s*9th of 9/)
  await expect(changeRow(page, hub.name, 'Network change').first()).toContainText(
    'Added to monitoring, ranked 7th of 9.',
  )
  await expect(headline(page)).toContainText('4 network changes')

  // Risk change: the hub is relocated to another county; its own value changes (previous -> new).
  const nashville = await (
    await request.post('/api/hubs/resolve', { data: { query: '36.1627, -86.7816' } })
  ).json()
  const moved = await request.patch(`/api/hubs/${hub.hub_id}`, {
    data: { candidate: nashville.candidates[0] },
  })
  expect(moved.ok()).toBe(true)
  const relocated = await checkNow(page)
  const risk = (relocated.events ?? []).find((e) => e.rule_label === INDEX)
  expect(risk?.changes).toEqual(['revision', 'value'])
  const riskRow = changeRow(page, hub.name, 'Risk change')
  await expect(riskRow).toHaveCount(1)
  await expect(riskRow.locator('[data-figure="value"]')).toHaveText(
    new RegExp(`${risk?.previous?.display}\\s*→\\s*${risk?.current?.display}\\s*\\$ per \\$1M/yr`), // D79
  )
  await expect(riskRow).toContainText('Building-loss index')
  await expect(riskRow).toContainText(
    'The value changed after the hub was renamed, moved or restored (revision 1 to 2).',
  )
  await expect(changeRow(page, hub.name, 'Hub updated')).toHaveCount(1) // freezing days: same value
  // Risk changes are listed first.
  await expect(
    page
      .getByRole('list', { name: 'Changes in the latest check with changes' })
      .getByRole('listitem')
      .first(),
  ).toHaveAttribute('data-kind', 'risk')
  await expectEveryNewAlertShown(page, relocated)

  // The hub is archived: the hubs below move up again (network change), the hub leaves both rules.
  expect((await request.delete(`/api/hubs/${hub.hub_id}`)).ok()).toBe(true)
  const archived = await checkNow(page)
  await expectEveryNewAlertShown(page, archived)
  await expect(changeRow(page, 'Detroit, MI')).toContainText(
    `Rank moved from 9th to 8th because ${hub.name} was removed.`,
  )
  await expect(changeRow(page, hub.name).first()).toContainText('Removed from monitoring')
  await expect(kpi(page, 'Monitored hubs')).toHaveText('8')

  // History is kept behind a count; the ranking opens on demand and shows the engine's display text.
  await expect(page.getByText(/^\d+ earlier changes$/)).toBeVisible()
  await index.getByText('Show current ranking (8 hubs)').click()
  const table = index.getByRole('table')
  await expect(table).toBeVisible()
  await expect(index.getByText('Hide current ranking (8 hubs)')).toBeVisible()
  const view = (await (await request.get('/api/alerts')).json()) as AlertsView
  const det = view.rules.find((r) => r.rule.label === INDEX)?.hubs?.find((h) => h.hub_id === 'detroit')
  await expect(table.getByRole('row').filter({ hasText: 'Detroit, MI' })).toContainText(
    det?.display ?? 'missing',
  )
  await expect(table.getByText(hub.name)).toHaveCount(0)
})

/** A recorded GET /api/alerts with the freezing-days rule not compared (a source failure) and its last good
 * ranking at 83 of 90 days (the ERA5 delay), as the live deployment showed it. */
async function withIncompleteData(page: Page) {
  await page.route(/\/api\/alerts(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const response = await route.fetch()
    const body = (await response.json()) as AlertsView
    const freeze = body.rules.find((r) => r.rule.label === FREEZE)!
    freeze.last_status = 'incomplete'
    freeze.last_detail =
      'Open-Meteo ERA5 did not respond for Denver, CO (timeout). Not compared; the last good snapshot is kept and no alert was raised.'
    for (const h of freeze.hubs ?? []) h.cell = { ...h.cell, coverage: { valid_days: 83, expected_days: 90 } }
    await route.fulfill({ response, json: body })
  })
}

test('J10b: incomplete data and a failed check keep the last good data', async ({ page }) => {
  await withIncompleteData(page)
  await openAnalyst(page)
  await showView(page, 'Alerts')
  const freeze = page.getByRole('region', { name: FREEZE })
  await expect(freeze.getByText('Not compared', { exact: true })).toBeVisible()
  await expect(freeze).toContainText('Some source data could not be loaded, so this rule was not compared')
  await expect(freeze).toContainText('Open-Meteo ERA5 did not respond for Denver, CO (timeout).')
  await expect(freeze).toContainText('All 8 hubs have data for 83 of 90 days.')
  await expect(freeze).toContainText('published about 5 days late')
  await expect(page.getByText('1 rule not compared.')).toBeVisible()
  await expect(tile(page, 'Active rules')).toContainText('1 not compared')
  await freeze.getByText(/Show current ranking/).click()
  await expect(freeze.getByRole('table').getByText('83/90 days')).toHaveCount(8) // the coverage chips stay

  // The check request fails: the error is explained and the last good data stays on screen.
  await page.route('**/api/alerts/check', (route) =>
    route.fulfill({ status: 500, json: { detail: 'The alert check is unavailable.' } }),
  )
  await page.getByRole('button', { name: 'Check now' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('The check failed.')
  await expect(alert).toContainText('The alert check is unavailable.')
  await expect(alert).toContainText('The data below is from the last successful check.')
  await expect(kpi(page, 'Monitored hubs')).toHaveText('8')
  await expect(freeze.getByRole('table')).toBeVisible()
})

test.describe('phone (390 px)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('J10c: the Alerts page fits a phone without sideways scrolling', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: 'Open navigation' }).click()
    await page
      .getByRole('navigation', { name: 'Main' })
      .getByRole('button', { name: 'Alerts', exact: true })
      .click()
    await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
    await expect(kpi(page, 'Monitored hubs')).toHaveText('8')
    const noSideways = async () => {
      const { scroll, client } = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
      }))
      expect(scroll, 'page width').toBeLessThanOrEqual(client)
    }
    await noSideways()
    const button = page.getByRole('button', { name: 'Check now' })
    const box = (await button.boundingBox())!
    expect(box.x + box.width).toBeLessThanOrEqual(390)
    // The four summary figures sit in two columns, inside the screen.
    for (const label of ['Monitored hubs', 'Active rules', 'New alerts', 'Last checked']) {
      const b = (await kpi(page, label).boundingBox())!
      expect(b.x).toBeGreaterThanOrEqual(0)
      expect(b.x + b.width).toBeLessThanOrEqual(390)
    }
    for (const rule of [INDEX, FREEZE]) {
      const region = page.getByRole('region', { name: rule })
      await region.getByText(/Show current ranking/).click()
      await expect(region.getByRole('table')).toBeVisible()
      const overflow = await region.evaluate((e) => e.scrollWidth - e.clientWidth)
      expect(overflow, `${rule} panel width`).toBeLessThanOrEqual(0)
    }
    await page.getByText(/^\d+ earlier changes$/).click()
    await noSideways()
  })
})
