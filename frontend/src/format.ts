// The ONE number formatter used by every view: tables, charts, cards, breakdowns, copied text, and the CSV
// parity test (formatting an exported CSV value gives exactly the displayed text). Numbers are formatted,
// never recomputed. Precision is metric-aware (QA-07, D79): the backend sets a unit's display rule
// (`significant_digits`, `min_decimals`, `display_floor`; backend `metrics.DISPLAY_RULES`), otherwise the
// metric's fixed `decimals` apply. Loss per $1M: 3 significant digits, whole dollars from $100 (1,895; 2.69),
// "<0.01" below $0.01. FEMA frequencies: 1 decimal (14.6), 2 significant digits below 1 (0.27).
import type { Cell, HazardCode, ResolvedColumn, ResolvedTable, Schemas } from './api/client'

export const HAZARD_LABELS: Record<HazardCode, string> = {
  WNTW: 'Winter Weather',
  CWAV: 'Cold Wave',
  ISTM: 'Ice Storm',
  IFLD: 'Inland Flooding',
  CFLD: 'Coastal Flooding',
  HRCN: 'Hurricane',
  TRND: 'Tornado',
  HAIL: 'Hail',
  SWND: 'Strong Wind',
  HWAV: 'Heat Wave',
}

export const STATUS_TEXT: Record<Cell['status'], string> = {
  value: '',
  zero: '0',
  not_applicable: 'Not applicable',
  insufficient_data: 'Insufficient data',
  unavailable: 'Unavailable',
}

/** How a column's values are displayed (ResolvedColumn / MetricCard / AlertMetricView carry these fields). */
export type NumberSpec = {
  decimals: number
  significant_digits?: number | null
  min_decimals?: number | null
  display_floor?: number | null
}

const formatters = new Map<number, Intl.NumberFormat>()

function fixed(places: number): Intl.NumberFormat {
  let f = formatters.get(places)
  if (!f) {
    f = new Intl.NumberFormat('en-US', {
      minimumFractionDigits: places,
      maximumFractionDigits: places,
    })
    formatters.set(places, f)
  }
  return f
}

/** Decimal places that keep `digits` significant digits (backend `metrics._significant_places`, the same
 * steps: never negative; 0.0999 at 3 digits is "0.100", not "0.1000"). */
function significantPlaces(value: number, digits: number): number {
  if (value === 0) return digits - 1
  const magnitude = Math.floor(Math.log10(Math.abs(value)))
  let places = Math.max(0, digits - 1 - magnitude)
  const rounded = Number(value.toFixed(places))
  if (rounded !== 0 && Math.floor(Math.log10(Math.abs(rounded))) > magnitude)
    places = Math.max(0, places - 1)
  return places
}

export function formatNumber(value: number, spec: NumberSpec): string {
  const digits = spec.significant_digits ?? null
  if (digits == null) return fixed(spec.decimals).format(value)
  const floor = spec.display_floor ?? null
  if (floor != null && value !== 0 && Math.abs(value) < floor) return `<${floor}`
  let places = significantPlaces(value, digits)
  if (spec.min_decimals != null) places = Math.max(places, spec.min_decimals)
  return fixed(places).format(value)
}

const tickFormat = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 3 })

/** Chart axis ticks are scale marks, not evidence values: compact, without padded zeros. */
export function formatTick(value: number): string {
  return tickFormat.format(value)
}

/** Display text of an evidence cell. Missing data is never shown as 0 (D10). */
export function formatCell(cell: Cell | undefined | null, spec: NumberSpec): string {
  if (!cell) return '—'
  if (cell.status === 'value' && cell.value != null) return formatNumber(cell.value, spec)
  return STATUS_TEXT[cell.status]
}

/** Numeric value to plot, or null (a gap) for missing data; a real zero is plotted as 0. */
export function plotValue(cell: Cell | undefined | null): number | null {
  if (!cell) return null
  if (cell.status === 'zero') return 0
  return cell.status === 'value' && cell.value != null ? cell.value : null
}

/** A share (0..1) as a whole percent; a positive share that rounds to 0 reads "<1%", never a false "0%". */
export function formatShare(share: number): string {
  const percent = Math.round(share * 100)
  return percent === 0 && share > 0 ? '<1%' : `${percent}%`
}

export type Category = Schemas['Category']

/** [M12, D73] The hazards each FEMA category total covers (backend `metrics.CATEGORY_HAZARDS`). Labels only;
 * the CSV parity test checks this text against the export's category lines. */
export const CATEGORY_HAZARDS: Record<Category, HazardCode[]> = {
  Winter: ['WNTW', 'CWAV', 'ISTM'],
  Flood: ['IFLD', 'CFLD'],
  Hurricane: ['HRCN'],
  'Severe Storm': ['TRND', 'HAIL', 'SWND'],
  Heat: ['HWAV'],
}

export type CategoryTotal = { category: Category; hazards: string; cell: Cell; text: string }

/** [M12, D73] A hub breakdown's category totals (each category's building-loss index, $ per $1M/yr, D79) as the breakdown
 * shows them: copied from the evidence (`breakdown.category_totals`) in the backend's fixed category order (as in the
 * CSV: Winter, Flood, Hurricane, Severe Storm, Heat) and formatted with the
 * building-loss-rate column's display rule, so the text equals the CSV value formatted the same way. Never
 * summed here; a missing total keeps its status (D10). Empty when the evidence has none, or when the view
 * leaves out the building-loss-rate column (the totals then have no column to follow). */
export function categoryTotals(
  component: Pick<ResolvedTable, 'columns' | 'breakdown'>,
): { column: ResolvedColumn; totals: CategoryTotal[] } | null {
  const column = component.columns.find((c) => c.key === 'building_loss_rate')
  const given = component.breakdown?.category_totals ?? {}
  const entries = (Object.keys(CATEGORY_HAZARDS) as Category[]).flatMap((category) => {
    const cell = given[category]
    return cell ? [[category, cell] as const] : []
  })
  if (!column || entries.length === 0) return null
  return {
    column,
    totals: entries.map(([category, cell]) => ({
      category,
      hazards: (CATEGORY_HAZARDS[category] ?? []).map((h) => HAZARD_LABELS[h]).join(' + '),
      cell,
      text: formatCell(cell, column),
    })),
  }
}

export function formatCoverage(cell: Cell | undefined | null): string | null {
  const cov = cell?.coverage
  if (!cov) return null
  return `${cov.valid_days}/${cov.expected_days} days`
}

export function isIncompleteCoverage(cell: Cell | undefined | null): boolean {
  const cov = cell?.coverage
  return cov != null && cov.valid_days < cov.expected_days
}

// Categorical slots in fixed order (validated reference palette, light mode); colour follows the series.
export const SERIES_COLORS = [
  '#257de0',
  '#f47230',
  '#00b894',
  '#f2a600',
  '#ee7fac',
  '#008a17',
  '#6a4ce2',
  '#ec4647',
]
