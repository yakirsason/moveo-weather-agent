// J10 Alerts (D70, bonus A1; M12f UX, D78; M12h refinement, D80). Deterministic: recorded FEMA, Census and
// GeoNames fixtures and the e2e server's weather series; no model call.
//
// J10a walks the monitoring states on the real backend: not started -> Check now -> "Monitoring started"
// (baseline) -> "No changes" -> a hub is added (Memphis, TN: #7 of 9 on the building-loss index), so Minneapolis
// and Detroit move down one place: ONE network event (not a risk change) that opens to every alert -> the hub is
// relocated (Shelby County -> Davidson County), so its own value changes: a risk change explained in words ->
// the hub is archived (one network event again). The hub stays archived; the shared E2E database keeps its 8
// active seed hubs.
// J10b shows incomplete data and a failed check with recorded responses (a source failure and partial ERA5
// coverage cannot be produced by the e2e server); coverage is stated once above the ranking.
// J10c checks the page at 390 px. J10d renders the owner's deployed check (Chico, CA added 8th of 10 on freezing
// days; St. Louis, MO moved 4th -> 5th because Denver, CO rose from 5 to 7 and now ranks above it) from a
// recorded response at 1280 px, twice (M12j, D82): as stored before D82 (St. Louis carries the over-broad
// "mixed, Chico, CA joined"; the page verifies it against the check and does not name Chico) and as the
// backend derives it now (St. Louis names Denver). With ALERTS_SCREENSHOTS=<dir> it also saves screenshots at
// 1280 and 390 px.
import { expect, test, type Locator, type Page } from '@playwright/test'
import type {
  AlertCheckResult,
  AlertEvent,
  AlertHubState,
  AlertMetricView,
  AlertRuleStatus,
  AlertsView,
} from '../src/api/client.ts'
import { openAnalyst, showView } from './support.ts'

const INDEX = 'Building-loss index, all active hubs'
const FREEZE = 'Freezing days, last 90 days, all active hubs'
let addedHubId: string | null = null

test.afterAll(async ({ request }) => {
  if (addedHubId) await request.delete(`/api/hubs/${addedHubId}`) // 409 when already archived: fine
})

function headline(page: Page): Locator {
  return page
    .getByRole('status')
    .filter({ hasText: /^(Monitoring|No changes|\d+ changes?|Nothing)/ })
}

/** A tile (label, figure, note) of the monitoring summary. */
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

/** The items (rows and network events) of the latest check with changes. */
function latestItems(page: Page): Locator {
  return page.locator('[data-check="latest"] ul[data-section] > li')
}

/** Every alert of the latest check is in the page once (network alerts inside their event), marked new,
 * and the headline counts the items the reader sees and, when grouped, the alerts. */
async function expectEveryNewAlertShown(page: Page, result: AlertCheckResult) {
  const events = result.events ?? []
  const fresh = page.locator('[data-alert][data-new="true"]')
  await expect(fresh).toHaveCount(events.length)
  const ids = await fresh.evaluateAll((els) => els.map((e) => e.getAttribute('data-alert')))
  expect(ids.sort()).toEqual(events.map((e) => e.id).sort())
  const items = await latestItems(page).count()
  await expect(headline(page)).toContainText(
    `${items} ${items === 1 ? 'change' : 'changes'} in the last check`,
  )
  if (items !== events.length)
    await expect(headline(page)).toContainText(`(${events.length} alerts)`)
}

/** The network event of the latest check (one per check). */
function networkEvent(page: Page): Locator {
  return page.locator('[data-check="latest"] li[data-network]')
}

/** A single change row of the latest check. */
function changeRow(page: Page, hub: string, kind: string): Locator {
  return page
    .locator(`[data-check="latest"] li[data-kind="${kind}"][data-alert]`)
    .filter({ has: page.locator('[data-hub]', { hasText: hub }) })
}

