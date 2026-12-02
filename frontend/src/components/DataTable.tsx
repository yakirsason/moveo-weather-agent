import type { ResolvedTable } from '../api/client'
import { columnPeriod, labelsNeedPeriod, metricLabel } from '../display'
import { formatShare, HAZARD_LABELS } from '../format'
import { CellText } from './StatusBadge'

const TH = 'px-3 py-2 align-bottom font-medium first:pl-4 last:pr-4'
const TD = 'px-3 py-1.5 first:pl-4 last:pr-4'

/** Evidence table. Headers are quiet (metric name, then unit and period in muted text); numbers are
 * right-aligned tabular figures exactly as the shared formatter gives them. Hubs the engine excluded from
 * a ranking are listed as "Not ranked" rows at the bottom, with the reason, instead of disappearing. In a
 * time series the period sits in its own column, and a single period is stated once in the subtitle, so
 * value headers name the period only when columns differ in period (D35). */
export function DataTable({ component }: { component: ResolvedTable }) {
  const { rows, columns } = component
  const excluded = component.excluded ?? []
  const names = new Map(Object.entries(component.hub_names ?? {}))
  const showRank = rows.some((r) => r.rank != null) || excluded.length > 0
  const showHazard = rows.some((r) => r.hazard)
  const showPeriod = rows.some((r) => r.period_label)
  const showHub = !showHazard || new Set(rows.map((r) => r.hub_id)).size > 1
  const showDominant = rows.some((r) => r.dominant_hazard)
  const headerPeriod = labelsNeedPeriod(component)
  const leading = Number(showHub) + Number(showHazard) + Number(showPeriod)
  // In a grouped series the hub repeats on every row; repeats are muted so each hub reads as one block.
  const repeatsHub = (i: number) => showPeriod && i > 0 && rows[i - 1].hub_id === rows[i].hub_id

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-body">
        <thead className="border-b border-line text-left text-caption text-muted">
          <tr>
            {showRank && <th className={`${TH} w-14`}>Rank</th>}
            {showHub && <th className={TH}>Hub</th>}
            {showHazard && <th className={TH}>Hazard</th>}
            {showPeriod && <th className={TH}>Period</th>}
            {columns.map((c) => {
              const period = headerPeriod ? columnPeriod(c) : null
              return (
                <th key={c.key} className={`${TH} text-right`}>
                  <span className="text-ink-2">{metricLabel(c)}</span>
                  <span className="block font-normal">
                    {c.unit}
                    {period && ` · ${period}`}
                  </span>
                </th>
              )
            })}
            {showDominant && <th className={TH}>Main driver</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-line/70">
          {rows.map((row, i) => (
            <tr
              key={`${row.hub_id}-${row.hazard ?? ''}-${row.period_label ?? ''}-${i}`}
              className="hover:bg-subtle/60"
            >
              {showRank && (
                <td className={`${TD} tabular-nums text-muted`}>
                  {row.rank ?? '—'}
                  {(row.tied_with ?? []).length > 0 && (
                    <span
                      className="ml-1 text-caption"
                      title={`Tied with ${row.tied_with?.map((id) => names.get(id) ?? id).join(', ')}`}
                    >
                      (tie)
                    </span>
                  )}
                </td>
              )}
              {showHub && (
                <td className={`${TD} ${repeatsHub(i) ? 'text-muted' : 'text-ink'}`}>
                  {row.hub_name}
                </td>
              )}
              {showHazard && (
                <td className={`${TD} text-ink`}>{row.hazard ? HAZARD_LABELS[row.hazard] : '—'}</td>
              )}
              {showPeriod && (
                <td className={`${TD} tabular-nums text-ink-2`}>{row.period_label}</td>
              )}
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={`${TD} whitespace-nowrap text-right tabular-nums text-ink`}
                >
                  <CellText cell={row.cells[c.key]} spec={c} />
                </td>
              ))}
              {showDominant && (
                <td className={`${TD} text-ink-2`}>
                  {row.dominant_hazard ? (
                    <>
                      {HAZARD_LABELS[row.dominant_hazard]}
                      {row.dominant_share != null && (
                        <span className="ml-1 tabular-nums text-muted">
                          ({formatShare(row.dominant_share)})
                        </span>
                      )}
                    </>
                  ) : (
                    '—'
                  )}
                </td>
              )}
            </tr>
          ))}
          {excluded.map((e) => (
            <tr key={`excluded-${e.hub_id}`} className="bg-subtle/50 text-ink-2">
              {showRank && <td className={`${TD} text-muted`}>—</td>}
              {leading > 0 && (
                <td className={TD} colSpan={leading}>
                  {names.get(e.hub_id) ?? e.hub_id}
                </td>
              )}
              <td className={TD} colSpan={columns.length + Number(showDominant)}>
                {leading === 0 && <span className="mr-2">{names.get(e.hub_id) ?? e.hub_id}</span>}
                <span className="inline-block whitespace-nowrap rounded-chip px-1.5 py-px text-caption text-ink-2 ring-1 ring-inset ring-line-strong">
                  Not ranked
                </span>
                <span className="ml-2 text-meta text-muted">{e.reason}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
