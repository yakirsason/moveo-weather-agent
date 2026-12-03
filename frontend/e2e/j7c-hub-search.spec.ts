// J7c Hubs page and location search (M12e, D77), on recorded US-only Open-Meteo Geocoding, Census and FEMA
// responses:
// - the table: Location / Region / a "⋯" menu per row, details on demand;
// - the shared Add / Relocate dialog: popular cities before typing, autocomplete from 3 characters after
//   350 ms (one request for fast typing; a stale response never renders), 6 results + "Show more", a common
//   misspelling, empty and error states, explicit address and coordinate search, explicit confirmation;
// - the same on a 390 px phone: no sideways scroll, the menu stays on screen, the dialog is a full sheet.
// Nothing is stored: every dialog here is closed before Activate / Apply.
import { expect, test, type Page, type Request } from '@playwright/test'
import { openAnalyst, showView } from './support.ts'

async function openHubs(page: Page) {
  await openAnalyst(page)
  const drawer = page.getByRole('button', { name: 'Open navigation' })
  if (await drawer.isVisible()) await drawer.click()
  await showView(page, 'Hubs')
  await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
}

/** Location-search requests, by query, from now on. */
function resolveQueries(page: Page): string[] {
  const queries: string[] = []
  page.on('request', (r: Request) => {
    if (r.url().endsWith('/api/hubs/resolve'))
      queries.push((r.postDataJSON() as { query: string }).query)
  })
  return queries
}

