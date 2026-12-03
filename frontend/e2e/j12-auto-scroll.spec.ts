// J12 Auto-scroll (M12, D74): a submitted question is scrolled into view. When its answer arrives, the view
// follows only if the reader stayed at the end; a reader who scrolled up to read earlier answers is not
// moved, and a "New answer" pill jumps to the answer. Reduced motion is on, so scrolling is instant (the app
// uses smooth scrolling otherwise).
import { expect, test, type Page } from '@playwright/test'
import { ask, openAnalyst } from './support.ts'

test.use({ reducedMotion: 'reduce', viewport: { width: 1280, height: 720 } })

/** Hold the next answer until `release()` is called. */
async function holdNextAnswer(page: Page): Promise<() => void> {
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
  return release
}

async function submit(page: Page, question: string) {
  await page.getByRole('textbox', { name: 'Question' }).fill(question)
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
}

const scrollY = (page: Page) => page.evaluate(() => window.scrollY)

test('J12: follow the new question; do not yank a reader who scrolled up', async ({ page }) => {
  await openAnalyst(page)
  await ask(page, 'Which distribution hubs are most at risk?')
  await ask(page, 'Compare Miami and Houston')
  const pill = page.getByRole('button', { name: 'New answer' })
  const articles = page.locator('article')

  // 1. The reader scrolls up while the answer is pending: the answer does not move the page; the pill does.
  const release = await holdNextAnswer(page)
  const question = 'What percentage of days in Denver last year had snowfall?'
  await submit(page, question)
  const turn = page.locator('section[data-turn]').last()
  await expect(turn.getByText(question, { exact: true })).toBeInViewport()
  await expect(page.getByText(/Analyzing…/)).toBeInViewport()
  await page.evaluate(() => window.scrollTo(0, 0))
  await expect.poll(() => scrollY(page)).toBe(0)
  const answered = page.waitForResponse((r) => /\/messages$/.test(r.url()))
  release()
  await answered
  await expect(articles).toHaveCount(3)
  await expect(pill).toBeVisible()
  expect(await scrollY(page)).toBe(0) // not yanked to the new answer
  await expect(articles.nth(2)).not.toBeInViewport()
  await pill.click()
  await expect(turn.getByText(question, { exact: true })).toBeInViewport()
  await expect(articles.nth(2)).toBeInViewport()
  await expect(pill).toHaveCount(0)

  // 2. The reader stays at the end: the view follows the answer and no pill appears.
  const release2 = await holdNextAnswer(page)
  await submit(page, 'And 2024?')
  const turn2 = page.locator('section[data-turn]').last()
  await expect(turn2.getByText('And 2024?', { exact: true })).toBeInViewport()
  const answered2 = page.waitForResponse((r) => /\/messages$/.test(r.url()))
  release2()
  await answered2
  await expect(articles).toHaveCount(4)
  await expect(articles.nth(3)).toBeInViewport()
  await expect(turn2.getByText('And 2024?', { exact: true })).toBeInViewport()
  await expect(pill).toHaveCount(0)

  // 3. Scrolling back to the end dismisses a pending pill.
  const release3 = await holdNextAnswer(page)
  await submit(page, 'Show the last five years')
  await page.evaluate(() => window.scrollTo(0, 0))
  const answered3 = page.waitForResponse((r) => /\/messages$/.test(r.url()))
  release3()
  await answered3
  await expect(pill).toBeVisible()
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  await expect(pill).toHaveCount(0)

  // 4. D74 U23: the floating composer never covers the end of the conversation: at the end, the last
  //    answer's Copy button is the element under its own centre. Scrolled up, a round button returns there.
  const toEnd = page.getByRole('button', { name: 'Scroll to the end' })
  await expect(toEnd).toHaveCount(0)
  const copy = articles.last().getByRole('button', { name: 'Copy answer' })
  await expect(copy).toBeInViewport()
  const hit = await copy.evaluate((el) => {
    const r = el.getBoundingClientRect()
    return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2))
  })
  expect(hit, 'Copy answer is not covered by the composer').toBe(true)
  await page.evaluate(() => window.scrollTo(0, 0))
  await expect(toEnd).toBeVisible()
  await toEnd.click()
  await expect(copy).toBeInViewport()
  await expect(toEnd).toHaveCount(0)
})
