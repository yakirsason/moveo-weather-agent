// Display helpers for labels, periods and chart scales (M6b). They never touch evidence values: numbers
// are formatted only by `format.ts`. Column labels arrive from the backend as "<metric> — <period label>"
// (D35, engine.weather_column) together with the structured period, so the UI can show the metric and a
// readable period separately (e.g. "Snow days" + "1 Jan – 1 Dec 2026" instead of "2026-01-01..2026-12-01").
import type { ResolvedColumn, ResolvedTable, Schemas } from './api/client'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const LABEL_SEPARATOR = ' — '

type Ymd = { y: number; m: number; d: number }

function parseDate(iso: string): Ymd | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso)
  if (!match) return null
  return { y: Number(match[1]), m: Number(match[2]), d: Number(match[3]) }
}

function lastDayOfMonth(y: number, m: number): number {
  return new Date(Date.UTC(y, m, 0)).getUTCDate()
}

/** Exact date range in words: "1 Jan – 1 Dec 2026", "15 Dec 2025 – 3 Jan 2026", "4 Mar 2026". */
export function dateRange(startIso: string, endIso: string): string {
  const s = parseDate(startIso)
  const e = parseDate(endIso)
  if (!s || !e) return `${startIso} – ${endIso}`
  const full = (x: Ymd) => `${x.d} ${MONTHS[x.m - 1]} ${x.y}`
  if (s.y === e.y && s.m === e.m && s.d === e.d) return full(s)
  if (s.y === e.y) return `${s.d} ${MONTHS[s.m - 1]} – ${full(e)}`
  return `${full(s)} – ${full(e)}`
}

/** Compact period name: "2025" and "2021–2025" for whole calendar years, "Mar 2025" for a whole month,
 * otherwise the exact range. */
export function periodText(startIso: string, endIso: string): string {
  const s = parseDate(startIso)
  const e = parseDate(endIso)
  if (!s || !e) return dateRange(startIso, endIso)
  if (s.m === 1 && s.d === 1 && e.m === 12 && e.d === 31) {
    return s.y === e.y ? String(s.y) : `${s.y}–${e.y}`
  }
  if (s.y === e.y && s.m === e.m && s.d === 1 && e.d === lastDayOfMonth(e.y, e.m)) {
    return `${MONTHS[s.m - 1]} ${s.y}`
  }
  return dateRange(startIso, endIso)
}

/** The metric part of a column label ("Snow days" from "Snow days — 2026-01-01..2026-12-01"). Labels
 * without a period suffix are returned unchanged. */
export function metricLabel(column: Pick<ResolvedColumn, 'label' | 'period'>): string {
  if (!column.period) return column.label
  const at = column.label.lastIndexOf(LABEL_SEPARATOR)
  return at > 0 ? column.label.slice(0, at) : column.label
}

/** Readable period of a column, or null when the column has no period (FEMA metrics). */
export function columnPeriod(column: Pick<ResolvedColumn, 'period'>): string | null {
  return column.period ? periodText(column.period.start, column.period.end) : null
}

/** One-line readable column label: "Snow days, 2025" (or just the metric when there is no period, or
 * when the period is shown elsewhere, as in a time series with its own Period column). */
export function columnText(
  column: Pick<ResolvedColumn, 'label' | 'period'>,
  { withPeriod = true }: { withPeriod?: boolean } = {},
): string {
  const period = withPeriod ? columnPeriod(column) : null
  return period ? `${metricLabel(column)}, ${period}` : metricLabel(column)
}

/** A time series lists its periods per row (or on the x axis), so labels drop the period suffix. */
export function isTimeSeries(component: Pick<ResolvedTable, 'matrix_kind' | 'rows'>): boolean {
  return component.matrix_kind === 'time_series' || component.rows.some((r) => r.period_label)
}

/** Whether a component's labels must name the period: only when its columns cover different periods
 * (e.g. 2024 vs 2025 side by side). Otherwise the subtitle states the one period once. */
