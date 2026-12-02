import type { Cell } from '../api/client'
import { formatCell, formatCoverage, isIncompleteCoverage, type NumberSpec } from '../format'

// Missing-data statuses are chips with their own words, so colour is never the only signal (D10):
// not applicable is neutral, insufficient data is a data-quality warning, unavailable is a failure.
const BADGE: Partial<Record<Cell['status'], string>> = {
  not_applicable: 'bg-subtle text-ink-2 ring-line',
  insufficient_data: 'bg-warn-soft text-warn ring-warn/25',
  unavailable: 'bg-danger-soft text-danger ring-danger/25',
}

const BADGE_HINT: Partial<Record<Cell['status'], string>> = {
  not_applicable:
    'The hazard does not apply to this county (FEMA). Counted as 0 only in the aggregate.',
  insufficient_data: 'FEMA has too little data for a value. It is never treated as 0.',
  unavailable: 'The source returned no value for this cell.',
}

/** Coverage below 100 % as a warning chip: "329/335 days" (days with data / days in the period). */
export function CoverageChip({ cell }: { cell: Cell | undefined | null }) {
  const coverage = isIncompleteCoverage(cell) ? formatCoverage(cell) : null
  if (!coverage) return null
  return (
    <span
      className="ml-1.5 inline-flex items-center gap-1 whitespace-nowrap rounded-chip bg-warn-soft px-1.5 text-caption font-normal text-warn"
      title="Partial coverage: days with data / days in the period"
    >
      <span aria-hidden="true">◐</span>
      {coverage}
    </span>
  )
}

/** A cell's display: the formatted number, or a status chip for missing data (never a 0). Coverage below
 * 100% is shown next to the value (D34) unless the caller shows it itself, and an extreme's date (e.g.
 * maximum wind gust) when present. */
export function CellText({
  cell,
  spec,
  coverage = true,
}: {
  cell: Cell | undefined
  spec: NumberSpec
  coverage?: boolean
}) {
  const text = formatCell(cell, spec)
  const badge = cell ? BADGE[cell.status] : undefined
  return (
    <>
      {badge ? (
        <span
          className={`inline-block whitespace-nowrap rounded-chip px-1.5 py-px text-caption font-normal ring-1 ring-inset ${badge}`}
          title={cell ? BADGE_HINT[cell.status] : undefined}
        >
          {text}
        </span>
      ) : (
        text
      )}
      {cell?.value_date && (
        <span className="ml-1 text-caption font-normal text-muted">on {cell.value_date}</span>
      )}
      {coverage && <CoverageChip cell={cell} />}
    </>
  )
}
