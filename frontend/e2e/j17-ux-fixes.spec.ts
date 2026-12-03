// J17 Owner's hosted-QA fixes (M12, D81):
// - U1 an empty or whitespace-only hub name cannot be saved: inline message, aria-invalid, disabled button
//   (Rename, and the Add confirmation);
// - U2 each section opens at the top of the page; the Analyst gets back its own scroll position;
// - U4 the "scroll to the end" button sits in the composer's own row, above the box, on a page-coloured band,
//   never floating over a chart;
// - U5 the location dialog's confirmation stays on screen in short viewports (1280×600, 390×600, 844×390);
// - U6 a relocation that leaves a "Place, ST" name naming another state proposes the new name, applied with
//   the relocation.
// (U3, voice "Listening" only after the microphone starts, is in J9.)
import { expect, test, type Locator, type Page } from '@playwright/test'
import { ask, chart, nav, openAnalyst, showView } from './support.ts'

test.use({ reducedMotion: 'reduce' })

const NASHVILLE = '36.1627, -86.7816' // recorded: Davidson County, TN (47037)

async function openHubs(page: Page) {
  await openAnalyst(page)
  const drawer = page.getByRole('button', { name: 'Open navigation' })
  if (await drawer.isVisible()) await drawer.click()
  await showView(page, 'Hubs')
  await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
}

/** Switch section, through the drawer on a phone. */
async function go(page: Page, view: 'Analyst' | 'Hubs' | 'Alerts') {
  const drawer = page.getByRole('button', { name: 'Open navigation' })
  if (await drawer.isVisible()) {
    await drawer.click()
    await expect(nav(page)).toBeVisible()
    await showView(page, view)
    return
  }
  // Desktop: a plain DOM click. Playwright's scroll-into-view before a click scrolls the window to the top
  // for a button in the sticky sidebar column, which a real click never does; it would hide what U2 tests.
  await nav(page)
    .getByRole('button', { name: view, exact: true })
    .evaluate((el: HTMLElement) => el.click())
}

/** Review screenshots (not assertions): written only when J17_SHOTS names a folder. */
async function shot(page: Page, name: string) {
  const dir = process.env.J17_SHOTS
  if (dir) await page.screenshot({ path: `${dir}/${name}.png` })
}

const scrollY = (page: Page) => page.evaluate(() => Math.round(window.scrollY))

/** The element under the centre of `el` is `el` (or inside it): nothing covers it. */
async function uncovered(el: Locator): Promise<boolean> {
  return el.evaluate((e) => {
    const r = e.getBoundingClientRect()
    return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
  })
}

/** In the viewport and not covered: a control the user can reach without scrolling. */
async function expectReachable(page: Page, el: Locator) {
  await expect(el).toBeVisible()
  const box = (await el.boundingBox())!
  const vp = page.viewportSize()!
  expect(box.y, 'top inside the viewport').toBeGreaterThanOrEqual(0)
  expect(box.y + box.height, 'bottom inside the viewport').toBeLessThanOrEqual(vp.height)
  expect(await uncovered(el), 'not covered').toBe(true)
}

