// J6 Transparency and failure: injected model failures (the scripted model's `[scripted-partial]` and
// `[scripted-fail]` triggers) show partial and failed states, explain what is missing, show the failing
// event in the trace, and keep every earlier valid result on screen.
//
// The partial run comes first: after an identical ranking in the same conversation its rank_hubs call is
// `reused` (no new evidence), and the run is reported as failed rather than partial (see the M8b report).
import { expect, test } from '@playwright/test'
import {
  ask,
  chart,
  GOLDEN_ORDER,
  openAnalyst,
  openSection,
  readTable,
  toolCalls,
} from './support.ts'

test('J6: partial and failed runs are explained and earlier valid results stay', async ({
  page,
}) => {
  await openAnalyst(page)

  // Partial: the ranking succeeded, then the model failed. The retrieved data is kept without narrative.
  const partial = await ask(page, '[scripted-partial] Which hubs are most at risk?')
  expect(partial.run.status).toBe('partial')
  expect(toolCalls(partial.run)).toEqual(['rank_hubs'])
  const banner = partial.answer.getByRole('status').filter({ hasText: 'Partial result' })
  await expect(banner).toContainText('The analysis stopped early')
  await expect(banner).toContainText('What failed:')
  const kept = await readTable(partial.answer.getByRole('table'))
  expect(kept.rows.map((r) => r[kept.headers.indexOf('Hub')])).toEqual(GOLDEN_ORDER)
  const partialTrace = await openSection(partial.answer, /^Analysis trace/)
  await expect(partialTrace).toContainText('tool call rank_hubs · ok')
  await expect(partialTrace).toContainText(/· error/)

  const valid = await ask(page, 'Compare Miami and Houston')
  expect(valid.run.status).toBe('complete')
  await expect(chart(valid.answer, 'bar_chart')).toBeVisible()

  // Failed: nothing could be retrieved; the error is explained with a retry.
  const failed = await ask(page, '[scripted-fail] Which hubs are most at risk?')
  expect(failed.run.status).toBe('failed')
  expect(failed.run.components).toEqual([])
  const alert = failed.answer.getByRole('alert')
  await expect(alert).toContainText('The analysis could not be completed.')
  await expect(alert).toContainText('Scripted provider failure')
  await expect(alert.getByRole('button', { name: 'Retry' })).toBeVisible()
  const failedTrace = await openSection(failed.answer, /^Analysis trace/)
  await expect(failedTrace).toContainText(/· error/)

  // The earlier results are still on screen, unchanged.
  const still = await readTable(partial.answer.getByRole('table'))
  expect(still.rows.map((r) => r[still.headers.indexOf('Hub')])).toEqual(GOLDEN_ORDER)
  await expect(chart(valid.answer, 'bar_chart')).toBeVisible()
  await expect(valid.answer).toContainText('Comparison of Miami, FL and Houston, TX')
})