export function labelsNeedPeriod(
  component: Pick<ResolvedTable, 'columns' | 'matrix_kind' | 'rows'>,
) {
  if (isTimeSeries(component)) return false
  const periods = new Set(
    component.columns.map((c) => (c.period ? `${c.period.start}/${c.period.end}` : '')),
  )
  return periods.size > 1
}

/** Component title with raw column labels replaced by readable ones. */
export function componentTitle(component: ResolvedTable): string {
  const withPeriod = labelsNeedPeriod(component)
  let title = component.title
  for (const column of component.columns) {
    if (column.period && title.includes(column.label)) {
      title = title.replace(column.label, columnText(column, { withPeriod }))
    }
  }
  return title
}

/** Subtitle parts ("% | 2025-01-01 to 2025-12-31 | Open-Meteo ERA5") with ISO ranges in words. */
export function subtitleParts(subtitle: string | null | undefined): string[] {
  if (!subtitle) return []
  return subtitle
    .split(' | ')
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const range = /^(\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})$/.exec(part)
      return range ? dateRange(range[1], range[2]) : part
    })
}

/** Round axis ticks from 0 (or the data minimum when negative) to a "nice" maximum: 0, 50, 100, 150 rather
 * than 0, 65, 130, 195. Scale marks only, never evidence values. */
export function niceTicks(min: number, max: number, target = 5): number[] {
  const lo = Math.min(0, min)
  const hi = Math.max(0, max)
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi === lo) return [0, hi === 0 ? 1 : hi]
  const rough = (hi - lo) / Math.max(1, target - 1)
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = ([1, 2, 2.5, 5, 10].find((f) => f * power >= rough) ?? 10) * power
  const start = Math.floor(lo / step) * step
  const end = Math.ceil(hi / step) * step
  const ticks: number[] = []
  for (let v = start; v <= end + step / 2; v += step) ticks.push(Number(v.toPrecision(12)))
  return ticks
}

