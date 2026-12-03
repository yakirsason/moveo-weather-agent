// Readable tool-call summaries for the Analysis trace (M12, D74 U17). The trace event carries the tool's actual
// arguments as compact JSON (QA-09); business users see one line instead, e.g.
// "Miami, Houston · Maximum wind gust · last 5 years · by year", and the JSON stays behind "Details" (QA-05).
// Names come from what the run already shows: hub names and metric labels of its components, hazard labels
// from format.ts. An id the run does not name is made readable ("maximum_wind_gust" -> "Maximum wind gust").
// Nothing here is evidence: the summary restates the request, never a result.
import type { ResolvedTable } from './api/client'
import { metricLabel, periodText } from './display.ts'
import { HAZARD_LABELS } from './format.ts'

export type TraceNames = { hubs: Map<string, string>; metrics: Map<string, string> }

type Components = Pick<ResolvedTable, 'columns' | 'rows' | 'hub_names'>[]

/** Hub names and metric labels known from the run's components. */
export function traceNames(components: Components): TraceNames {
  const hubs = new Map<string, string>()
  const metrics = new Map<string, string>()
  for (const c of components) {
    for (const [id, name] of Object.entries(c.hub_names ?? {})) hubs.set(id, name)
    for (const r of c.rows) hubs.set(r.hub_id, r.hub_name)
    for (const col of c.columns) {
      const [metricId, part] = col.key.split(':')
      const label = metricLabel(col).split(' — ')[0] // the metric, without a period suffix
      const hazard = part ? HAZARD_LABELS[part as keyof typeof HAZARD_LABELS] : undefined
      // "Building loss rate - Hurricane" names the metric "Building loss rate"; a label that does not end
      // with its hazard ("Hurricane frequency") does not name the bare metric.
      if (!hazard) {
        if (!part || !metrics.has(metricId)) metrics.set(metricId, label)
      } else if (label.endsWith(` - ${hazard}`)) {
        metrics.set(metricId, label.slice(0, -` - ${hazard}`.length))
      }
    }
  }
  return { hubs, metrics }
}

/** "maximum_wind_gust" -> "Maximum wind gust"; "st_louis" -> "St louis". */
function readable(id: string): string {
  const words = id.replace(/_/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** A hub's short name: the city part of "Miami, FL". */
function hubName(id: string, names: TraceNames): string {
  const name = names.hubs.get(id)
  return name ? name.replace(/, [A-Z]{2}$/, '') : readable(id)
}

type Json = Record<string, unknown>
const isObject = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

const RELATIVE: Record<string, (n: number | null) => string> = {
  last_calendar_year: () => 'last calendar year',
  year_to_date: () => 'year to date',
  last_n_years: (n) => (n === 1 ? 'last year' : `last ${n ?? 'n'} years`),
  last_n_days: (n) => `last ${n ?? 'n'} days`,
  last_n_years_to_date: (n) => `last ${n ?? 'n'} years to date`,
}

function periodSummary(period: unknown): string | null {
  if (!isObject(period)) return null
  const start = text(period.start)
  const end = text(period.end)
  if (start && end) return periodText(start, end)
  const relative = text(period.relative)
  const n = typeof period.n === 'number' ? period.n : null
  return relative ? (RELATIVE[relative]?.(n) ?? readable(relative)) : null
}

function metricName(metric: Json, names: TraceNames): string {
  const id = text(metric.metric_id) ?? 'metric'
  const label = names.metrics.get(id) ?? readable(id)
  const hazard = text(metric.hazard)
  const category = text(metric.category)
  const of = hazard ? (HAZARD_LABELS[hazard as keyof typeof HAZARD_LABELS] ?? hazard) : category
  return of ? `${label} - ${of}` : label
}

const OPS: Record<string, string> = { gt: '>', gte: '≥', lt: '<', lte: '≤' }

function hubsSummary(selector: unknown, names: TraceNames): string[] {
  if (!isObject(selector)) return ['all hubs']
  const out: string[] = []
  const ids = Array.isArray(selector.hub_ids)
    ? selector.hub_ids.filter((x) => typeof x === 'string')
    : []
  if (ids.length) out.push(ids.map((id) => hubName(id, names)).join(', '))
  else out.push(text(selector.region) ? `${selector.region} hubs` : 'all hubs')
  for (const f of Array.isArray(selector.filters) ? selector.filters : []) {
    if (!isObject(f) || !isObject(f.metric)) continue
    const period = periodSummary(f.metric.period)
    const op = OPS[text(f.op) ?? ''] ?? text(f.op) ?? ''
    out.push(
      `where ${metricName(f.metric, names)}${period ? ` (${period})` : ''} ${op} ${String(f.value)}`,
    )
  }
  return out
}

/** Metrics with their periods: one shared period is named once, after the metrics. */
function metricsSummary(metrics: Json[], names: TraceNames): string[] {
  const periods = metrics.map((m) => periodSummary(m.period))
  const shared = periods.every((p) => p === periods[0]) ? periods[0] : undefined
  const labels = metrics.map((m, i) =>
    shared === undefined && periods[i]
      ? `${metricName(m, names)} (${periods[i]})`
      : metricName(m, names),
  )
  return [labels.join(', '), ...(shared ? [shared] : [])]
}

/** One readable line for a tool call's arguments, or null when they cannot be read (the JSON then stays
 * available under "Details"). */
export function argumentSummary(
  tool: string | null | undefined,
  argumentsJson: string | null | undefined,
  names: TraceNames,
): string | null {
  if (!argumentsJson) return null
  let args: unknown
  try {
    args = JSON.parse(argumentsJson)
  } catch {
    return null // cut at the trace's length limit, or not JSON
  }
  if (!isObject(args)) return null
  const parts: string[] = []
  switch (tool) {
    case 'rank_hubs': {
      parts.push(...hubsSummary(args.hubs, names))
      if (isObject(args.metric)) parts.push(...metricsSummary([args.metric], names))
      if (typeof args.limit === 'number') parts.push(`top ${args.limit}`)
      if (args.order === 'asc') parts.push('lowest first')
      break
    }
    case 'compare_hubs': {
      parts.push(...hubsSummary(args.hubs, names))
      const metrics = Array.isArray(args.metrics) ? args.metrics.filter(isObject) : []
      if (metrics.length) parts.push(...metricsSummary(metrics, names))
      if (text(args.group_by)) parts.push(`by ${args.group_by}`)
      break
    }
    case 'analyze_hub': {
      const id = text(args.hub_id)
      if (id) parts.push(hubName(id, names), 'hazard breakdown')
      break
    }
    case 'get_hubs':
      parts.push(text(args.region) ? `${args.region} hubs` : 'all hubs')
      break
    case 'get_metrics': {
      const ids = Array.isArray(args.metric_ids)
        ? args.metric_ids.filter((x) => typeof x === 'string')
        : []
      parts.push(
        ids.length
          ? ids.map((id) => names.metrics.get(id) ?? readable(id)).join(', ')
          : 'metric catalog',
      )
      break
    }
    default:
      return null
  }
  return parts.filter(Boolean).join(' · ') || null
}
