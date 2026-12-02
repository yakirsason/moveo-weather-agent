// J5 Continuity: close the browser -> reopen -> resume the conversation from the sidebar -> "Compare that with
// Chicago" uses the earlier evidence; other conversations stay isolated.
//
// FIXME(M4b): the conversation sidebar and history replay land with M4b (`m4b-conversations-reuse`). The
// backend already serves the list and the detail (M4a: GET /api/conversations, GET /api/conversations/{id}),
// but the UI has no way to reopen a conversation yet. Enable this test after merging M4b and adapt the
// sidebar selectors to its markup (role/text selectors only).
import { expect, test } from '@playwright/test'
import { ask, openAnalyst } from './support.ts'

test.fixme('J5: resume a conversation after a reload and continue it with earlier evidence', async ({
  page,
}) => {
  await openAnalyst(page)
  const first = await ask(page, 'Compare Miami and Houston')
  expect(first.run.status).toBe('complete')
  const evidenceId = first.run.components[0].evidence_id

  await page.reload() // "close and reopen": nothing is kept in the page, only in the backend
  await page
    .getByRole('navigation', { name: /conversations/i })
    .getByRole('link', { name: /Miami/ })
    .click()
  await expect(page.getByText('Compare Miami and Houston')).toBeVisible() // history restored

  const follow = await ask(page, 'Compare that with Chicago')
  expect(follow.run.status).toBe('complete')
  expect(follow.run.components.length).toBeGreaterThan(0)
  await expect(follow.answer).toContainText('Chicago, IL')
  expect(JSON.stringify(follow.run)).toContain(evidenceId) // earlier evidence used or re-referenced
})
