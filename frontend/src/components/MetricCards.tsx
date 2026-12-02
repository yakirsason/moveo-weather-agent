import type { ResolvedTable } from '../api/client'
import { formatCoverage, HAZARD_LABELS } from '../format'
import { CellText } from './StatusBadge'

export function MetricCards({ component }: { component: ResolvedTable }) {
  const cards = component.cards ?? []
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  return (
    <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3">
      {cards.map((card, i) => {
        const coverage = formatCoverage(card.cell)
        const spec = columns.get(card.column_key) ?? card
        return (
          <div key={i} className="rounded-md border border-slate-200 px-4 py-3">
            <p className="text-xs text-slate-500">
              {card.hub_name}
              {card.hazard && ` · ${HAZARD_LABELS[card.hazard]}`}
              {card.period_label && ` · ${card.period_label}`}
            </p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
              <CellText cell={card.cell} spec={spec} />
              {card.cell.value != null && (
                <span className="ml-1 text-sm font-normal text-slate-500">{card.unit}</span>
              )}
            </p>
            <p className="text-xs text-slate-600">{card.label}</p>
            {coverage && <p className="mt-1 text-xs text-slate-400">Coverage {coverage}</p>}
          </div>
        )
      })}
    </div>
  )
}
