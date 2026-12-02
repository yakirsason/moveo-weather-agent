// J5 Continuity: ask -> close the tab and open the app again (the last conversation reopens) -> a follow-up
// re-uses the earlier evidence on the server (no tool call) -> rename -> a new analysis is isolated from it ->
// resume it from the navigation column -> delete it.
//
// The follow-up is a presentation change ("Show this as a table instead"): with the scripted model it is the
// deterministic way to make a turn depend on the restored history, because its components can only reference
// evidence of earlier turns. Resolving "Compare that with Chicago" needs a real model; that wording is
// covered by the live evaluation.
import { expect, test } from '@playwright/test'
import { ask, chart, conversationItem, nav, openAnalyst, toolCalls } from './support.ts'

const QUESTION = 'Compare Miami and Houston'
const RENAMED = 'Miami vs Houston (J5 continuity)'

/** A conversation item's accessible name starts with its title (the last-activity time follows). */
function titled(title: string): RegExp {
  return new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`)
}

test('J5: reopen a conversation, continue it with earlier evidence, rename, resume and delete', async ({
  context,
  page,
  request,
}) => {
  await openAnalyst(page)
  const first = await ask(page, QUESTION)
  expect(first.run.status).toBe('complete')
  expect(toolCalls(first.run)).toEqual(['compare_hubs'])
  const conversationId = first.run.conversation_id
  const evidenceId = first.run.components[0].evidence_id

  // "Close the browser and reopen": a fresh tab of the same browser profile; nothing is kept in the page.
  const reopened = await context.newPage()
  await page.close()
  await reopened.goto('/')
  const main = reopened.getByRole('main')
  await expect(main.getByText(QUESTION, { exact: true })).toBeVisible() // history restored
  await expect(chart(reopened.locator('article').first(), 'bar_chart')).toBeVisible()
  await expect(reopened.getByRole('heading', { name: 'Your distribution network' })).toHaveCount(0)
  const active = nav(reopened).locator('[aria-current="true"]')
  await expect(active).toHaveCount(1)
  await expect(active).toContainText(QUESTION)

  // The follow-up continues the same conversation and re-presents its earlier evidence without a tool call.
  const follow = await ask(reopened, 'Show this as a table instead')
  expect(follow.run.status).toBe('complete')
  expect(follow.run.conversation_id).toBe(conversationId)
  expect(toolCalls(follow.run)).toEqual([])
  expect(follow.run.components.map((c) => [c.type, c.evidence_id])).toEqual([['table', evidenceId]])
  await expect(follow.answer.getByRole('table')).toBeVisible()

  // Rename inline (Enter saves).
  // The open conversation is the active item (other journeys' conversations may share its first words).
  const item = nav(reopened)
    .getByRole('listitem')
    .filter({ has: reopened.locator('[aria-current="true"]') })
  await item.hover()
  await item.getByRole('button', { name: `Rename “${QUESTION}”` }).click()
  const name = nav(reopened).getByRole('textbox', { name: 'Conversation name' })
  await name.fill(RENAMED)
  await name.press('Enter')
  const renamed = conversationItem(reopened, titled(RENAMED))
  await expect(renamed).toBeVisible()
  await expect(item).toContainText(RENAMED) // the same (still open) conversation, now renamed
  await expect(item).not.toContainText(QUESTION)

  // A new analysis is isolated: the same presentation request finds no evidence to re-present.
  await nav(reopened).getByRole('button', { name: 'New analysis' }).click()
  await expect(reopened.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
  const other = await ask(reopened, 'Show this as a table instead')
  expect(other.run.conversation_id).not.toBe(conversationId)
  expect(toolCalls(other.run)).toEqual([])
  expect(other.run.components).toEqual([])

  // Resume the renamed conversation from the navigation column: both turns are back.
  await renamed.getByRole('button', { name: titled(RENAMED) }).click()
  await expect(reopened.locator('article')).toHaveCount(2)
  await expect(main.getByText(QUESTION, { exact: true })).toBeVisible()
  await expect(reopened.locator('article').nth(1).getByRole('table')).toBeVisible()
  await expect(renamed.locator('[aria-current="true"]')).toHaveCount(1)

  // Delete it (inline confirmation). Deleting the open conversation starts a new analysis.
  await renamed.hover()
  await renamed.getByRole('button', { name: `Delete “${RENAMED}”` }).click()
  await nav(reopened).getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(conversationItem(reopened, titled(RENAMED))).toHaveCount(0)
  await expect(reopened.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
  expect((await request.get(`/api/conversations/${conversationId}`)).status()).toBe(404)

  // A reload no longer reopens the deleted conversation.
  await reopened.reload()
  await expect(reopened.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
  await expect(reopened.locator('article')).toHaveCount(0) // no restored answers (the starter chips remain)
})