test('J17 U1: an empty hub name cannot be saved (Rename and Add)', async ({ page }) => {
  await openHubs(page)
  const patches: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'PATCH' && new URL(r.url()).pathname.startsWith('/api/hubs/'))
      patches.push(r.url())
  })

  // Rename: clearing the name, or leaving only spaces, disables Save and says why.
  await page.getByRole('button', { name: 'Actions for Dallas, TX' }).click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  const field = page.getByRole('textbox', { name: 'New hub name' })
  const save = page.getByRole('button', { name: 'Save', exact: true })
  await expect(field).not.toHaveAttribute('aria-invalid', /.*/)
  await expect(save).toBeEnabled()
  for (const blank of ['', '   ']) {
    await field.fill(blank)
    await expect(field).toHaveAttribute('aria-invalid', 'true')
    await expect(field).toHaveAccessibleDescription('Enter a hub name. It cannot be empty.')
    await expect(page.getByText('Enter a hub name. It cannot be empty.')).toBeVisible()
    await expect(save).toBeDisabled()
    await field.press('Enter') // no submit either
  }
  await shot(page, 'j17-u1-rename-1280')
  await field.fill('Dallas, TX')
  await expect(field).not.toHaveAttribute('aria-invalid', /.*/)
  await expect(page.getByText('Enter a hub name. It cannot be empty.')).toHaveCount(0)
  await expect(save).toBeEnabled()
  await page.getByRole('button', { name: 'Cancel' }).click()
  expect(patches).toEqual([])

  // Add: the proposed display name can be edited, but not emptied.
  await page.getByRole('button', { name: 'Add hub' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add a hub' })
  await dialog.getByRole('combobox', { name: 'Location search' }).fill(NASHVILLE)
  await dialog.getByRole('button', { name: 'Search' }).click()
  await dialog.getByRole('option', { name: /^Coordinates 36\.16270/ }).click()
  const name = dialog.getByRole('textbox', { name: 'Display name' })
  const activate = dialog.getByRole('button', { name: 'Activate hub' })
  await expect(name).toHaveValue('Davidson County, TN')
  await expect(activate).toBeEnabled()
  await name.fill('  ')
  await expect(name).toHaveAttribute('aria-invalid', 'true')
  await expect(name).toHaveAccessibleDescription('Enter a hub name. It cannot be empty.')
  await expect(activate).toBeDisabled()
  await shot(page, 'j17-u1-add-1280')
  await name.fill('Nashville DC')
  await expect(activate).toBeEnabled()
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect(page.getByText('8 active', { exact: true })).toBeVisible() // nothing stored
})

for (const vp of [
  { label: '1280', viewport: { width: 1280, height: 720 } },
  { label: '390', viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true },
]) {
  test.describe(`${vp.label} px`, () => {
    test.use({
      viewport: vp.viewport,
      hasTouch: vp.hasTouch ?? false,
      isMobile: vp.isMobile ?? false,
    })

    test(`J17 U2+U4 (${vp.label}): sections open at the top; the chat keeps its place; the jump button has its own row`, async ({
      page,
    }) => {
      await openAnalyst(page)
      await ask(page, 'Which distribution hubs are most at risk?')
      const first = await ask(
        page,
        'Compare Miami and Houston in terms of hurricane and flood exposure.',
      )
      await ask(page, 'What percentage of days in Denver last year had snowfall?')

      // U4: scrolled so the first answer's chart ends at the composer, the button shows in the composer's
      // own row, centred above the box, on the opaque band (not floating over the chart).
      const figure = chart(first.answer, 'bar_chart')
      await figure.evaluate((el) => {
        const r = el.getBoundingClientRect()
        window.scrollBy(0, r.bottom - window.innerHeight + 40)
      })
      const toEnd = page.getByRole('button', { name: 'Scroll to the end' })
      await expect(toEnd).toBeVisible()
      // Then put the chart's last bars right behind the button's row.
      const row = (await toEnd.boundingBox())!
      await figure.evaluate(
        (el, y) => {
          window.scrollBy(0, el.getBoundingClientRect().bottom - y)
        },
        row.y + row.height / 2,
      )
      const after = (await figure.boundingBox())!
      expect(Math.abs(after.y + after.height - (row.y + row.height / 2))).toBeLessThanOrEqual(2)
      await expect(toEnd).toBeVisible()
      const form = page
        .locator('form')
        .filter({ has: page.getByRole('textbox', { name: 'Question' }) })
      const [btn, formBox, composer, band] = await Promise.all([
        toEnd.boundingBox(),
        form.boundingBox(),
        page.getByRole('textbox', { name: 'Question' }).locator('..').boundingBox(),
        page.getByTestId('composer-band').boundingBox(),
      ])
      expect(btn!.y, 'inside the composer area').toBeGreaterThanOrEqual(formBox!.y)
      expect(btn!.y + btn!.height, 'above the question box').toBeLessThanOrEqual(composer!.y)
      const centre = btn!.x + btn!.width / 2
      expect(Math.abs(centre - (composer!.x + composer!.width / 2))).toBeLessThanOrEqual(2)
      // The band behind the composer area is opaque from 0.75 rem above the button down.
      await expect(page.getByTestId('composer-band')).toHaveCSS('opacity', '1')
      expect(band!.y).toBeLessThanOrEqual(btn!.y - 11)
      expect(band!.y + band!.height).toBeGreaterThanOrEqual(composer!.y + composer!.height)
      expect(band!.x).toBeLessThanOrEqual(btn!.x - 40)
      expect(await uncovered(toEnd)).toBe(true)
      await shot(page, `j17-u4-${vp.label}`)
      // At the end the row and band are gone; nothing sits between the last answer and the box.
      await toEnd.click()
      await expect(toEnd).toHaveCount(0)
      await expect(page.getByTestId('composer-band')).toHaveCSS('opacity', '0')

      // U2: leave the Analyst part-way down; Hubs and Alerts open at the top; the Analyst comes back where it was.
      await figure.scrollIntoViewIfNeeded()
      await page.evaluate(() => window.scrollTo(0, 300))
      await expect.poll(() => scrollY(page)).toBe(300)
      await go(page, 'Hubs')
      await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
      expect(await scrollY(page)).toBe(0)
      await page.evaluate(() => window.scrollTo(0, 120))
      await go(page, 'Alerts')
      await expect(page.getByRole('heading', { level: 2 }).first()).toBeVisible()
      expect(await scrollY(page)).toBe(0)
      await go(page, 'Analyst')
      await expect(page.getByRole('textbox', { name: 'Question' })).toBeVisible()
      await expect.poll(() => scrollY(page)).toBe(300)
    })
  })
}

