// J10 Alerts (D70, bonus A1): the demo recipe. A baseline check, then a seed hub is archived, then "Check
// now" in the Alerts view reports the rank shift it causes: Detroit (#8 of 8 on the building-loss index)
// becomes #7 of 7 and Minneapolis (#7) leaves the rule's hubs. Deterministic: recorded FEMA fixtures, no
// model call. The hub is restored in afterAll so the shared E2E database keeps its 8 active seed hubs.
import { expect, test } from '@playwright/test'
import type { AlertCheckResult, AlertsView } from '../src/api/client.ts'
import { openAnalyst, showView } from './support.ts'

const HUB_ID = 'minneapolis'
const RULE = 'Building-loss index, all active hubs'

test.afterAll(async ({ request }) => {
  await request.post(`/api/hubs/${HUB_ID}/restore`) // no-op when it is already active
})

test('J10: archive a hub, then Check now shows the rank-shift alert', async ({ page, request }) => {
  // The first check stores the baseline and never alerts.
  const baseline = await request.post('/api/alerts/check')
  expect(baseline.ok()).toBe(true)
  const before = (await (await request.get('/api/alerts')).json()) as AlertsView
  const index = before.rules.find((r) => r.rule.label === RULE)
  expect(index?.hubs?.map((h) => h.hub_name).slice(-2)).toEqual(['Minneapolis, MN', 'Detroit, MI'])

  await openAnalyst(page)
  await showView(page, 'Alerts')
  await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
  const panel = page.getByRole('region', { name: RULE })
  await expect(panel.getByText(/Baseline set|Checked/)).toBeVisible()

  const archived = await request.delete(`/api/hubs/${HUB_ID}`)
  expect(archived.ok()).toBe(true)

  const checked = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith('/api/alerts/check'),
  )
  await page.getByRole('button', { name: 'Check now' }).click()
  const result = (await (await checked).json()) as AlertCheckResult
  const events = (result.events ?? []).filter((e) => e.rule_label === RULE)
  const detroit = events.find((e) => e.hub_id === 'detroit')
  expect(detroit?.changes).toEqual(['rank'])
  expect([detroit?.previous?.rank, detroit?.current?.rank]).toEqual([8, 7])
  expect(events.find((e) => e.hub_id === HUB_ID)?.changes).toEqual(['left'])

  await expect(page.getByRole('status')).toContainText(/new alerts/)
  const list = panel.getByRole('list', { name: `Alerts for ${RULE}` })
  const row = list.getByRole('listitem').filter({ hasText: 'Detroit, MI' })
  await expect(row).toContainText('Rank')
  await expect(row).toContainText(/#8\s*→\s*#7/)
  await expect(row).toHaveClass(/bg-accent-soft/) // raised by the check just run
  const left = list.getByRole('listitem').filter({ hasText: 'Minneapolis, MN' })
  await expect(left).toContainText('Left')

  // The snapshot table shows the engine's values through the shared formatter (same text as the backend's
  // display rule) and no longer lists the archived hub.
  await panel.getByText(/Last good snapshot \(7 hubs\)/).click()
  const snapshot = panel.getByRole('table')
  await expect(snapshot.getByRole('row').filter({ hasText: 'Detroit, MI' })).toContainText(
    detroit?.current?.display ?? 'missing',
  )
  await expect(snapshot.getByText('Minneapolis, MN')).toHaveCount(0)
})
