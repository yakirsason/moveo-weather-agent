import type { Cell } from '../api/client'
import { formatCell, formatCoverage, isIncompleteCoverage, type NumberSpec } from '../format'

const BADGE: Partial<Record<Cell['status'], string>> = {
  not_applicable: 'bg-slate-100 text-slate-600',
  insufficient_data: 'bg-amber-50 text-amber-800',
  unavailable: 'bg-red-50 text-red-700',
}

/** A cell's display: the formatted number, or a status badge for missing data (never a 0). Coverage below
 * 100% is shown next to the value (D34), and an extreme's date (e.g. maximum wind gust) when present. */
export function CellText({ cell, spec }: { cell: Cell | undefined; spec: NumberSpec }) {
  const text = formatCell(cell, spec)
  const badge = cell ? BADGE[cell.status] : undefined
  const coverage = isIncompleteCoverage(cell) ? formatCoverage(cell) : null
  return (
    <>
      {badge ? <span className={`rounded px-1.5 py-0.5 text-xs ${badge}`}>{text}</span> : text}
      {cell?.value_date && (
        <span className="ml-1 text-xs text-slate-500">on {cell.value_date}</span>
      )}
      {coverage && (
        <span
          className="ml-1 whitespace-nowrap text-xs text-amber-700"
          title="Coverage: days with data"
        >
          ({coverage})
        </span>
      )}
    </>
  )
}