test.describe('short viewports', () => {
  for (const vp of [
    { label: '1280x600', viewport: { width: 1280, height: 600 } },
    { label: '390x600', viewport: { width: 390, height: 600 }, touch: true },
    { label: '844x390', viewport: { width: 844, height: 390 }, touch: true },
  ]) {
    test.describe(vp.label, () => {
      test.use({ viewport: vp.viewport, hasTouch: vp.touch ?? false, isMobile: vp.touch ?? false })

      test(`J17 U5 (${vp.label}): the location confirmation stays reachable`, async ({ page }) => {
        await openHubs(page)
        await page.getByRole('button', { name: 'Add hub' }).click()
        const dialog = page.getByRole('dialog', { name: 'Add a hub' })
        await dialog.getByRole('combobox', { name: 'Location search' }).fill(NASHVILLE)
        await dialog.getByRole('button', { name: 'Search' }).click()
        await dialog.getByRole('option', { name: /^Coordinates 36\.16270/ }).click()
        await expect(dialog.getByRole('list', { name: 'Validation checks' })).toBeVisible()
        // The action row is a footer: on screen and usable without scrolling the checks.
        await expectReachable(page, dialog.getByRole('button', { name: 'Activate hub' }))
        await expectReachable(page, dialog.getByRole('textbox', { name: 'Display name' }))
        const d = (await dialog.boundingBox())!
        expect(d.y + d.height).toBeLessThanOrEqual(vp.viewport.height + 0.5)
        // The checks scroll inside the dialog body; the last check can be scrolled to.
        const last = dialog.getByRole('listitem').filter({ hasText: 'Duplicate county' })
        await last.scrollIntoViewIfNeeded()
        await expect(last).toBeInViewport()
        await expectReachable(page, dialog.getByRole('button', { name: 'Activate hub' }))
        await shot(page, `j17-u5-add-${vp.label}`)
        await dialog.getByRole('button', { name: 'Close' }).click()

        // Relocate with a proposed name (U6): the taller footer still fits.
        await page.getByRole('button', { name: 'Actions for Detroit, MI' }).click()
        await page.getByRole('menuitem', { name: 'Relocate' }).click()
        const relocate = page.getByRole('dialog', { name: 'Relocate Detroit, MI' })
        await relocate.getByRole('combobox', { name: 'Location search' }).fill(NASHVILLE)
        await page.keyboard.press('Enter')
        await relocate.getByRole('option', { name: /^Coordinates 36\.16270/ }).click()
        await expectReachable(page, relocate.getByRole('button', { name: 'Apply new location' }))
        await expectReachable(page, relocate.getByRole('textbox', { name: 'New name' }))
        await shot(page, `j17-u5-relocate-${vp.label}`)
        await relocate.getByRole('button', { name: 'Close' }).click()
      })
    })
  }
})

