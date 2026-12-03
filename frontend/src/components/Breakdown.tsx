import { useId, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import type { HazardCode, ResolvedTable } from '../api/client'
import {
  BREAKDOWN_TOP,
  breakdownRows,
  columnText,
  rankText,
  rankTitle,
  shareText,
} from '../display'
import { categoryTotals, HAZARD_LABELS, plotValue } from '../format'
import { Icon } from './Icon'
import { CellText } from './StatusBadge'

const HAZARD_BY_LABEL = new Map(
  Object.entries(HAZARD_LABELS).map(([code, label]) => [label, code as HazardCode]),
)
// D50: shares of the hub's index and ranks among hubs are about the building-loss rate
const RANKED_COLUMN = 'building_loss_rate'

/** Hazard breakdown of one hub as a ranked list with horizontal bars in the accent. Bar length is only a
 * visual scale relative to the largest value shown; every printed number is an evidence cell through the
 * shared formatter. Missing values get no bar and show their status chip instead of a 0. D50: the loss-rate
 * list also shows each hazard's share of the hub's index and its rank among the active hubs, copied from
 * the evidence context (`component.breakdown`), so ranks and shares cited in the answer are visible.
 * [M12, D73] Under the loss-rate list, each hazard category's total (its building-loss index) from the same
 * context, so a category total the answer cites is on screen; no bars (they are sums of the rows above).
 * [M12, D74 U19] Compact by default: the top four hazards with a value, then "Show all N hazards" (not
 * applicable and missing rows sit under it); the category totals are in a closed disclosure. Both stay in
 * the component, and values, order and bar scale do not change when expanded.
 * [M12, D74 U25] Ranks and shares in words ("3rd of 9 hubs", "89% of this hub's total", a full sentence in
 * the tooltip); a hazard without a value shows its status only, no share; one muted line explains the bars. */
export function Breakdown({ component }: { component: ResolvedTable }) {
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const standings = component.breakdown?.hazards ?? {}
  const series = component.series ?? []
  const categories = categoryTotals(component)
  const categoriesId = useId()
  const [expanded, setExpanded] = useState(false)
  const names = new Map(Object.entries(component.hub_names ?? {}))
  const hubId = component.breakdown?.hub_id
  const hub = ((hubId && names.get(hubId)) || 'This hub').replace(/, [A-Z]{2}$/, '')
  if (series.length === 0) {
    return <p className="px-4 py-6 text-body text-muted">No numeric values to show.</p>
  }
  const total = Math.max(0, ...series.map((s) => s.points.length))
  const hidden = series.some((s) => breakdownRows(s.points, false).length < s.points.length)
  return (
    <div className="space-y-5 px-4 pt-1 pb-3">
      {series.map((s) => {
        const col = columns.get(s.column_key)
        if (!col) return null
        const max = Math.max(0, ...s.points.map((p) => plotValue(p.cell) ?? 0))
        const ranked = s.column_key === RANKED_COLUMN && component.breakdown != null
        return (
          <div key={s.key}>
            <div className="mb-1.5 flex items-baseline justify-between gap-4 text-caption text-muted">
              <span>{series.length > 1 ? columnText(col) : 'Hazard'}</span>
              <span title={col.help ?? undefined}>{col.unit}</span>
            </div>
            <ul className="divide-y divide-line/70">
              {breakdownRows(s.points, expanded).map((p) => {
                const v = plotValue(p.cell)
                const width = v != null && max > 0 ? `${(v / max) * 100}%` : '0%'
                const hazard = HAZARD_BY_LABEL.get(p.label)
                const standing = ranked && hazard ? standings[hazard] : undefined
                const rank = rankText(standing?.rank)
                const share = shareText(standing?.share, p.cell)
                return (
                  <li
                    key={p.label}
                    className={`grid items-center gap-x-4 py-1.5 text-body ${
                      ranked
                        ? 'grid-cols-[minmax(7rem,10rem)_1fr_minmax(6rem,auto)] sm:grid-cols-[minmax(7rem,10rem)_1fr_minmax(6rem,auto)_minmax(7.5rem,auto)]'
                        : 'grid-cols-[minmax(7rem,10rem)_1fr_minmax(6rem,auto)]'
                    }`}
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
                    {ranked && (
                      <span className="col-span-3 flex justify-end gap-3 text-caption whitespace-nowrap tabular-nums text-muted sm:col-span-1">
                        <span title="This hazard's part of the hub's building-loss index">
                          {share ?? ''}
                        </span>
                        <span title={rankTitle(standing?.rank, hub, p.label, names)}>
                          {rank ?? ''}
                        </span>
                      </span>
                    )}
                  </li>
                )
              })}
            </ul>
            <p className="mt-1.5 text-caption text-muted">
              {ranked
                ? "Bars compare this hub's hazards (longest = largest). Ranks compare the active hubs."
                : "Bars compare this hub's hazards (longest = largest)."}
            </p>
            {s.column_key === RANKED_COLUMN && categories && (
              <details className="group/totals mt-3 text-caption text-muted">
                <summary className="flex w-fit select-none items-center gap-1 hover:text-ink">
                  <Icon
                    icon={ChevronRight}
                    size={14}
                    className="transition-transform group-open/totals:rotate-90"
                  />
                  <span id={categoriesId}>Category totals</span>
                </summary>
                <ul
                  aria-labelledby={categoriesId}
                  className="mt-1 rounded-control bg-subtle px-3 py-1.5 text-meta"
                >
                  {categories.totals.map((t) => (
                    <li
                      key={t.category}
                      className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 py-0.5"
                    >
                      <span className="min-w-0">
                        <span className="font-medium text-ink-2">{t.category}</span>
                        <span className="text-muted"> · {t.hazards}</span>
                      </span>
                      <span className="text-right whitespace-nowrap tabular-nums text-ink-2">
                        <CellText cell={t.cell} spec={categories.column} />
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )
      })}
      {hidden && (
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((e) => !e)}
          className="-mt-3 rounded-full px-2 py-0.5 text-meta text-accent hover:bg-accent-soft"
        >
          {expanded ? `Show top ${BREAKDOWN_TOP}` : `Show all ${total} hazards`}
        </button>
      )}
    </div>
  )
}
