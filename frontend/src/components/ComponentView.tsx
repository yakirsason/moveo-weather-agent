import { lazy, Suspense, type ReactNode } from 'react'
import type { ResolvedTable } from '../api/client'
import { Breakdown } from './Breakdown'
import { DataTable } from './DataTable'
import { MetricCards } from './MetricCards'

// Recharts is loaded only when a chart is shown (keeps the welcome screen bundle small).
const MatrixChart = lazy(() => import('./MatrixChart').then((m) => ({ default: m.MatrixChart })))

/** One resolved component (chosen by the agent, resolved from evidence by the backend). */
export function ComponentView({ component }: { component: ResolvedTable }) {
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
  const excluded = component.excluded ?? []
  const names = new Map(Object.entries(component.hub_names ?? {}))

  return (
    <figure className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <figcaption className="flex items-start justify-between gap-4 border-b border-slate-200 px-4 py-2">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-800">{component.title}</p>
          {component.subtitle && <p className="text-xs text-slate-500">{component.subtitle}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-3 text-xs">
          {component.csv_url && (
            <a
              href={component.csv_url}
              download={`${component.evidence_id}.csv`}
              className="text-sky-700 hover:underline"
              title="Download the values shown here as CSV (full precision)"
            >
              CSV
            </a>
          )}
          <span className="font-mono text-slate-400" title="Evidence id">
            {component.evidence_id}
          </span>
        </div>
      </figcaption>
      {body}
      {(notes.length > 0 || excluded.length > 0) && (
        <div className="space-y-1 border-t border-slate-200 px-4 py-2 text-xs text-amber-800">
          {excluded.length > 0 && (
            <div>
              <p className="font-medium">Not ranked ({excluded.length})</p>
              <ul className="list-disc pl-5">
                {excluded.map((e) => (
                  <li key={e.hub_id}>
                    {names.get(e.hub_id) ?? e.hub_id}: {e.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {notes.map((n, i) => (
            <p key={i}>{n}</p>
          ))}
        </div>
      )}
    </figure>
  )
}
