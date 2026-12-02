import type { ResolvedTable } from '../api/client'
import { columnPeriod, labelsNeedPeriod, metricLabel } from '../display'
import { formatCoverage, HAZARD_LABELS, isIncompleteCoverage } from '../format'
import { CellText } from './StatusBadge'

// Literal classes so Tailwind generates them: columns follow the number of cards (max three).
const GRID = ['', '', 'sm:grid-cols-2', 'sm:grid-cols-2 lg:grid-cols-3']
const TILE_BORDERS = [
  '',
  '',
  'sm:border-r sm:[&:nth-child(2n)]:border-r-0',
  'sm:border-r sm:[&:nth-child(2n)]:border-r-0 lg:[&:nth-child(2n)]:border-r lg:[&:nth-child(3n)]:border-r-0',
]

/** Metric tiles in one strip divided by hairlines (they report; nothing is selectable). Each tile: what it
 * measures, the value with its unit, and its coverage, each said once. The figure's title and subtitle
 * already name the metric and period, so a tile repeats the metric only when tiles differ in metric. */
export function MetricCards({ component }: { component: ResolvedTable }) {
  const cards = component.cards ?? []
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const multiMetric = new Set(cards.map((c) => c.column_key)).size > 1
  const withPeriod = labelsNeedPeriod(component)
  const n = Math.min(cards.length, 3)
  return (
    <div className={`grid grid-cols-1 border-t border-line ${GRID[n]}`}>
      {cards.map((card, i) => {
        const column = columns.get(card.column_key)
        const spec = column ?? card
        const metric = column ? metricLabel(column) : card.label
        const period = column && withPeriod ? columnPeriod(column) : null
        const where = [
          card.hub_name,
          card.hazard ? HAZARD_LABELS[card.hazard] : null,
          card.period_label,
        ]
          .filter(Boolean)
          .join(', ')
        const coverage = formatCoverage(card.cell)
        const partial = isIncompleteCoverage(card.cell)
        return (
          <div
            key={i}
            className={`border-b border-line px-4 py-3 last:border-b-0 ${TILE_BORDERS[n]}`}
          >
            <p className="text-meta text-ink-2">
              {multiMetric ? metric : where}
              {multiMetric && period && <span className="text-muted">, {period}</span>}
            </p>
            <p className="mt-1 text-figure font-semibold tabular-nums text-ink">
              <CellText cell={card.cell} spec={spec} coverage={false} />
              {card.cell.value != null && (
                <span className="ml-1 text-body font-normal tracking-normal text-muted">
                  {card.unit}
                </span>
              )}
            </p>
            {multiMetric && <p className="mt-1 text-caption text-muted">{where}</p>}
            {coverage && (
              <p
                className={`mt-1 text-caption tabular-nums ${partial ? 'text-warn' : 'text-muted'}`}
                title="Coverage: days with data / days in the period"
              >
                {partial && <span aria-hidden="true">◐ </span>}
                {partial ? 'Partial coverage' : 'Coverage'} {coverage}
              </p>
            )}
          </div>
        )
      })}
    </div>
  )
}
