import type { ResolvedTable } from '../api/client'
import { columnText } from '../display'
import { plotValue } from '../format'
import { CellText } from './StatusBadge'

/** Hazard breakdown of one hub as a ranked list with horizontal bars in the accent. Bar length is only a
 * visual scale relative to the largest value shown; every printed number is an evidence cell through the
 * shared formatter. Missing values get no bar and show their status chip instead of a 0. */
export function Breakdown({ component }: { component: ResolvedTable }) {
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const series = component.series ?? []
  if (series.length === 0) {
    return <p className="px-4 py-6 text-body text-muted">No numeric values to show.</p>
  }
  return (
    <div className="space-y-5 px-4 pt-1 pb-3">
      {series.map((s) => {
        const col = columns.get(s.column_key)
        if (!col) return null
        const max = Math.max(0, ...s.points.map((p) => plotValue(p.cell) ?? 0))
        return (
          <div key={s.key}>
            <div className="mb-1.5 flex items-baseline justify-between gap-4 text-caption text-muted">
              <span>{series.length > 1 ? columnText(col) : 'Hazard'}</span>
              <span>{col.unit}</span>
            </div>
            <ul className="divide-y divide-line/70">
              {s.points.map((p) => {
                const v = plotValue(p.cell)
                const width = v != null && max > 0 ? `${(v / max) * 100}%` : '0%'
                return (
                  <li
                    key={p.label}
                    className="grid grid-cols-[minmax(7rem,10rem)_1fr_minmax(6rem,auto)] items-center gap-4 py-1.5 text-body"
                  >
                    <span className="truncate text-ink" title={p.label}>
                      {p.label}
                    </span>
                    <span className="h-2 rounded-full bg-subtle" aria-hidden="true">
                      {v != null && v > 0 && (
                        <span
                          className="block h-2 min-w-0.5 rounded-full bg-accent"
                          style={{ width }}
                        />
                      )}
                    </span>
                    <span className="text-right whitespace-nowrap tabular-nums text-ink">
                      <CellText cell={p.cell} spec={col} />
                    </span>
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}
    </div>
  )
}