test('J10a: baseline, no changes, one network event and a risk change', async ({
  page,
  request,
}) => {
  const before = (await (await request.get('/api/alerts')).json()) as AlertsView
  expect(before.rules.every((r) => r.last_checked_at == null)).toBe(true) // the first check of this run

  await openAnalyst(page)
  await showView(page, 'Alerts')
  await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
  // Monitoring status, last check and how checks run (manual: no internal schedule exists).
  await expect(kpi(page, 'Status')).toHaveText('Not started')
  await expect(kpi(page, 'Last check')).toHaveText('—')
  await expect(kpi(page, 'Checks')).toHaveText('Manual')
  await expect(tile(page, 'Checks')).toContainText(
    'Checks run when someone presses Check now. No automatic schedule is set up.',
  )
  await expect(headline(page)).toContainText('Monitoring has not started')
  await expect(page.getByRole('region', { name: INDEX })).toContainText('Not started')

  // Initial baseline: monitoring started, nothing alerted, the rankings are collapsed.
  const baseline = await checkNow(page)
  expect(baseline.events ?? []).toEqual([])
  await expect(headline(page)).toContainText('Monitoring started')
  await expect(headline(page)).toContainText('Changes will appear after the next check')
  await expect(kpi(page, 'Status')).toHaveText('Active')
  await expect(tile(page, 'Status')).toContainText('Watching 2 rules, 8 hubs')
  await expect(kpi(page, 'Last check')).toHaveText(/^Today, \d{1,2}:\d{2}/)
  await expect(tile(page, 'Last check')).toContainText('All 2 rules compared')
  const index = page.getByRole('region', { name: INDEX })
  await expect(index.getByText('Monitoring started', { exact: true })).toBeVisible()
  await expect(index).toContainText('Higher means more risk to facilities') // the rule in plain words
  await expect(page.getByRole('region', { name: FREEZE })).toContainText(
    'The number of days with a minimum temperature below 0 °C in the rolling last 90 days',
  )
  await expect(index.getByRole('table')).toBeHidden() // collapsed by default
  await expect(index.getByText('Show current ranking (8 hubs)')).toBeVisible()

  // No changes.
  const same = await checkNow(page)
  expect(same.events ?? []).toEqual([])
  await expect(headline(page)).toContainText('No changes')
  await expect(index.getByText('No changes', { exact: true })).toBeVisible()

  // A hub is added: the hubs below it move down although their values are unchanged. All of it is ONE
  // network event, closed by default, that opens to every alert per rule.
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
    expect(e.hubs_joined).toEqual([hub.name]) // D82: Memphis (7th) ranks above both
    expect(e.hubs_crossed).toEqual([])
    expect(e.previous?.display).toBe(e.current?.display)
  }
  expect((added.events ?? []).every((e) => !e.changes.includes('value'))).toBe(true)
  await expectEveryNewAlertShown(page, added)
  await expect(tile(page, 'Status')).toContainText('Watching 2 rules, 9 hubs')
  await expect(latestItems(page)).toHaveCount(1) // every alert in one event
  await expect(headline(page)).toContainText('1 network change')
  const net = networkEvent(page)
  await expect(net).toContainText(`${hub.name} was added to monitoring`)
  await expect(net).toContainText('2 rules')
  await expect(net).toContainText(/other hubs? moved down one place\. Values did not change\./)
  await expect(page.locator('[data-check="latest"] [data-kind="risk"]')).toHaveCount(0)
  const detroit = net.locator('[data-alert]').filter({ hasText: 'Detroit, MI' })
  await expect(detroit).toBeHidden() // closed by default
  await net.locator('summary').click()
  await expect(detroit).toBeVisible()
  await expect(detroit).toContainText('Moved from 8th to 9th of 9; its value did not change')
  await expect(
    net.getByRole('list', { name: INDEX }).locator('[data-alert]').filter({ hasText: hub.name }),
  ).toContainText('Added, ranked 7th of 9')

  // Risk change: the hub is relocated to another county; its own value changes, explained in words.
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
  const riskRow = changeRow(page, hub.name, 'risk')
  await expect(riskRow).toHaveCount(1)
  await expect(riskRow).toContainText('Risk change')
  await expect(riskRow.locator('[data-figure="value"]')).toHaveText(
    new RegExp(`${risk?.previous?.display}\\s*→\\s*${risk?.current?.display}\\s*\\$ per \\$1M/yr`), // D79
  )
  await expect(riskRow).toContainText(
    new RegExp(
      `Building-loss index (rose|fell) from \\$${risk?.previous?.display} to \\$${risk?.current?.display} per \\$1M of building value after the hub was renamed, moved or restored \\(revision 1 to 2\\)\\.`,
    ),
  )
  await expect(riskRow).not.toContainText('The value changed')
  await expect(changeRow(page, hub.name, 'hub')).toContainText('Hub updated') // freezing days: same value
  // Sections: risk and exposure first, network activity apart.
  await expect(page.locator('[data-check="latest"] ul[data-section]').first()).toHaveAttribute(
    'data-section',
    'risk',
  )
  await expect(
    page.locator('[data-check="latest"] ul[data-section="network"] [data-kind="hub"]'),
  ).toHaveCount(1)
  await expectEveryNewAlertShown(page, relocated)

  // The hub is archived: one network event again; the hubs below move up.
  expect((await request.delete(`/api/hubs/${hub.hub_id}`)).ok()).toBe(true)
  const archived = await checkNow(page)
  await expectEveryNewAlertShown(page, archived)
  await expect(networkEvent(page)).toContainText(`${hub.name} was removed from monitoring`)
  await expect(networkEvent(page)).toContainText('moved up one place')
  await networkEvent(page).locator('summary').click()
  await expect(
    networkEvent(page).locator('[data-alert]').filter({ hasText: 'Detroit, MI' }).first(),
  ).toContainText('Moved from 9th to 8th of 8')
  await expect(tile(page, 'Status')).toContainText('Watching 2 rules, 8 hubs')

  // History is kept behind a count; the ranking opens on demand: bars with the engine's display text.
  await expect(page.getByText(/^\d+ earlier changes?$/)).toBeVisible()
  await index.getByText('Show current ranking (8 hubs)').click()
  const table = index.getByRole('table')
  await expect(table).toBeVisible()
  await expect(index.getByText('Hide current ranking (8 hubs)')).toBeVisible()
  const view = (await (await request.get('/api/alerts')).json()) as AlertsView
  const det = view.rules
    .find((r) => r.rule.label === INDEX)
    ?.hubs?.find((h) => h.hub_id === 'detroit')
  await expect(
    table.getByRole('row').filter({ hasText: 'Detroit, MI' }).locator('[data-value]'),
  ).toHaveText(det?.display ?? 'missing')
  await expect(table.locator('[data-value]')).toHaveCount(8)
  await expect(table.getByText(hub.name)).toHaveCount(0)
})

