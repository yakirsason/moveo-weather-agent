// J11 Mobile and layout (M12, D74): on a phone (390 px, touch) every form field is at least 16 px (no iOS
// focus zoom), nothing scrolls sideways, and the Hubs action menus (M12e: Rename, Relocate, Archive under
// "⋯") and the rename field are on screen and usable; at 768 and 1440 px the welcome hub names and the Hubs
// table fit without truncation or a sideways scrollbar. The open conversation is marked only on the Analyst view, and
// "New analysis" puts the cursor in the question box.
import { expect, test, type Locator, type Page } from '@playwright/test'
import { ask, GOLDEN_ORDER, nav, openAnalyst, showView } from './support.ts'

/** Font sizes (px) of every rendered input, textarea and select, by accessible name or type. */
async function fieldSizes(page: Page): Promise<{ field: string; px: number }[]> {
  return page.evaluate(() =>
    [...document.querySelectorAll('input, textarea, select')]
      .filter((el) => el.getClientRects().length > 0)
      .map((el) => ({
        field: el.getAttribute('aria-label') ?? (el as HTMLInputElement).type,
        px: parseFloat(getComputedStyle(el).fontSize),
      })),
  )
}

async function expectFieldsAtLeast16px(page: Page, expected: string[]) {
  const sizes = await fieldSizes(page)
  for (const name of expected) expect(sizes.map((s) => s.field)).toContain(name)
  for (const s of sizes) expect(s.px, `${s.field} font size`).toBeGreaterThanOrEqual(16)
}

async function expectNoSidewaysScroll(page: Page) {
  const { scroll, client } = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth,
    client: document.documentElement.clientWidth,
  }))
  expect(scroll, 'page width').toBeLessThanOrEqual(client)
}

/** The element shows its whole text: it does not overflow itself (ellipsis) or its cell, and the cell does
 * not overflow either. */
async function expectNotTruncated(el: Locator) {
  const m = await el.evaluate((e) => {
    const cell = e.closest('td, dd') ?? e.parentElement!
    const inline = getComputedStyle(e).display === 'inline'
    return {
      self: inline ? 0 : e.scrollWidth - e.clientWidth,
      cell: cell.scrollWidth - cell.clientWidth,
      right: e.getBoundingClientRect().right - cell.getBoundingClientRect().right,
    }
  })
  const name = await el.textContent()
  expect(m.self, `${name} is not truncated`).toBeLessThanOrEqual(0)
  expect(m.cell, `${name}'s cell does not overflow`).toBeLessThanOrEqual(0)
  expect(m.right, `${name} ends inside its cell`).toBeLessThanOrEqual(0.5)
}

/** The element is on screen horizontally (not pushed past the right edge) and inside its table cell (not
 * spilling over a neighbouring column). */
async function expectWithinWidth(page: Page, el: Locator) {
  const box = await el.boundingBox()
  const width = page.viewportSize()!.width
  expect(box, 'element has a box').not.toBeNull()
  expect(box!.x).toBeGreaterThanOrEqual(0)
  expect(box!.x + box!.width).toBeLessThanOrEqual(width)
  const spill = await el.evaluate((e) => {
    const cell = e.closest('td')
    if (!cell) return 0
    const c = cell.getBoundingClientRect()
    const r = e.getBoundingClientRect()
    return Math.max(c.left - r.left, r.right - c.right)
  })
  expect(spill, 'element stays inside its cell').toBeLessThanOrEqual(0.5)
}

async function openDrawer(page: Page) {
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await expect(nav(page)).toBeVisible()
}

