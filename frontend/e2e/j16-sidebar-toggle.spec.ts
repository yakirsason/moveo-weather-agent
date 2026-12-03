// J16 Desktop sidebar toggle (M12, owner request): the navigation column closes from a button at its top; a
// floating "Open sidebar" / "New analysis" pair then stays top left; the choice survives a reload; opening it
// again restores the column. Focus moves to the control that undoes the toggle.
import { expect, test } from '@playwright/test'
import { nav, openAnalyst } from './support.ts'

test('J16: desktop: close and reopen the sidebar; the choice survives a reload', async ({
  page,
}) => {
  await openAnalyst(page)
  await expect(nav(page)).toBeVisible()

  await nav(page).getByRole('button', { name: 'Close sidebar' }).click()
  const reopen = page.getByRole('button', { name: 'Open sidebar' })
  await expect(nav(page)).toBeHidden()
  await expect(reopen).toBeFocused()
  await expect(page.getByRole('button', { name: 'New analysis' })).toBeVisible()
  // The workspace takes the freed width.
  const workspace = page.getByTestId('workspace')
  await expect.poll(async () => (await workspace.boundingBox())!.x).toBeLessThan(5)

  await page.reload()
  await expect(page.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
  await expect(nav(page)).toBeHidden()

  await reopen.click()
  await expect(nav(page)).toBeVisible()
  await expect(nav(page).getByRole('button', { name: 'Close sidebar' })).toBeFocused()
  await expect(reopen).toHaveCount(0)

  // Hosted QA: the open column stays pinned while a long page scrolls (overflow must not make the column a
  // scroll container, or its sticky content scrolls away with the page).
  await page.setViewportSize({ width: 1280, height: 500 })
  await page.evaluate(() => {
    document
      .querySelector('main')!
      .append(Object.assign(document.createElement('div'), { style: 'height:3000px' }))
    window.scrollTo(0, 1500)
  })
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(1000)
  const top = await nav(page).evaluate((el) => el.getBoundingClientRect().top)
  expect(Math.abs(top)).toBeLessThanOrEqual(1)
})
