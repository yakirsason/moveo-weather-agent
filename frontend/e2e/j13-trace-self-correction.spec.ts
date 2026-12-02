// J13 Analysis trace wording (M12, D74): a rejected step that the run fixed reads as a "self-correction" in a
// neutral tone (its reason stays visible); a rejection nothing fixed, and any rejection in a partial run, stay
// issues. The scripted model never produces a rejected answer check, so that case injects one event into a
// real RunView (the trace is otherwise the backend's). The unfixed tool rejection is a real scripted run.
import { expect, test, type Page } from '@playwright/test'
import type { TraceEvent } from '../src/api/client.ts'
import { ask, openAnalyst, openSection, type Run } from './support.ts'

const REPAIR_DETAIL = 'Evidence E9 is not in this run. Cite only evidence returned by a tool.'

/** Insert a rejected answer check before the run's last model request (a repaired final answer). */
async function injectRejectedAnswer(page: Page) {
  await page.route(
    '**/api/conversations/*/messages',
    async (route) => {
      // Replay without the browser's Origin / Sec-Fetch headers (the backend refuses cross-site writes).
      const headers = { ...route.request().headers() }
      for (const key of Object.keys(headers)) {
        if (key === 'origin' || key.startsWith('sec-fetch')) delete headers[key]
      }
      const response = await route.fetch({ headers })
      const run = (await response.json()) as Run
      const events = run.trace!.events!
      const repair: TraceEvent = {
        seq: 0,
        kind: 'output_repair',
        status: 'rejected',
        detail: REPAIR_DETAIL,
      }
      events.splice(events.length - 1, 0, repair)
      events.forEach((e, i) => (e.seq = i + 1))
      await route.fulfill({ response, json: run })
    },
    { times: 1 },
  )
}

test('J13: fixed rejections read as self-corrections; unfixed ones stay issues', async ({
  page,
}) => {
  await openAnalyst(page)

  // A complete run whose answer was rejected once and then accepted.
  await injectRejectedAnswer(page)
  const fixed = await ask(page, 'Compare Miami and Houston')
  expect(fixed.run.status).toBe('complete')
  const summary = fixed.answer.locator('summary', { hasText: /^Analysis trace/ })
  await expect(summary).toContainText('1 self-correction')
  await expect(summary).not.toContainText('issue')
  const trace = await openSection(fixed.answer, /^Analysis trace/)
  const step = trace.getByRole('listitem').filter({ hasText: 'Answer check' })
  await expect(step).toContainText('Answer check self-correction')
  await expect(step).toContainText(`Rejected, then corrected within the run: ${REPAIR_DETAIL}`)
  await expect(step).not.toContainText('rejected ') // no warning word

  // A real rejected tool call (a future period) that the model explained instead of retrying: an issue.
  const unfixed = await ask(page, 'Which hubs had more than 30 freezing days in 2030?')
  expect(unfixed.run.status).toBe('complete')
  const rejected = (unfixed.run.trace?.events ?? []).filter((e) => e.status === 'rejected')
  expect(rejected.map((e) => e.kind)).toEqual(['tool_call'])
  const summary2 = unfixed.answer.locator('summary', { hasText: /^Analysis trace/ })
  await expect(summary2).toContainText('1 issue')
  await expect(summary2).not.toContainText('self-correction')
  const trace2 = await openSection(unfixed.answer, /^Analysis trace/)
  await expect(trace2.getByRole('listitem').filter({ hasText: 'Tool rank_hubs' })).toContainText(
    'Tool rank_hubs rejected',
  )
  await expect(trace2).toContainText('after the latest available day')

  // A partial run keeps a rejected answer check as an issue, next to its model error.
  await injectRejectedAnswer(page)
  const partial = await ask(page, '[scripted-partial] Which hubs are most at risk?')
  expect(partial.run.status).toBe('partial')
  const problems = (partial.run.trace?.events ?? []).filter(
    (e) => e.status !== 'ok' && e.status !== 'reused',
  )
  expect(problems.map((e) => e.kind)).toContain('output_repair')
  expect(problems.length).toBeGreaterThanOrEqual(2) // the rejected answer check and the model error
  const summary3 = partial.answer.locator('summary', { hasText: /^Analysis trace/ })
  await expect(summary3).toContainText(`${problems.length} issues`)
  await expect(summary3).not.toContainText('self-correction')
  const trace3 = await openSection(partial.answer, /^Analysis trace/)
  await expect(trace3).toContainText('Answer check rejected')
  await expect(trace3).toContainText(REPAIR_DETAIL)
  await expect(trace3).toContainText('Model request error')
})
