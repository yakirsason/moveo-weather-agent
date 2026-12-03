// J14 Composer and chart tooltip (M12, D74; owner findings on a real iPhone). The composer is pinned to the
// bottom of the viewport in a fresh, a pending and a long conversation; the question box wraps and grows (up
// to its limit), moving the mic and send buttons below the text, and shrinks after sending; Enter sends and
// Shift+Enter adds a line on desktop. On a phone, a chart tooltip stays inside the chart and a tap outside
// dismisses it.
import { expect, test, type Page } from '@playwright/test'
import { ask, openAnalyst } from './support.ts'

const LONG =
  'Compare Miami and Houston in terms of hurricane, flood, tornado and hail exposure, and tell me which of the two needs more resilience investment over the next five years, considering both building loss and disruption'

const question = (page: Page) => page.getByRole('textbox', { name: 'Question' })
const send = (page: Page) => page.getByRole('button', { name: 'Ask', exact: true })

/** Gap (px) between the composer form's bottom edge and the bottom of the viewport. */
async function composerGap(page: Page): Promise<number> {
  return question(page).evaluate((el) => {
    const form = el.closest('form')!
    return window.innerHeight - form.getBoundingClientRect().bottom
  })
}

async function boxHeight(page: Page): Promise<number> {
  return (await question(page).boundingBox())!.height
}

test.describe('phone (390 px, touch)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('J14a: the composer stays at the bottom; the box wraps, grows and shrinks', async ({
    page,
  }) => {
    await openAnalyst(page)
    expect(Math.abs(await composerGap(page))).toBeLessThanOrEqual(1) // fresh conversation

    const oneLine = await boxHeight(page)
    await question(page).fill(LONG)
    const grown = await boxHeight(page)
    expect(grown).toBeGreaterThan(oneLine * 2) // wraps onto several lines instead of scrolling sideways
    expect(grown).toBeLessThanOrEqual(0.4 * 844 + 1) // capped, then scrolls inside
    // Expanded layout: the text spans the width, the buttons sit on a row below it.
    const box = (await question(page).boundingBox())!
    const button = (await send(page).boundingBox())!
    expect(button.y).toBeGreaterThanOrEqual(box.y + box.height - 1)
    expect(box.width).toBeGreaterThan(300)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

    // Shortened to one line again: back to the collapsed layout, buttons beside the text.
    await question(page).fill('Short question')
    expect(await boxHeight(page)).toBeLessThanOrEqual(oneLine + 1)
    const short = (await question(page).boundingBox())!
    expect((await send(page).boundingBox())!.y).toBeLessThan(short.y + short.height)
    await question(page).fill(LONG)
    expect(await boxHeight(page)).toBeGreaterThan(oneLine * 2)

    // Pending: still at the bottom, the send button is disabled.
    let release!: () => void
    const gate = new Promise<void>((resolve) => (release = resolve))
    await page.route(
      '**/api/conversations/*/messages',
      async (route) => {
        await gate
        await route.continue()
      },
      { times: 1 },
    )
    await send(page).click()
    await expect(page.getByText(/Analyzing…/)).toBeVisible()
    await expect(send(page)).toBeDisabled()
    expect(Math.abs(await composerGap(page))).toBeLessThanOrEqual(1)
    expect(await boxHeight(page)).toBeLessThanOrEqual(oneLine + 1) // shrank after sending
    release()
    await expect(page.getByText(/Analyzing…/)).toHaveCount(0)
    expect(await boxHeight(page)).toBeLessThanOrEqual(oneLine + 1) // still one empty line after the answer

    // Long conversation: pinned while scrolled anywhere.
    await ask(page, 'Which distribution hubs are most at risk?')
    await page.evaluate(() => window.scrollTo(0, 0))
    expect(Math.abs(await composerGap(page))).toBeLessThanOrEqual(1)
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
    expect(Math.abs(await composerGap(page))).toBeLessThanOrEqual(1)
  })

  test('J14b: a chart tooltip stays inside the chart; a tap outside dismisses it', async ({
    page,
  }) => {
    await openAnalyst(page)
    const turn = await ask(
      page,
      'Compare Miami and Houston in terms of hurricane, flood, tornado and hail exposure',
    )
    // A wide multi-series tooltip (5 series before D73; D73 P1 keeps one measure per axis, so 4 now).
    expect(turn.run.components[0].series?.length).toBeGreaterThanOrEqual(4)
    const chart = turn.answer.getByRole('img', { name: /\(bar chart\)$/ })
    await chart.evaluate((el) => el.scrollIntoView({ block: 'center' }))
    const area = (await chart.boundingBox())!
    // The Houston bars, towards the right edge, where a tooltip would overflow the screen.
    await page.touchscreen.tap(area.x + area.width * 0.85, area.y + area.height * 0.7)
    const tip = turn.answer.locator('.recharts-tooltip-wrapper')
    await expect(tip).toContainText('Houston, TX')
    await expect(tip).toContainText('$ per $1M/yr') // D79
    const t = (await tip.boundingBox())!
    expect(t.x).toBeGreaterThanOrEqual(area.x - 1)
    expect(t.x + t.width).toBeLessThanOrEqual(area.x + area.width + 1)
    expect(t.x + t.width).toBeLessThanOrEqual(390)

    await page.touchscreen.tap(195, 120) // outside the chart
    await expect(tip).toBeHidden()
  })
})

test('J14c: desktop: Enter sends, Shift+Enter adds a line', async ({ page }) => {
  await openAnalyst(page)
  await question(page).click()
  await page.keyboard.type('Which distribution hubs')
  await page.keyboard.press('Shift+Enter')
  await page.keyboard.type('are most at risk?')
  await expect(question(page)).toHaveValue('Which distribution hubs\nare most at risk?')
  expect(Math.abs(await composerGap(page))).toBeLessThanOrEqual(1)
  const response = page.waitForResponse((r) => /\/messages$/.test(r.url()))
  await page.keyboard.press('Enter')
  const run = (await (await response).json()) as { user_text: string; status: string }
  expect(run.user_text).toBe('Which distribution hubs\nare most at risk?')
  await expect(question(page)).toHaveValue('')
  await expect(page.locator('article')).toHaveCount(1)
})
