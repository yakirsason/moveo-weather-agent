// Shared steps for the journeys. Selectors are user-visible roles and text; when the app shell changes
// (sidebar, design system), adapt them here rather than in every spec.
import { expect, type Locator, type Page } from '@playwright/test'
import type { RunView } from '../src/api/client.ts'

/** The 8 seed hubs in golden building-loss order (Phase 1 research, E07). */
export const GOLDEN_ORDER = [
  'Houston, TX',
  'Miami, FL',
  'St. Louis, MO',
  'Denver, CO',
  'Dallas, TX',
  'Chicago, IL',
  'Minneapolis, MN',
  'Detroit, MI',
]

/** A RunView as the API serialises it (list fields are always present). */
export type Run = RunView & { components: NonNullable<RunView['components']> }

export type Turn = {
  /** The RunView the backend returned for this question (the same data the UI renders). */
  run: Run
  /** The rendered answer of this turn. */
  answer: Locator
}

/** Open the analyst on a new conversation (welcome screen). */
export async function openAnalyst(page: Page): Promise<void> {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()
}

async function awaitAnswer(page: Page, send: () => Promise<void>): Promise<Turn> {
  const before = await page.locator('article').count()
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === 'POST' && /\/api\/conversations\/[^/]+\/messages$/.test(r.url()),
  )
  await send()
  const run = (await (await response).json()) as Run
  const answer = page.locator('article').nth(before)
  await expect(answer).toBeVisible()
  await expect(page.getByText(/Analyzing…/)).toHaveCount(0)
  return { run, answer }
}

/** Type a question in the composer and wait for its answer. */
export function ask(page: Page, question: string): Promise<Turn> {
  return awaitAnswer(page, async () => {
    await page.getByRole('textbox', { name: 'Question' }).fill(question)
    await page.getByRole('button', { name: 'Ask', exact: true }).click()
  })
}

/** Click a suggestion or starter button (an ordinary prompt, P2) and wait for its answer. */
export function clickPrompt(page: Page, scope: Locator | Page, text: string): Promise<Turn> {
  return awaitAnswer(page, () => scope.getByRole('button', { name: text, exact: true }).click())
}

export function toolCalls(run: RunView): string[] {
  return (run.trace?.events ?? []).filter((e) => e.kind === 'tool_call').map((e) => e.name ?? '')
}

/** A rendered component (figure) of the answer, by the kind of content it holds. */
export function tableFigure(answer: Locator): Locator {
  return answer.locator('figure').filter({ has: answer.page().getByRole('table') })
}

export function chart(answer: Locator, type: 'bar_chart' | 'line_chart'): Locator {
  return answer.getByRole('img', { name: new RegExp(`\\(${type}\\)$`) })
}

export type TableText = { headers: string[]; rows: string[][] }

/** Header and body cell texts of a rendered table. */
export async function readTable(table: Locator): Promise<TableText> {
  return table.evaluate((el) => {
    const text = (cell: Element) => (cell.textContent ?? '').replace(/\s+/g, ' ').trim()
    return {
      headers: [...el.querySelectorAll('thead th')].map(text),
      rows: [...el.querySelectorAll('tbody tr')].map((tr) =>
        [...tr.querySelectorAll('td')].map(text),
      ),
    }
  })
}

/** The texts of one column (the first header that contains `header`) keyed by the Hub column. */
export function columnByHub(table: TableText, header: string): Map<string, string> {
  const hub = table.headers.indexOf('Hub')
  const col = table.headers.findIndex((h) => h.includes(header))
  expect(hub, 'table has a Hub column').toBeGreaterThanOrEqual(0)
  expect(col, `table has a column containing ${header}`).toBeGreaterThanOrEqual(0)
  return new Map(table.rows.map((r) => [r[hub], r[col]]))
}

/** Open an expandable answer section (Sources, Limitations, Analysis trace) and return its content. */
export async function openSection(answer: Locator, title: RegExp): Promise<Locator> {
  const details = answer
    .locator('details')
    .filter({ has: answer.page().locator('summary', { hasText: title }) })
  await details.locator('summary').click()
  await expect(details).toHaveAttribute('open', '')
  return details
}
