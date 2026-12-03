// J7b Hub restore (M7b, D44): an archived seed hub is restored from the Hubs view's "Show archived" list.
// Inline confirmation -> the server re-validates the stored location (recorded FEMA record, ERA5
// availability) -> the hub is active again under the same id as a new revision, with a status line and the
// row highlighted. The hub is restored in afterAll as well, so the shared E2E database keeps its 8 active
// seed hubs whatever happens here.
import { expect, test } from '@playwright/test'
import { openAnalyst } from './support.ts'

const HUB_ID = 'minneapolis'
const HUB_NAME = 'Minneapolis, MN'

test.afterAll(async ({ request }) => {
  await request.post(`/api/hubs/${HUB_ID}/restore`) // no-op when it is already active
})

test('J7b: restore an archived hub from the Hubs view', async ({ page, request }) => {
  const archived = await request.delete(`/api/hubs/${HUB_ID}`)
  expect(archived.ok()).toBe(true)
  const before = (await archived.json()) as { revision: number; status: string }
  expect(before.status).toBe('archived')

  await openAnalyst(page)
  await page
    .getByRole('navigation', { name: 'Main' })
    .getByRole('button', { name: 'Hubs', exact: true })
    .click()
  await expect(page.getByRole('heading', { name: 'Distribution hubs' })).toBeVisible()
  const table = page.getByRole('table')
  await expect(table.getByText('Dallas, TX', { exact: true })).toBeVisible()
  await expect(table.getByText(HUB_NAME, { exact: true })).toHaveCount(0) // archived hubs are hidden

  await page.getByRole('checkbox', { name: 'Show archived' }).check()
  const row = table.getByRole('row').filter({ hasText: HUB_NAME })
  await expect(row).toContainText('Archived')
  // M12e (D77): row actions live in the "⋯" menu; an archived hub offers only Restore.
  await row.getByRole('button', { name: `Actions for ${HUB_NAME}` }).click()
  await expect(page.getByRole('menuitem')).toHaveText(['Restore'])
  await page.getByRole('menuitem', { name: 'Restore' }).click()

  // Inline confirmation (same pattern as Archive).
  await expect(page.getByText(/Its FEMA record and weather data are checked again/)).toBeVisible()
  const restored = page.waitForResponse(
    (r) => r.request().method() === 'POST' && r.url().endsWith(`/api/hubs/${HUB_ID}/restore`),
  )
  await page.getByRole('button', { name: `Restore ${HUB_NAME}` }).click()
  const response = await restored
  expect(response.status()).toBe(200)
  const hub = (await response.json()) as { hub_id: string; status: string; revision: number }
  expect(hub).toMatchObject({ hub_id: HUB_ID, status: 'active', revision: before.revision + 1 })

  await expect(
    page
      .getByRole('status')
      .filter({ hasText: `Restored ${HUB_NAME} as revision ${hub.revision}.` }),
  ).toBeVisible()
  await expect(row).not.toContainText('Archived')
  await expect(row).toHaveClass(/bg-accent-soft/) // the restored row is highlighted
  await row.getByRole('button', { name: `Actions for ${HUB_NAME}` }).click()
  await expect(page.getByRole('menuitem')).toHaveText(['Rename', 'Relocate', 'Archive'])
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
})
