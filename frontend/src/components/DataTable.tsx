import type { ReactNode } from 'react'
import type { ResolvedTable } from '../api/client'
import {
  barWidths,
  columnPeriod,
  labelsNeedPeriod,
  metricLabel,
  periodPivot,
  type PeriodPivot,
} from '../display'
import { formatShare, HAZARD_LABELS } from '../format'
import { CellText } from './StatusBadge'

const TH = 'px-3 py-2 align-bottom font-medium first:pl-4 last:pr-4'
const TD = 'px-3 py-1.5 first:pl-4 last:pr-4'

/** [M12, D74 U24] A value cell with a thin, faint bar under its number: the cell's value relative to the
 * largest in its column (`display.barWidths`), growing leftwards from the right edge of the right-aligned
 * number. Decorative (aria-hidden); the number, its status chip and the CSV are unchanged. */
function BarCell({
  width,
  className,
  children,
}: {
  width: number | null
  className: string
  children: ReactNode
}) {
  return (
    <td className={`${TD} ${className}`}>
      <span className="relative block pb-1">
        {children}
        {width != null && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute right-0 bottom-0 h-[3px] min-w-0.5 rounded-full bg-accent/35"
            style={{ width: `${(width * 100).toFixed(2)}%` }}
          />
        )}
      </span>
    </td>
  )
}

/** Evidence table. A period-grouped series with one metric is shown pivoted (hubs × periods, D74 U18);
 * everything else uses the long layout below.
 *
 * Long layout: headers are quiet (metric name, then unit and period in muted text); numbers are
 * right-aligned tabular figures exactly as the shared formatter gives them. Hubs the engine excluded from
 * a ranking are listed as "Not ranked" rows at the bottom, with the reason, instead of disappearing. In a
 * time series the period sits in its own column, and a single period is stated once in the subtitle, so
 * value headers name the period only when columns differ in period (D35). */
export function DataTable({ component }: { component: ResolvedTable }) {
  const pivot = periodPivot(component)
  if (pivot) return <PivotTable component={component} pivot={pivot} />
  return <LongTable component={component} />
}

function LongTable({ component }: { component: ResolvedTable }) {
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
  // One bar scale per value column, over the displayed rows (D74 U24); never across columns.
  const bars = new Map(columns.map((c) => [c.key, barWidths(rows.map((r) => r.cells[c.key]))]))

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
                <th key={c.key} className={`${TH} text-right`} title={c.help ?? undefined}>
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
                <BarCell
                  key={c.key}
                  width={bars.get(c.key)?.[i] ?? null}
                  className="whitespace-nowrap text-right tabular-nums text-ink"
                >
                  <CellText cell={row.cells[c.key]} spec={c} />
                </BarCell>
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

/** [M12, D74 U18] A period-grouped series with one metric: one row per hub, one column per period, the
 * metric and unit in the caption. Cells are the component's own cells through the shared formatter (status
 * and coverage markers included); a hub with no row for a period shows "—". On narrow screens the period
 * columns scroll inside the card while the hub column stays in place. */
function PivotTable({ component, pivot }: { component: ResolvedTable; pivot: PeriodPivot }) {
  const excluded = component.excluded ?? []
  const names = new Map(Object.entries(component.hub_names ?? {}))
  const { column } = pivot
  const STICKY = 'sticky left-0 z-[1] bg-surface shadow-[inset_-1px_0_0_var(--color-line)]'
  // One bar scale per displayed period column (D74 U24): hubs compared within a period.
  const bars = pivot.periods.map((_, i) => barWidths(pivot.hubs.map((h) => h.cells[i])))
  return (
    <>
      {/* The metric and unit stay put above the scrolling columns; the table's own caption names it for
          assistive technology. */}
      <p aria-hidden="true" className="px-4 pb-1 text-caption text-muted">
        <span className="text-ink-2">{metricLabel(column)}</span> · {column.unit}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-body">
          <caption className="sr-only">{`${metricLabel(column)} · ${column.unit}`}</caption>
          <thead className="border-b border-line text-left text-caption text-muted">
            <tr>
              <th className={`${TH} ${STICKY}`}>Hub</th>
              {pivot.periods.map((p) => (
                <th key={p} className={`${TH} text-right tabular-nums text-ink-2`}>
                  {p}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line/70">
            {pivot.hubs.map((h, row) => (
              <tr key={h.hub_id} className="group/row">
                <td
                  className={`${TD} ${STICKY} whitespace-nowrap text-ink group-hover/row:bg-subtle`}
                >
                  {h.hub_name}
                </td>
                {h.cells.map((cell, i) => (
                  <BarCell
                    key={pivot.periods[i]}
                    width={bars[i][row]}
                    className="whitespace-nowrap text-right tabular-nums text-ink group-hover/row:bg-subtle/60"
                  >
                    <CellText cell={cell} spec={column} />
                  </BarCell>
                ))}
              </tr>
            ))}
            {excluded.map((e) => (
              <tr key={`excluded-${e.hub_id}`} className="bg-subtle/50 text-ink-2">
                <td className={`${TD} ${STICKY} bg-subtle`}>{names.get(e.hub_id) ?? e.hub_id}</td>
                <td className={TD} colSpan={pivot.periods.length}>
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
    </>
  )
}