test.describe('U6 relocation name', () => {
  let hubId: string | null = null
  test.afterAll(async ({ request }) => {
    if (hubId) await request.delete(`/api/hubs/${hubId}`)
  })

  test('J17 U6: relocating "Memphis, MI" to Tennessee proposes and applies the new name', async ({
    page,
    request,
  }) => {
    // The owner's hosted case: a hub named for Michigan, moved to Tennessee.
    const resolved = await (
      await request.post('/api/hubs/resolve', { data: { query: 'Memphis' } })
    ).json()
    const memphis = resolved.candidates.find((c: { admin1: string }) => c.admin1 === 'Tennessee')
    const created = await request.post('/api/hubs', {
      data: { candidate: memphis, name: 'Memphis, MI' },
    })
    expect(created.ok()).toBe(true)
    hubId = ((await created.json()) as { hub_id: string }).hub_id

    await openHubs(page)
    await page.getByRole('button', { name: 'Actions for Memphis, MI' }).click()
    await page.getByRole('menuitem', { name: 'Relocate' }).click()
    const dialog = page.getByRole('dialog', { name: 'Relocate Memphis, MI' })
    await dialog.getByRole('combobox', { name: 'Location search' }).fill(NASHVILLE)
    await page.keyboard.press('Enter')
    await dialog.getByRole('option', { name: /^Coordinates 36\.16270/ }).click()
    const name = dialog.getByRole('textbox', { name: 'New name' })
    const apply = dialog.getByRole('button', { name: 'Apply new location' })
    await expect(name).toHaveValue('Davidson County, TN') // the Census-state name the Add flow proposes
    await expect(
      dialog.getByText('The current name, Memphis, MI, names another place.'),
    ).toBeVisible()
    await shot(page, 'j17-u6-relocate-name-1280')
    // Validated like any name (U1).
    await name.fill(' ')
    await expect(name).toHaveAttribute('aria-invalid', 'true')
    await expect(apply).toBeDisabled()
    await name.fill('Nashville, TN')
    await expect(apply).toBeEnabled()

    const patch = page.waitForRequest(
      (r) => r.method() === 'PATCH' && r.url().endsWith(`/api/hubs/${hubId}`),
    )
    await apply.click()
    const body = (await patch).postDataJSON() as { name?: string; candidate?: unknown }
    expect(body.name).toBe('Nashville, TN') // one request: relocation and name together
    expect(body.candidate).toBeTruthy()
    await expect(dialog).toHaveCount(0)
    await expect(
      page.getByText('Moved Memphis, MI to the new location and renamed it Nashville, TN.'),
    ).toBeVisible()
    const row = page.getByRole('table').getByRole('row').filter({ hasText: 'Nashville, TN' })
    await expect(row).toContainText('Davidson County, TN')
    const hub = (await (await request.get('/api/hubs')).json()).find(
      (h: { hub_id: string }) => h.hub_id === hubId,
    )
    expect([hub.name, hub.county_fips, hub.revision]).toEqual(['Nashville, TN', '47037', 2])

    // The name now matches its state: relocating within Tennessee by coordinates keeps it (no name field).
    await page.getByRole('button', { name: 'Actions for Nashville, TN' }).click()
    await page.getByRole('menuitem', { name: 'Relocate' }).click()
    const again = page.getByRole('dialog', { name: 'Relocate Nashville, TN' })
    await again.getByRole('combobox', { name: 'Location search' }).fill('35.14953, -90.04898')
    await page.keyboard.press('Enter')
    await again.getByRole('option', { name: /^Coordinates 35\.14953/ }).click()
    await expect(again.getByRole('button', { name: 'Apply new location' })).toBeVisible()
    await expect(again.getByRole('textbox', { name: 'New name' })).toHaveCount(0)
    await again.getByRole('button', { name: 'Close' }).click()
  })
})
