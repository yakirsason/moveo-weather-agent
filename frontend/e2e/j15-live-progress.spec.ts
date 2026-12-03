// J15 Live progress and reveal (M12, D74 U21). While the question runs, the page polls the run's recorded
// steps and lists them ("Reading the question", "Ranking hubs" with what was asked, ...); the answer itself
// arrives only as the validated RunView and then reveals in sequence. The E2E server holds every model
// response of a "[slow]" question for 1.5 s, so the steps can be watched; the spec waits on the steps, never
// on timings. A conversation loaded from history renders at once (no reveal).
import { expect, test } from '@playwright/test'
import { openAnalyst } from './support.ts'

test('J15: live steps while the question runs, then the answer reveals; history renders at once', async ({
  page,
}) => {
  await openAnalyst(page)
  const polls: string[] = []
  page.on('request', (r) => {
    if (/\/progress$/.test(r.url())) polls.push(r.url())
  })
  await page
    .getByRole('textbox', { name: 'Question' })
    .fill('Which distribution hubs are most at risk? [slow]')
  const answered = page.waitForResponse((r) => /\/messages$/.test(r.url()))
  await page.getByRole('button', { name: 'Ask', exact: true }).click()

  const steps = page.getByRole('list', { name: 'Analysis steps' })
  const article = page.locator('article')
  // First the question is read; once the model asked for the ranking and it ran, the step names it.
  await expect(steps.getByText('Reading the question')).toBeVisible()
  await expect(steps.getByText('Ranking hubs')).toBeVisible()
  await expect(steps.getByText('FEMA NRI · all hubs · Building-loss index')).toBeVisible()
  await expect(steps.getByText('Reading the results')).toBeVisible()
  expect(await steps.getByRole('listitem').count()).toBeGreaterThanOrEqual(2)
  await expect(article).toHaveCount(0) // no answer content while running
  // The current step is announced (a polite status holding only the step, not the seconds).
  await expect(page.getByRole('status').filter({ hasText: 'Reading the results' })).toHaveCount(1)

  await answered
  await expect(steps).toHaveCount(0) // polling stopped with the answer
  // The reveal: parts rise in at paragraph level; within ~1.2 s all of it is shown and the classes go.
  const answer = article.first()
  await expect(answer.locator('.animate-rise').first()).toBeAttached()
  await expect(answer.locator('figure').first()).toBeVisible()
  await expect(answer.locator('.animate-rise')).toHaveCount(0, { timeout: 3000 })
  await expect(answer.getByRole('button', { name: 'Copy answer' })).toBeVisible()
  expect(polls.length).toBeGreaterThanOrEqual(2)
  const settled = polls.length
  await page.waitForTimeout(1000) // the one wait on time: nothing polls after the answer arrived
  expect(polls.length).toBe(settled)

  // Reload: the conversation comes from history and renders at once.
  await page.reload()
  await expect(page.locator('article')).toHaveCount(1)
  await expect(page.locator('article .animate-rise')).toHaveCount(0)
})
