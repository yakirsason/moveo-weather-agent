import type { ResolvedTable } from '../api/client'
import { plotValue, SERIES_COLORS } from '../format'
import { CellText } from './StatusBadge'

/** Hazard breakdown of one hub as horizontal bars. Bar length is only a visual scale relative to the
 * largest value shown; every printed number is an evidence cell through the shared formatter. */
export function Breakdown({ component }: { component: ResolvedTable }) {
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const series = component.series ?? []
  if (series.length === 0) {
    return <p className="px-4 py-6 text-sm text-slate-500">No numeric values to show.</p>
  }
  return (
    <div className="space-y-4 px-4 py-3">
      {series.map((s, si) => {
        const col = columns.get(s.column_key)
        if (!col) return null
        const max = Math.max(0, ...s.points.map((p) => plotValue(p.cell) ?? 0))
        return (
          <div key={s.key}>
            {series.length > 1 && <p className="mb-1 text-xs text-slate-500">{s.label}</p>}
            <ul className="space-y-1.5">
              {s.points.map((p) => {
                const v = plotValue(p.cell)
                const width = v != null && max > 0 ? `${(v / max) * 100}%` : '0%'
                return (
                  <li
                    key={p.label}
                    className="grid grid-cols-[9rem_1fr_7rem] items-center gap-3 text-sm"
                  >
                    <span className="truncate text-slate-700">{p.label}</span>
                    <span className="h-3 rounded bg-slate-100">
                      <span
                        className="block h-3 rounded"
                        style={{ width, background: SERIES_COLORS[si % SERIES_COLORS.length] }}
                      />
                    </span>
                    <span className="text-right tabular-nums text-slate-800">
                      <CellText cell={p.cell} spec={col} />
                      {p.cell.value != null && (
                        <span className="ml-1 text-xs text-slate-400">{col.unit}</span>
                      )}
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