test.describe('phone (390 px, touch)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('J11a: 16 px fields, no sideways scroll, Hubs actions and rename usable', async ({
    page,
  }) => {
    await openAnalyst(page)
    await expectNoSidewaysScroll(page)
    await expectFieldsAtLeast16px(page, ['Question'])
    // D74 U16: the network card is compact, at most about a third of the phone screen.
    const network = page
      .getByRole('heading', { name: 'Your distribution network' })
      .locator('xpath=ancestor::div[contains(@class, "rounded-panel")][1]')
    expect((await network.boundingBox())!.height).toBeLessThanOrEqual(844 / 3)
    const answer = await ask(page, 'Which distribution hubs are most at risk?')
    await expect(answer.answer.getByRole('table')).toBeVisible()
    await expectNoSidewaysScroll(page)

    // Conversation rename (in the drawer): the actions show without hover on touch screens.
    await openDrawer(page)
    const item = nav(page)
      .getByRole('listitem')
      .filter({ has: page.locator('[aria-current="true"]') })
    await item.getByRole('button', { name: /^Rename/ }).click()
    await expect(nav(page).getByRole('textbox', { name: 'Conversation name' })).toBeFocused()
    await expectFieldsAtLeast16px(page, ['Conversation name'])
    await page.keyboard.press('Escape')

    await nav(page).getByRole('button', { name: 'Hubs', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
    await expectNoSidewaysScroll(page)
    const table = page.getByRole('table')
    for (const name of GOLDEN_ORDER) {
      const row = table.getByRole('row').filter({ hasText: name })
      await expectNotTruncated(row.getByText(name, { exact: true }))
      // M12e (D77): the actions are in one "⋯" menu per row.
      const menu = row.getByRole('button', { name: `Actions for ${name}` })
      await expect(menu).toBeVisible()
      await expectWithinWidth(page, menu)
    }

    // The rename field is on screen, 16 px, and takes typing; Cancel leaves the hub unchanged.
    const dallas = table.getByRole('row').filter({ hasText: 'Dallas, TX' })
    await dallas.getByRole('button', { name: 'Actions for Dallas, TX' }).click()
    await page.getByRole('menuitem', { name: 'Rename' }).click()
    const field = page.getByRole('textbox', { name: 'New hub name' })
    await expect(field).toBeFocused()
    await expectWithinWidth(page, field)
    expect((await field.boundingBox())!.width).toBeGreaterThanOrEqual(150)
    await field.fill('Dallas distribution center')
    await expect(field).toHaveValue('Dallas distribution center')
    await expectWithinWidth(page, page.getByRole('button', { name: 'Save' }))
    await page.getByRole('button', { name: 'Cancel' }).click()
    await expect(table.getByText('Dallas, TX', { exact: true })).toBeVisible()
    await expectNoSidewaysScroll(page)

    // Add hub: the location search (and the "Show archived" checkbox) are 16 px too.
    await page.getByRole('button', { name: 'Add hub' }).click()
    await expectFieldsAtLeast16px(page, ['Location search', 'checkbox'])
    await expectNoSidewaysScroll(page)
    await page.getByRole('button', { name: 'Close' }).click()

    // Archived hubs: Restore is reachable too.
    await page.getByRole('checkbox', { name: 'Show archived' }).check()
    await expectNoSidewaysScroll(page)

    await openDrawer(page)
    await nav(page).getByRole('button', { name: 'Alerts', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
    await expectNoSidewaysScroll(page)
  })

  test('J11d: push drawer, floating header, Hebrew question bubble', async ({ page }) => {
    await openAnalyst(page)
    // Floating header: no layout row; the title pill names the product and, later, the conversation.
    const menu = page.getByRole('button', { name: 'Open navigation' })
    await expect(menu).toBeVisible()
    await expect(
      page.getByText('AI Weather Risk Analyst', { exact: true }).filter({ visible: true }),
    ).toHaveCount(1) // the header pill (the closed drawer's copy is hidden)
    const main = page.getByRole('main')
    const top = (await main.boundingBox())!.y
    expect(top).toBeLessThanOrEqual(1) // the workspace starts at the top; the header floats over it

    const hebrew = 'אילו מרכזי הפצה נמצאים בסיכון הגבוה ביותר?'
    await ask(page, hebrew)
    const bubble = page.locator('section[data-turn]').last().getByText(hebrew, { exact: true })
    expect(await bubble.evaluate((e) => getComputedStyle(e).direction)).toBe('rtl')
    const b = (await bubble.boundingBox())!
    expect(390 - (b.x + b.width)).toBeLessThanOrEqual(24) // still on the right
    await expect(page.getByRole('textbox', { name: 'Question' })).toHaveAttribute('dir', 'auto')
    // The header pill now names the conversation.
    await expect(menu.locator('xpath=..')).toContainText(hebrew.slice(0, 20))
    // D74 U22: the pill is centred on the screen and never overlaps the menu button, even with a long title.
    const pill = page.getByTestId('title-pill')
    const checkPill = async () => {
      // Polled: after the drawer closes the header slides back with the workspace.
      await expect
        .poll(async () => {
          const box = (await pill.boundingBox())!
          return Math.abs(box.x + box.width / 2 - 195)
        })
        .toBeLessThanOrEqual(4)
      const p = (await pill.boundingBox())!
      const button = (await menu.boundingBox())!
      expect(p.x).toBeGreaterThanOrEqual(button.x + button.width + 4)
      expect(p.x + p.width).toBeLessThanOrEqual(390 - 12)
    }
    await checkPill()

    // Push drawer: the workspace slides right and stays partly visible; its edge closes the drawer.
    await expect(nav(page)).toHaveCount(0) // closed: hidden from assistive technology
    // Owner finding (iPhone): the menu button lagged behind the sliding workspace. It now lives inside the
    // workspace, so on every animation frame it keeps the same offset from the workspace's edge.
    const offsets = page.evaluate(
      () =>
        new Promise<number[]>((resolve) => {
          const ws = document.querySelector('[data-testid="workspace"]')!
          const btn = document.querySelector('[aria-label="Open navigation"]')!
          const seen: number[] = []
          const start = performance.now()
          const frame = () => {
            seen.push(btn.getBoundingClientRect().left - ws.getBoundingClientRect().left)
            if (performance.now() - start < 450) requestAnimationFrame(frame)
            else resolve(seen)
          }
          requestAnimationFrame(frame)
        }),
    )
    await menu.click()
    const seen = await offsets
    expect(Math.max(...seen) - Math.min(...seen)).toBeLessThanOrEqual(1)
    await expect(nav(page)).toBeVisible()
    await expect(nav(page).getByRole('heading', { name: 'Recents' })).toBeVisible()
    await expect(nav(page).getByRole('button', { name: 'New analysis' })).toBeVisible()
    await expect.poll(async () => (await main.boundingBox())!.x).toBeGreaterThan(200)
    expect((await main.boundingBox())!.x).toBeLessThan(390) // still partly visible
    await page
      .getByRole('button', { name: 'Close navigation' })
      .click({ position: { x: 20, y: 400 } })
    await expect(nav(page)).toHaveCount(0)
    await expect.poll(async () => (await main.boundingBox())!.x).toBe(0)
    await expect(menu).toBeFocused() // focus returns to the menu button

    // Last (it edits the text in place): a title far longer than the screen: the pill stops at its maximum width and the subtitle truncates.
    const subtitle = pill.locator('p').nth(1)
    await subtitle.evaluate((e) => (e.textContent = 'A very long conversation title '.repeat(4)))
    await checkPill()
    expect(await subtitle.evaluate((e) => e.scrollWidth > e.clientWidth)).toBe(true)
  })
})

for (const width of [768, 1440]) {
  test(`J11b: ${width} px: welcome names in full, Hubs table without sideways scroll`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 })
    await openAnalyst(page)
    await expectNoSidewaysScroll(page)
    for (const name of GOLDEN_ORDER) {
      await expectNotTruncated(page.getByText(name, { exact: true }))
    }
    await showView(page, 'Hubs')
    await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
    await expectNoSidewaysScroll(page)
    const panel = page.locator('div:has(> table)')
    const overflow = await panel.evaluate((e) => e.scrollWidth - e.clientWidth)
    expect(overflow, 'Hubs table fits its panel').toBeLessThanOrEqual(0)
    const table = page.getByRole('table')
    for (const name of GOLDEN_ORDER) {
      const row = table.getByRole('row').filter({ hasText: name })
      await expectNotTruncated(row.getByText(name, { exact: true }))
      await expectWithinWidth(page, row.getByRole('button', { name: `Actions for ${name}` }))
    }
  })
}

test('J11c: the open conversation is marked only on the Analyst view; New analysis focuses the question box', async ({
  page,
}) => {
  await openAnalyst(page)
  await ask(page, 'Compare Miami and Houston')
  const current = nav(page).locator('[aria-current="true"]')
  await expect(current).toHaveCount(1)
  await expect(current).toContainText('Compare Miami and Houston')

  await showView(page, 'Hubs')
  await expect(nav(page).getByRole('button', { name: 'Hubs', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(current).toHaveCount(0) // no conversation looks open while Hubs is shown
  await showView(page, 'Alerts')
  await expect(current).toHaveCount(0)
  await showView(page, 'Analyst')
  await expect(current).toHaveCount(1)

  // D74 U15: clickable things show the hand cursor; a disabled one shows "not allowed".
  const cursor = (l: Locator) => l.evaluate((e) => getComputedStyle(e).cursor)
  expect(await cursor(nav(page).getByRole('button', { name: 'New analysis' }))).toBe('pointer')
  expect(await cursor(page.getByRole('button', { name: 'Ask', exact: true }))).toBe('not-allowed')
  await nav(page).getByRole('button', { name: 'New analysis' }).click()
  await expect(page.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Question' })).toBeFocused()
})
