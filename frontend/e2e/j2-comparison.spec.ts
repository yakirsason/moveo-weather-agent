// J2 Comparative investigation: Miami vs Houston on hurricane and flooding -> "Show this as a table instead",
// which re-presents the same evidence without a tool call or source request.
import { expect, test } from '@playwright/test'
import {
  ask,
  chart,
  columnByHub,
  openAnalyst,
  openSection,
  readTable,
  toolCalls,
} from './support.ts'

test('J2: hurricane and flood comparison, then the same evidence as a table without a tool call', async ({
  page,
}) => {
  await openAnalyst(page)
  const compare = await ask(
    page,
    'Compare Miami and Houston in terms of hurricane and flood exposure.',
  )
  expect(compare.run.status).toBe('complete')
  expect(toolCalls(compare.run)).toEqual(['compare_hubs'])
  await expect(chart(compare.answer, 'bar_chart')).toBeVisible()
  const evidenceId = compare.run.components[0].evidence_id

  const asTable = await ask(page, 'Show this as a table instead')
  expect(asTable.run.status).toBe('complete')
  expect(toolCalls(asTable.run)).toEqual([]) // presentation change: no tool call, so no source request
  expect(asTable.run.components.map((c) => [c.type, c.evidence_id])).toEqual([
    ['table', evidenceId],
  ])
  await expect(asTable.answer).toContainText('no new data was retrieved')
  const trace = await openSection(asTable.answer, /^Analysis trace/)
  await expect(trace).not.toContainText(/Tool [a-z_]+/) // no tool step in the Analysis trace
  await expect(trace).toContainText('Model request')

  // Golden values (E02) in $ per $1M of building value (D79): 3 significant digits, whole dollars from $100.
  const table = await readTable(asTable.answer.getByRole('table'))
  const hurricane = columnByHub(table, 'Hurricane')
  const inland = columnByHub(table, 'Inland Flooding')
  const coastal = columnByHub(table, 'Coastal Flooding')
  expect([hurricane.get('Miami, FL'), hurricane.get('Houston, TX')]).toEqual(['807', '510'])
  expect([inland.get('Houston, TX'), inland.get('Miami, FL')]).toEqual(['1,296', '749'])
  expect([coastal.get('Miami, FL'), coastal.get('Houston, TX')]).toEqual(['50.8', '2.57'])
})