/** 1st, 2nd, 3rd, 4th, 11th, 12th, 13th, 21st, 22nd, 101st ... */
export function ordinal(n: number): string {
  const tens = n % 100
  const suffix =
    tens >= 11 && tens <= 13
      ? 'th'
      : (({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th')
  return `${n}${suffix}`
}

/** D50 / D74 U25: a rank among hubs in words, "3rd of 9 hubs" (or "tied 3rd of 9 hubs"); the rank and its
 * denominator come from the evidence context, never computed here. Null when the hub has no comparable
 * value. */
export function rankText(rank: Schemas['RankAmongHubs'] | null | undefined): string | null {
  if (!rank || rank.rank == null) return null
  return `${rank.tied_with?.length ? 'tied ' : ''}${ordinal(rank.rank)} of ${rank.of} hubs`
}

/** D74 U25: the tooltip of a hazard's rank, e.g. "Chicago ranks 3rd highest of the 9 active hubs with a
 * value for Inland Flooding" (and who it is tied with). */
export function rankTitle(
  rank: Schemas['RankAmongHubs'] | null | undefined,
  hub: string,
  hazard: string,
  names: Map<string, string>,
): string | undefined {
  if (!rank || rank.rank == null) return undefined
  const tied = rank.tied_with?.length
    ? `, tied with ${rank.tied_with.map((id) => (names.get(id) ?? id).replace(/, [A-Z]{2}$/, '')).join(', ')}`
    : ''
  return `${hub} ranks ${ordinal(rank.rank)} highest of the ${rank.of} active hubs with a value for ${hazard}${tied}`
}

/** D74 U25: a hazard's share of the hub's building-loss index in words: "89% of this hub's total"; a real
 * but tiny share reads "under 1% ..." (never a false 0%). Only for a hazard with a value: not applicable or
 * missing hazards show their status, no share. */
export function shareText(
  share: number | null | undefined,
  cell: Schemas['Cell'] | null | undefined,
): string | null {
  if (share == null || cell?.status !== 'value') return null
  const percent = Math.round(share * 100)
  return `${percent === 0 && share > 0 ? 'under 1%' : `${percent}%`} of this hub's total`
}

/** D74 U25: coverage for a chart tooltip only when it is partial, "partial: 83 of 90 days"; complete
 * coverage is not repeated on every point. */
export function partialCoverageText(cell: Schemas['Cell'] | null | undefined): string | null {
  const cov = cell?.coverage
  if (!cov || cov.valid_days >= cov.expected_days) return null
  return `partial: ${cov.valid_days} of ${cov.expected_days} days`
}

/** [M12, D74 U24] In-cell bar widths (0..1) for one displayed table column: each cell's value relative to
 * the largest positive value among the given cells. Decorative only: no number is shown from it, and it never
 * compares across columns. Missing, insufficient-data and not-applicable cells get no bar (D10), and neither
 * do zero or negative values. */
export function barWidths(
  cells: readonly (Schemas['Cell'] | null | undefined)[],
): (number | null)[] {
  const values = cells.map((c) =>
    c?.status === 'value' && c.value != null && c.value > 0 ? c.value : null,
  )
  const max = Math.max(0, ...values.map((v) => v ?? 0))
  return values.map((v) => (v != null && max > 0 ? v / max : null))
}

/** Most period columns a pivoted table shows (a year by month); longer series keep the long layout. */
export const MAX_PIVOT_PERIODS = 12

export type PeriodPivot = {
  column: ResolvedColumn
  periods: string[]
  hubs: { hub_id: string; hub_name: string; cells: (Schemas['Cell'] | undefined)[] }[]
}

/** [M12, D74 U18] A period-grouped table with one metric, laid out as one row per hub and one column per
 * period. The cells are the component's own cells, unchanged; hubs and periods keep the order the evidence
 * gives (first appearance). A hub without a row for a period gets no cell (shown as "—", never 0). Null,
 * so the long layout stays, when the rows are not a plain hub × period series: more than one metric column,
 * hazard rows, ranks, a repeated hub-period pair, or more than MAX_PIVOT_PERIODS periods. */
export function periodPivot(
  component: Pick<ResolvedTable, 'columns' | 'rows' | 'matrix_kind'>,
): PeriodPivot | null {
  const { columns, rows } = component
  if (columns.length !== 1 || rows.length === 0) return null
  if (rows.some((r) => !r.period_label || r.hazard || r.rank != null)) return null
  const column = columns[0]
  const periods = [...new Set(rows.map((r) => r.period_label as string))]
  if (periods.length > MAX_PIVOT_PERIODS) return null
  const byHub = new Map<string, PeriodPivot['hubs'][number]>()
  const seen = new Set<string>()
  for (const r of rows) {
    let hub = byHub.get(r.hub_id)
    if (!hub) {
      hub = { hub_id: r.hub_id, hub_name: r.hub_name, cells: periods.map(() => undefined) }
      byHub.set(r.hub_id, hub)
    }
    const pair = `${r.hub_id}|${r.period_label}`
    if (seen.has(pair)) return null // the same hub and period twice: not a plain series
    seen.add(pair)
    const i = periods.indexOf(r.period_label as string)
    hub.cells[i] = r.cells[column.key]
  }
  return { column, periods, hubs: [...byHub.values()] }
}

/** Hazards a breakdown shows before "Show all" (D74 U19). */
export const BREAKDOWN_TOP = 4

/** [M12, D74 U19] The rows a breakdown list shows: collapsed, the first BREAKDOWN_TOP rows that hold a value
 * (the evidence lists hazards largest first), so not-applicable and missing rows sit under the toggle;
 * expanded, every row. Always in the evidence order, the same objects (nothing recomputed). */
export function breakdownRows<T extends { cell?: Schemas['Cell'] | null }>(
  points: T[],
  expanded: boolean,
): T[] {
  if (expanded) return points
  return points
    .filter((p) => p.cell?.status === 'value' || p.cell?.status === 'zero')
    .slice(0, BREAKDOWN_TOP)
}