/** A recorded GET /api/alerts with the freezing-days rule not compared (a source failure) and its last good
 * ranking at 83 of 90 days (the ERA5 delay) for every hub but Denver (80 of 90). */
async function withIncompleteData(page: Page) {
  await page.route(/\/api\/alerts(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const response = await route.fetch()
    const body = (await response.json()) as AlertsView
    const freeze = body.rules.find((r) => r.rule.label === FREEZE)!
    freeze.last_status = 'incomplete'
    freeze.last_detail =
      'Open-Meteo ERA5 did not respond for Denver, CO (timeout). Not compared; the last good snapshot is kept and no alert was raised.'
    for (const h of freeze.hubs ?? [])
      h.cell = {
        ...h.cell,
        coverage: { valid_days: h.hub_id === 'denver' ? 80 : 83, expected_days: 90 },
      }
    await route.fulfill({ response, json: body })
  })
}

test('J10b: incomplete data and a failed check keep the last good data; coverage stated once', async ({
  page,
}) => {
  await withIncompleteData(page)
  await openAnalyst(page)
  await showView(page, 'Alerts')
  const freeze = page.getByRole('region', { name: FREEZE })
  await expect(freeze.getByText('Not compared', { exact: true })).toBeVisible()
  await expect(freeze).toContainText(
    'Some source data could not be loaded, so this rule was not compared',
  )
  await expect(freeze).toContainText('Open-Meteo ERA5 did not respond for Denver, CO (timeout).')
  const coverage = freeze.locator('[data-coverage]')
  await expect(coverage).toContainText('83 of 90 days available — 7 days missing.')
  await expect(coverage).toContainText('For 7 of 8 hubs; the others are marked in the ranking.')
  await expect(coverage).toContainText('Missing days are left out, never counted as 0.')
  await expect(page.getByText('1 rule not compared.')).toBeVisible()
  await expect(kpi(page, 'Status')).toHaveText('Needs attention')
  await expect(tile(page, 'Last check')).toContainText('1 of 2 rules not compared')
  await freeze.getByText(/Show current ranking/).click()
  const table = freeze.getByRole('table')
  await expect(table.getByText('83/90 days')).toHaveCount(0) // stated once above, not on every row
  await expect(table.getByRole('row').filter({ hasText: 'Denver, CO' })).toContainText('80/90 days')

  // The check request fails: the error is explained and the last good data stays on screen.
  await page.route('**/api/alerts/check', (route) =>
    route.fulfill({ status: 500, json: { detail: 'The alert check is unavailable.' } }),
  )
  await page.getByRole('button', { name: 'Check now' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('The check failed.')
  await expect(alert).toContainText('The alert check is unavailable.')
  await expect(alert).toContainText('The data below is from the last successful check.')
  await expect(tile(page, 'Status')).toContainText('2 rules')
  await expect(table).toBeVisible()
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
    await expect(tile(page, 'Status')).toContainText('Watching 2 rules, 8 hubs')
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
    // The summary tiles sit inside the screen.
    for (const label of ['Status', 'Last check', 'Checks']) {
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
    await page.getByText(/^\d+ earlier changes?$/).click()
    await networkEvent(page).locator('summary').click()
    await noSideways()
  })
})

// --------------------------------------------------------------------------- the owner's deployed check

const LOSS: AlertMetricView = {
  metric_id: 'aggregate_building_loss_rate',
  label: 'Building-loss index',
  unit: '$ per $1M/yr',
  dimension: 'physical_asset_risk',
  decimals: 2,
  significant_digits: 3,
  min_decimals: 0,
  display_floor: 0.01,
}

const FREEZING: AlertMetricView = {
  metric_id: 'freezing_days',
  label: 'Freezing days — 2026-09-04..2026-12-02',
  unit: 'days',
  dimension: 'disruption_exposure',
  decimals: 0,
  period: { start: '2026-09-04', end: '2026-12-02' },
}

const NAMES: Record<string, string> = {
  houston: 'Houston, TX',
  miami: 'Miami, FL',
  st_louis: 'St. Louis, MO',
  denver: 'Denver, CO',
  dallas: 'Dallas, TX',
  chicago: 'Chicago, IL',
  chico: 'Chico, CA',
  memphis: 'Memphis, TN',
  minneapolis: 'Minneapolis, MN',
  detroit: 'Detroit, MI',
}

function state(
  id: string,
  value: number,
  rank: number,
  of: number,
  metric: AlertMetricView,
): AlertHubState {
  const weather = metric === FREEZING
  return {
    hub_id: id,
    hub_name: NAMES[id],
    revision: 1,
    cell: {
      status: 'value',
      value,
      ...(weather ? { coverage: { valid_days: 84, expected_days: 90 } } : {}),
    },
    display: value.toLocaleString('en-US', { maximumFractionDigits: 0 }),
    rank,
    ranked_of: of,
    comparable: true,
  }
}

/** A recorded GET /api/alerts as the deployment showed it after Chico, CA was added (values illustrative).
 * `shape`: 'stored' = the events as stored before D82 (over-broad `hubs_joined`, no `hubs_crossed`);
 * 'derived' = the same check as the D82 backend derives it. */
function ownerView(now: Date, shape: 'stored' | 'derived' = 'derived'): AlertsView {
  const d82 = shape === 'derived'
  const at = now.toISOString()
  const yesterday = new Date(now.getTime() - 26 * 3600 * 1000).toISOString()
  const index: [string, number][] = [
    ['houston', 1895],
    ['miami', 1637],
    ['st_louis', 1419],
    ['denver', 1355],
    ['dallas', 1226],
    ['chicago', 1219],
    ['chico', 1004],
    ['memphis', 951],
    ['minneapolis', 894],
    ['detroit', 749],
  ]
  const freezing: [string, number, number][] = [
    ['minneapolis', 14, 1],
    ['detroit', 11, 2],
    ['chicago', 9, 3],
    ['denver', 7, 4],
    ['st_louis', 5, 5],
    ['memphis', 4, 6],
    ['dallas', 2, 7],
    ['chico', 1, 8],
    ['houston', 0, 9],
    ['miami', 0, 9],
  ]
  const rule = (
    id: string,
    label: string,
    description: string,
    metric: AlertMetricView,
    hubs: AlertHubState[],
  ) =>
    ({
      rule: {
        id,
        label,
        description,
        metric: { metric_id: metric.metric_id },
        order: 'desc',
        conditions: ['value', 'rank', 'status', 'revision'],
      },
      last_checked_at: at,
      last_status: 'ok',
      last_good_at: at,
      metric,
      hubs,
    }) as AlertRuleStatus
  const rules = [
    rule(
      'building_loss_index',
      INDEX,
      "FEMA's long-run expected yearly building loss from 10 natural hazards, in dollars per $1M of building value. Higher means more risk to facilities and stored stock.",
      LOSS,
      index.map(([id, v], i) => state(id, v, i + 1, 10, LOSS)),
    ),
    rule(
      'freezing_days_90d',
      FREEZE,
      'The number of days with a minimum temperature below 0 °C in the rolling last 90 days (ERA5 modelled history). Frost and ice slow yard, dock and road operations.',
      FREEZING,
      freezing.map(([id, v, r]) => state(id, v, r, 10, FREEZING)),
    ),
  ]
  rules[1].rule.metric = { metric_id: 'freezing_days', period: { relative: 'last_n_days', n: 90 } }
  let n = 0
  const ev = (
    ruleId: string,
    label: string,
    metric: AlertMetricView,
    hub: string,
    extra: Partial<AlertEvent>,
  ): AlertEvent => ({
    id: `e${++n}`,
    rule_id: ruleId,
    rule_label: label,
    checked_at: at,
    hub_id: hub,
    hub_name: NAMES[hub],
    changes: ['rank'],
    metric,
    message: `${NAMES[hub]}: recorded alert.`,
    ...extra,
  })
  const shift = (
    ruleId: string,
    label: string,
    metric: AlertMetricView,
    hub: string,
    value: number,
    from: number,
  ) =>
    ev(ruleId, label, metric, hub, {
      rank_cause: 'hub_set',
      hubs_joined: ['Chico, CA'],
      ...(d82 ? { hubs_crossed: [] } : {}),
      previous: state(hub, value, from, 9, metric),
      current: state(hub, value, from + 1, 10, metric),
    })
  const events: AlertEvent[] = [
    // Denver was level with St. Louis (5 days, both 4th); it rose to 7 and now ranks above it
    ev('freezing_days_90d', FREEZE, FREEZING, 'denver', {
      changes: ['value'],
      previous: state('denver', 5, 4, 9, FREEZING),
      current: state('denver', 7, 4, 10, FREEZING),
    }),
    ev('freezing_days_90d', FREEZE, FREEZING, 'st_louis', {
      ...(d82
        ? { rank_cause: 'other_hubs', hubs_crossed: ['Denver, CO'] }
        : { rank_cause: 'mixed', hubs_joined: ['Chico, CA'] }), // stored: Chico (8th) named although below
      previous: state('st_louis', 5, 4, 9, FREEZING),
      current: state('st_louis', 5, 5, 10, FREEZING),
    }),
    ev('freezing_days_90d', FREEZE, FREEZING, 'chico', {
      changes: ['joined'],
      previous: null,
      current: state('chico', 1, 8, 10, FREEZING),
    }),
    shift('freezing_days_90d', FREEZE, FREEZING, 'houston', 0, 8),
    shift('freezing_days_90d', FREEZE, FREEZING, 'miami', 0, 8),
    ev('building_loss_index', INDEX, LOSS, 'chico', {
      changes: ['joined'],
      previous: null,
      current: state('chico', 1004, 7, 10, LOSS),
    }),
    shift('building_loss_index', INDEX, LOSS, 'memphis', 951, 7),
    shift('building_loss_index', INDEX, LOSS, 'minneapolis', 894, 8),
    shift('building_loss_index', INDEX, LOSS, 'detroit', 749, 9),
    ev('freezing_days_90d', FREEZE, FREEZING, 'chicago', {
      checked_at: yesterday,
      changes: ['value'],
      previous: state('chicago', 8, 3, 9, FREEZING),
      current: state('chicago', 9, 3, 9, FREEZING),
    }),
  ]
  return { rules, events }
}

const ST_LOUIS = {
  stored:
    "Moved from 4th to 5th because other hubs' values changed. Its own value did not change (5 days).",
  derived:
    'Moved from 4th to 5th because Denver, CO now ranks above it. Its own value did not change (5 days).',
}

test.describe("the owner's deployed check (1280 px)", () => {
  test.use({ viewport: { width: 1280, height: 900 } })

  for (const shape of ['stored', 'derived'] as const) {
    test(`J10d (${shape}): one network event, causes only from the actual changes, coverage once`, async ({
      page,
    }) => {
      const data = ownerView(new Date(), shape)
      await page.route(/\/api\/alerts(\?.*)?$/, (route) =>
        route.request().method() === 'GET' ? route.fulfill({ json: data }) : route.fallback(),
      )
      await openAnalyst(page)
      await showView(page, 'Alerts')
      await expect(kpi(page, 'Status')).toHaveText('Active')
      await expect(tile(page, 'Status')).toContainText('Watching 2 rules, 10 hubs')
      await expect(kpi(page, 'Last check')).toHaveText(/^Today, /)
      await expect(kpi(page, 'Checks')).toHaveText('Manual')
      await expect(headline(page)).toContainText('3 changes in the last check')
      await expect(headline(page)).toContainText(
        '1 exposure change · 1 ranking change · 1 network change (9 alerts)',
      )

      // Separate sections: exposure, ranking, network activity.
      await expect(page.locator('[data-check="latest"] ul[data-section]')).toHaveCount(3)
      const denver = changeRow(page, 'Denver, CO', 'risk')
      await expect(denver).toContainText('Exposure change')
      await expect(denver).toContainText(
        'Freezing days rose from 5 to 7 in the last 90 days (two more days with a modelled minimum below 0 °C).',
      )
      // D82 (owner finding D5): Chico, CA was added 8th, below St. Louis (5th), so it is never named as the
      // cause of St. Louis's move; the move stays a ranking change, outside the Chico network event.
      const stLouis = changeRow(page, 'St. Louis, MO', 'ranking')
      await expect(stLouis).toContainText(ST_LOUIS[shape])
      await expect(stLouis).not.toContainText('Chico')
      const net = networkEvent(page)
      await expect(net).toContainText('Chico, CA was added to monitoring')
      await expect(net).toContainText(
        '2 rules · 5 other hubs moved down one place. Values did not change.',
      )
      await expect(net.locator('[data-alert]')).toHaveCount(7)
      await expect(net.locator('[data-alert]').filter({ hasText: 'St. Louis, MO' })).toHaveCount(0)
      await expect(net.locator('[data-alert]').first()).toBeHidden()

      // Coverage once above the ranking; no per-row coverage; rankings collapsed; ties share their rank.
      const freeze = page.getByRole('region', { name: FREEZE })
      await expect(freeze.locator('[data-coverage]')).toContainText(
        '84 of 90 days available — 6 days missing. Same for all 10 hubs.',
      )
      await expect(freeze.getByRole('table')).toBeHidden()
      await expect(page.getByRole('region', { name: INDEX }).getByRole('table')).toBeHidden()

      const dir = process.env.ALERTS_SCREENSHOTS
      if (dir) await page.screenshot({ path: `${dir}/alerts-1280-${shape}.png`, fullPage: true })

      await freeze.getByText('Show current ranking (10 hubs)').click()
      const table = freeze.getByRole('table')
      await expect(table.getByText('84/90 days')).toHaveCount(0)
      await expect(table.getByRole('row').filter({ hasText: 'Houston, TX' })).toContainText(
        '9 tied',
      )
      await expect(table.getByRole('row').filter({ hasText: 'Miami, FL' })).toContainText('9 tied')
      await expect(table.getByRole('row').filter({ hasText: 'St. Louis, MO' })).not.toContainText(
        'tied',
      )
      await expect(
        table.getByRole('row').filter({ hasText: 'Denver, CO' }).locator('[data-value]'),
      ).toHaveText('7')
      await net.locator('summary').click()
      await expect(
        net
          .getByRole('list', { name: INDEX })
          .locator('[data-alert]')
          .filter({ hasText: 'Chico, CA' }),
      ).toContainText('Added, ranked 7th of 10')
      if (dir)
        await page.screenshot({ path: `${dir}/alerts-1280-${shape}-open.png`, fullPage: true })
    })
  }
})

test.describe("the owner's deployed check (390 px)", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('J10d-m: the grouped event and the bar ranking fit a phone', async ({ page }) => {
    const data = ownerView(new Date())
    await page.route(/\/api\/alerts(\?.*)?$/, (route) =>
      route.request().method() === 'GET' ? route.fulfill({ json: data }) : route.fallback(),
    )
    await page.goto('/')
    await page.getByRole('button', { name: 'Open navigation' }).click()
    await page
      .getByRole('navigation', { name: 'Main' })
      .getByRole('button', { name: 'Alerts', exact: true })
      .click()
    await expect(kpi(page, 'Status')).toHaveText('Active')
    const dir = process.env.ALERTS_SCREENSHOTS
    if (dir) await page.screenshot({ path: `${dir}/alerts-390.png`, fullPage: true })
    await networkEvent(page).locator('summary').click()
    const freeze = page.getByRole('region', { name: FREEZE })
    await freeze.getByText('Show current ranking (10 hubs)').click()
    await expect(freeze.getByRole('table')).toBeVisible()
    for (const region of [freeze, networkEvent(page)]) {
      const overflow = await region.evaluate((e) => e.scrollWidth - e.clientWidth)
      expect(overflow).toBeLessThanOrEqual(0)
    }
    const { scroll, client } = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }))
    expect(scroll).toBeLessThanOrEqual(client)
    if (dir) await page.screenshot({ path: `${dir}/alerts-390-open.png`, fullPage: true })
  })
})