test('J7c: table, row menu, details and the location search dialog', async ({ page }) => {
  await openHubs(page)
  const table = page.getByRole('table')
  await expect(table.getByRole('columnheader')).toHaveText(['Location', 'Region', 'Actions'])
  const dallas = table.getByRole('row').filter({ hasText: 'Dallas, TX' }).first()
  await expect(dallas).toContainText('Dallas County, TX')
  await expect(dallas).toContainText('South')
  await expect(table).not.toContainText('48113') // FIPS only in the details

  // Details on demand.
  const toggle = dallas.getByRole('button', { name: /^Dallas, TX/ })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  const details = page.getByRole('definition')
  await expect(page.locator('dl[aria-label="Location details for Dallas, TX"]')).toContainText(
    '48113',
  )
  await expect(details.filter({ hasText: 'America/Chicago' })).toBeVisible()
  await toggle.click()
  await expect(table).not.toContainText('48113')

  // The "⋯" menu: keyboard, Escape returns focus, an outside click closes it.
  const menuButton = dallas.getByRole('button', { name: 'Actions for Dallas, TX' })
  await expect(menuButton).toHaveAttribute('aria-haspopup', 'menu')
  await menuButton.click()
  const menu = page.getByRole('menu', { name: 'Actions for Dallas, TX' })
  await expect(menu.getByRole('menuitem')).toHaveText(['Rename', 'Relocate', 'Archive'])
  await expect(menu.getByRole('menuitem', { name: 'Rename' })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(menu.getByRole('menuitem', { name: 'Relocate' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  await expect(menuButton).toBeFocused()
  await menuButton.click()
  await page.getByRole('heading', { name: 'Distribution hubs' }).click()
  await expect(menu).toHaveCount(0)

  // Add hub: popular cities before typing.
  const queries = resolveQueries(page)
  await page.getByRole('button', { name: 'Add hub' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add a hub' })
  const box = dialog.getByRole('combobox', { name: 'Location search' })
  await expect(box).toBeFocused()
  await expect(dialog.getByRole('listbox', { name: 'Popular US cities' })).toBeVisible()
  await expect(dialog.getByRole('option')).toHaveCount(8)

  // Rapid typing: one request, for the final text, after the debounce.
  await box.pressSequentially('mem', { delay: 60 })
  const options = dialog.getByRole('option')
  await expect(options.first()).toHaveAccessibleName('Memphis, TN · Shelby County')
  expect(queries).toEqual(['mem'])
  await expect(options).toHaveCount(6)
  await expect(dialog).not.toContainText('Outside the United States')
  await expect(box).toHaveAttribute('aria-expanded', 'true')
  await dialog.getByRole('button', { name: 'Show 14 more' }).click()
  await expect(options).toHaveCount(20)

  // Keyboard: arrows move the active option, Escape leaves the list first.
  await box.press('ArrowDown')
  await box.press('ArrowDown')
  await expect(box).toHaveAttribute('aria-activedescendant', /opt-1$/)
  await expect(options.nth(1)).toHaveAttribute('aria-selected', 'true')
  await box.press('Escape')
  await expect(box).not.toHaveAttribute('aria-activedescendant', /.+/)
  await expect(dialog).toBeVisible()

  // Short text: no request; a common misspelling finds the city.
  await box.fill('na')
  await expect(dialog.getByText('Type at least 3 letters.')).toBeVisible()
  await box.fill('nashvile')
  await expect(options.first()).toHaveAccessibleName('Nashville, TN · Davidson County')
  expect(queries).toEqual(['mem', 'nashvile'])

  // A stale response never renders: "atl…" is held back until after "memphis" has answered.
  let releaseStale: () => void = () => {}
  const stale = new Promise<void>((resolve) => (releaseStale = resolve))
  await page.route('**/api/hubs/resolve', async (route) => {
    if ((route.request().postDataJSON() as { query: string }).query === 'atlanta') await stale
    await route.continue().catch(() => {}) // the browser may have aborted it
  })
  await box.fill('atlanta')
  await expect.poll(() => queries.at(-1)).toBe('atlanta')
  await box.fill('memphis')
  await expect(options.first()).toHaveAccessibleName('Memphis, TN · Shelby County')
  releaseStale()
  await page.waitForTimeout(500)
  await expect(options.first()).toHaveAccessibleName('Memphis, TN · Shelby County')
  await expect(dialog).not.toContainText('Atlanta')
  await page.unroute('**/api/hubs/resolve')

  // Empty state.
  await box.fill('qqzzx')
  await expect(dialog.getByText('No US locations match “qqzzx”.')).toBeVisible()

  // Error state, then a retry that works.
  await page.route('**/api/hubs/resolve', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Location search is unavailable: HTTP 503' }),
    }),
  )
  await box.fill('memphis tn')
  await expect(dialog.getByRole('alert')).toHaveText('Location search is unavailable: HTTP 503')
  await page.unroute('**/api/hubs/resolve')
  await dialog.getByRole('button', { name: 'Try again' }).click()
  await expect(options).toHaveCount(1)
  await expect(options.first()).toHaveAccessibleName('Memphis, TN · Shelby County')

  // A street address is searched explicitly (no autocomplete request while typing).
  const before = queries.length
  await box.fill('125 N Main St, Memphis, TN 38103')
  await expect(dialog.getByText('Press Enter to search this address or coordinates.')).toBeVisible()
  await page.waitForTimeout(600)
  expect(queries.length).toBe(before)
  await box.press('Enter')
  await expect(options.first()).toHaveAccessibleName('125 N MAIN ST, MEMPHIS, TN, 38103')

  // Coordinates with the Search button; choosing runs the seven checks and waits for confirmation.
  await box.fill('35.14953, -90.04898')
  await dialog.getByRole('button', { name: 'Search' }).click()
  const coordinates = dialog.getByRole('option', { name: 'Coordinates 35.14953, -90.04898' })
  await coordinates.click()
  const checks = dialog.getByRole('list', { name: 'Validation checks' }).getByRole('listitem')
  await expect(checks).toHaveCount(7)
  await expect(checks.filter({ hasText: 'County (FIPS)' })).toContainText('47157')
  await expect(dialog.getByRole('button', { name: 'Activate hub' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Change' }).click() // back to the results
  await expect(coordinates).toBeVisible()
  await page.keyboard.press('Escape') // closes the dialog: nothing stored
  await expect(dialog).toHaveCount(0)
  await expect(page.getByText('8 active', { exact: true })).toBeVisible()

  // Relocate opens the same search; Nashville by coordinates validates to Davidson County (D73 H2).
  await page
    .getByRole('row')
    .filter({ hasText: 'Detroit, MI' })
    .getByRole('button', { name: 'Actions for Detroit, MI' })
    .click()
  await page.getByRole('menuitem', { name: 'Relocate' }).click()
  const relocate = page.getByRole('dialog', { name: 'Relocate Detroit, MI' })
  await relocate.getByRole('combobox', { name: 'Location search' }).fill('36.1627, -86.7816')
  await page.keyboard.press('Enter')
  await relocate.getByRole('option', { name: /^Coordinates 36\.16270/ }).click()
  const relocateChecks = relocate
    .getByRole('list', { name: 'Validation checks' })
    .getByRole('listitem')
  await expect(relocateChecks.filter({ hasText: 'County (FIPS)' })).toContainText('47037')
  await expect(relocate.getByRole('button', { name: 'Apply new location' })).toBeVisible()
  await relocate.getByRole('button', { name: 'Close' }).click()
  await expect(relocate).toHaveCount(0)
})

test.describe('phone (390 px, touch)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('J7c-m: compact rows, menu on screen, details, full-sheet search', async ({ page }) => {
    await openHubs(page)
    const noSideways = async () => {
      const { scroll, client } = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
      }))
      expect(scroll).toBeLessThanOrEqual(client)
    }
    await noSideways()
    const table = page.getByRole('table')
    await expect(table.getByRole('row').filter({ hasText: 'Dallas, TX' })).toContainText(
      'Dallas County, TX · South',
    )
    // Rows stay compact: two short lines, not a card of details and buttons.
    const rowHeight = (await table.getByRole('row').nth(1).boundingBox())!.height
    expect(rowHeight).toBeLessThanOrEqual(72)

    // The bottom row's menu stays inside the viewport.
    const lastRow = table.getByRole('row').last()
    await lastRow.scrollIntoViewIfNeeded()
    await lastRow.getByRole('button', { name: /^Actions for / }).click()
    const menu = page.getByRole('menu')
    await expect(menu).toBeVisible()
    const box = (await menu.boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(390)
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height).toBeLessThanOrEqual(844)
    await page.keyboard.press('Escape')

    // Details expand under the hub and fit the width.
    await table.getByRole('button', { name: /^Dallas, TX/ }).click()
    await expect(page.locator('dl[aria-label="Location details for Dallas, TX"]')).toContainText(
      '48113',
    )
    await noSideways()

    // The search is a full-height sheet with the input at the top.
    await page.getByRole('button', { name: 'Add hub' }).click()
    const dialog = page.getByRole('dialog', { name: 'Add a hub' })
    const sheet = (await dialog.boundingBox())!
    expect(sheet.width).toBeGreaterThanOrEqual(389)
    expect(sheet.height).toBeGreaterThanOrEqual(843)
    const input = (await dialog.getByRole('combobox').boundingBox())!
    expect(input.y).toBeLessThan(120)
    // A popular city runs the normal search; the result still needs a choice.
    await dialog.getByRole('option', { name: 'Memphis, TN' }).click()
    await expect(dialog.getByRole('combobox')).toHaveValue('Memphis, TN')
    const memphis = dialog.getByRole('option', { name: 'Memphis, TN · Shelby County' })
    await expect(memphis).toBeVisible()
    await expect(dialog.getByRole('button', { name: 'Activate hub' })).toHaveCount(0)
    await memphis.click()
    await expect(dialog.getByRole('button', { name: 'Activate hub' })).toBeVisible()
    await noSideways()
    await dialog.getByRole('button', { name: 'Close' }).click()
  })
})
