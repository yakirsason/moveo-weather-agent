import { lazy, Suspense, type ReactNode } from 'react'
import { Download } from 'lucide-react'
import type { Cell, ResolvedTable } from '../api/client'
import { componentTitle, rankText, subtitleParts } from '../display'
import { isIncompleteCoverage } from '../format'
import { Breakdown } from './Breakdown'
import { DataTable } from './DataTable'
import { Icon } from './Icon'
import { MetricCards } from './MetricCards'

// Recharts is loaded only when a chart is shown (keeps the welcome screen bundle small).
const MatrixChart = lazy(() => import('./MatrixChart').then((m) => ({ default: m.MatrixChart })))

/** Coverage of the component's weather values, said once per figure (FEMA values carry no coverage).
 * Partial coverage is a warning with a glyph; full coverage is a quiet, discoverable note. Metric cards
 * state coverage on each card instead. */
function coverageNote(component: ResolvedTable): ReactNode {
  if (component.type === 'metric_cards') return null
  const cells: Cell[] = []
  for (const row of component.rows) {
    for (const column of component.columns) {
      const cell = row.cells[column.key]
      if (cell?.coverage) cells.push(cell)
    }
  }
  if (cells.length === 0) return null
  const chart = component.type === 'bar_chart' || component.type === 'line_chart'
  if (cells.some(isIncompleteCoverage)) {
    return (
      <p className="text-warn">
        <span aria-hidden="true">◐ </span>
        Partial coverage: some values have data for only part of their period (days with data are
        shown {chart ? 'in the tooltip' : 'with each value'}).
      </p>
    )
  }
  const expected = new Set(cells.map((c) => c.coverage!.expected_days))
  const days = expected.size === 1 ? `all ${[...expected][0]} days` : 'every day'
  return <p className="text-muted">Full coverage: {days} of each period.</p>
}

/** One resolved component (chosen by the agent, resolved from evidence by the backend). `showExcluded`
 * false drops the compact "Not ranked" line of a chart or cards when the answer's table of the same evidence
 * already lists those hubs with their reasons (QA-05). A table always lists its exclusions. */
export function ComponentView({
  component,
  showExcluded = true,
}: {
  component: ResolvedTable
  showExcluded?: boolean
}) {
  let body: ReactNode
  switch (component.type) {
    case 'bar_chart':
    case 'line_chart':
      body = (
        <Suspense fallback={<div className="h-72" aria-busy="true" />}>
          <MatrixChart component={component} />
        </Suspense>
      )
      break
    case 'metric_cards':
      body = <MetricCards component={component} />
      break
    case 'breakdown':
      body = <Breakdown component={component} />
      break
    default:
      body = <DataTable component={component} />
  }
  const notes = component.notes ?? []
  // A table lists excluded hubs as "Not ranked" rows with their reasons; other components name them once
  // in one compact line, with the reason on hover, so a chart beside its table does not repeat the list.
  const excluded = component.type === 'table' || !showExcluded ? [] : (component.excluded ?? [])
  const names = new Map(Object.entries(component.hub_names ?? {}))
  // The unit is said where the values are (axis caption, column header, card), not again in the subtitle.
  const units = [...new Set(component.columns.map((c) => c.unit))].join(', ')
  const meta = subtitleParts(component.subtitle).filter((part) => part !== units)
  const indexRank = rankText(component.breakdown?.index_rank) // D50: the hub's index rank, from evidence
  if (indexRank) meta.unshift(`Ranks ${indexRank} overall`) // D74 U25: "Ranks 6th of 9 hubs overall"
  const coverage = coverageNote(component)
  const hasFooter = excluded.length > 0 || notes.length > 0 || coverage != null

  return (
    <figure className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
      <figcaption className="flex items-start justify-between gap-4 px-4 pt-3 pb-2">
        <div className="min-w-0">
          <p className="text-body font-medium text-ink">{componentTitle(component)}</p>
          {meta.length > 0 && (
            <p className="mt-0.5 flex flex-wrap gap-x-2 text-caption text-muted">
              {meta.map((part, i) => (
                <span key={i} className="flex items-center gap-2">
                  {i > 0 && <span aria-hidden="true" className="h-3 w-px bg-line-strong" />}
                  {part}
                </span>
              ))}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-3 text-caption">
          <span
            className="text-muted"
            title="Evidence reference: the stored result these values come from, as cited in the answer"
          >
            Evidence {component.evidence_id}
          </span>
          {component.csv_url && (
            <a
              href={component.csv_url}
              download={`${component.evidence_id}.csv`}
              className="flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-ink-2 hover:border-line-strong hover:bg-subtle"
              title="Download the values shown here as CSV (full precision)"
            >
              <Icon icon={Download} size={14} />
              CSV
            </a>
          )}
        </div>
      </figcaption>
      {body}
      {hasFooter && (
        <div className="space-y-1 border-t border-line px-4 py-2 text-caption">
          {excluded.length > 0 && (
            <p className="text-ink-2">
              <span className="mr-1.5 inline-block rounded-chip px-1.5 ring-1 ring-inset ring-line-strong">
                Not ranked
              </span>
              {excluded.map((e, i) => (
                <span key={e.hub_id} title={e.reason}>
                  {i > 0 && ', '}
                  <span className="underline decoration-line-strong decoration-dotted underline-offset-2">
                    {names.get(e.hub_id) ?? e.hub_id}
                  </span>
                </span>
              ))}
            </p>
          )}
          {notes.map((n, i) => (
            <p key={i} className="text-muted">
              {n}
            </p>
          ))}
          {coverage}
        </div>
      )}
    </figure>
  )
}
