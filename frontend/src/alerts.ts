// Alerts view logic (M12f, D78; refined in M12h, D80): the page state, the monitoring status, the kind of each
// change, its plain explanation, the grouping of one hub addition or removal into one network event, and the
// coverage stated once per ranking. Pure functions over the alerts API (`GET /api/alerts`,
// `POST /api/alerts/check`), so every rule has a unit test (src/test/alerts.test.ts) without rendering.
//
// Numbers: values reach the screen only as the snapshot Cells through format.ts (`formatCell`, `CellText`);
// ranks and coverage counts are copied as the engine stored them. The only arithmetic is on two displayed
// integers of one fact: the places a rank moved (new rank - old rank), the days missing (days in the period -
// days with data) and the day-count difference of a count metric ("one more day"). A rank that moved while
// the hub's own value did not is explained with the backend's `rank_cause` (D78), so a network change (hubs
// added or removed) never reads as a change in risk, and names only the hubs that actually moved it (D82:
// `hubs_joined`/`hubs_left`/`hubs_crossed`); events stored before D82 are verified against their own check
// (`attribute`) before any hub is named.
import type {
  AlertEvent,
  AlertHubState,
  AlertMetricView,
  AlertRuleStatus,
  AlertsView,
} from './api/client'
import { barWidths, metricLabel } from './display.ts'
import { formatCell, type NumberSpec } from './format.ts'

/** The checks run only on request: the app has no internal timer (main.py: `POST /api/alerts/check` is the
 * "Check now" button and the inbound webhook for an external scheduler; architecture §12 "Not built: an
 * in-process timer"). The view states this; it never shows a schedule that does not exist. */
export const MONITORING_MODE = {
  label: 'Manual',
  title: 'Manual checks',
  text: 'Checks run when someone presses Check now. No automatic schedule is set up.',
  detail:
    'This app has no built-in timer. An external scheduler (cron, Task Scheduler) can run the same check through POST /api/alerts/check or `python -m app.cli check-alerts`.',
}

// --------------------------------------------------------------------------- time

function ms(iso: string | null | undefined): number | null {
  if (!iso) return null
  const t = new Date(iso).getTime() // microseconds are truncated to the stored millisecond stamp
  return Number.isNaN(t) ? null : t
}

/** The latest check: the most recent `last_checked_at` of any rule (one check stamps every rule alike). */
export function lastCheckedAt(rules: AlertRuleStatus[]): string | null {
  let best: string | null = null
  for (const r of rules) {
    const t = ms(r.last_checked_at)
    if (t != null && (best == null || t > (ms(best) ?? 0))) best = r.last_checked_at ?? null
  }
  return best
}

/** Alerts raised by the latest check (same stamp as the latest `last_checked_at`). */
export function isFromLastCheck(event: AlertEvent, last: string | null): boolean {
  return last != null && ms(event.checked_at) === ms(last)
}

const DAY_MS = 24 * 60 * 60 * 1000

/** When a check ran, with the time of day: "Today, 10:00 AM", "Yesterday, 9:30 AM", "Dec 1, 8:00 AM".
 * Local time; `now` and `locale` are injectable for tests. */
export function checkTime(iso: string, now: Date = new Date(), locale?: string): string {
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return ''
  const time = when.toLocaleTimeString(locale, { hour: 'numeric', minute: '2-digit' })
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((day(now) - day(when)) / DAY_MS)
  if (days <= 0) return `Today, ${time}`
  if (days === 1) return `Yesterday, ${time}`
  const sameYear = when.getFullYear() === now.getFullYear()
  const date = when.toLocaleDateString(locale, {
    month: 'short',
    day: 'numeric',
    ...(sameYear ? {} : { year: 'numeric' }),
  })
  return `${date}, ${time}`
}

// --------------------------------------------------------------------------- summary and page state

export type PageState = 'not_started' | 'baseline' | 'no_changes' | 'new_alerts' | 'not_compared'

export type Overview = {
  state: PageState
  /** Distinct hubs in the rules' current rankings (the last good check); null before any good check. */
  monitoredHubs: number | null
  rules: number
  lastCheckedAt: string | null
  /** Alerts of the latest check. */
  newAlerts: AlertEvent[]
  /** Rules whose latest check could not compare (a source failed): last good data kept, no alert. */
  notCompared: AlertRuleStatus[]
  /** Rules that could not be evaluated at all. */
  failed: AlertRuleStatus[]
  /** Rules whose current ranking has hubs with partial weather coverage. */
  partial: AlertRuleStatus[]
}

export function overview(view: Pick<AlertsView, 'rules' | 'events'>): Overview {
  const rules = view.rules
  const last = lastCheckedAt(rules)
  const events = view.events ?? []
  const newAlerts = events.filter((e) => isFromLastCheck(e, last))
  const hubIds = new Set(rules.flatMap((r) => (r.hubs ?? []).map((h) => h.hub_id)))
  const atLast = rules.filter((r) => last != null && ms(r.last_checked_at) === ms(last))
  const notCompared = rules.filter((r) => r.last_status === 'incomplete')
  const failed = rules.filter((r) => r.last_status === 'error')
  const partial = rules.filter((r) => partialCoverage(r.hubs ?? []).length > 0)
  const compared = atLast.filter((r) => r.last_status === 'ok' || r.last_status === 'baseline')
  let state: PageState
  if (last == null) state = 'not_started'
  else if (newAlerts.length > 0) state = 'new_alerts'
  else if (compared.length === 0) state = 'not_compared'
  else if (compared.every((r) => r.last_status === 'baseline')) state = 'baseline'
  else state = 'no_changes'
  return {
    state,
    monitoredHubs: hubIds.size > 0 ? hubIds.size : null,
    rules: rules.length,
    lastCheckedAt: last,
    newAlerts,
    notCompared,
    failed,
    partial,
  }
}

export type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger'

export type Banner = { tone: Tone; title: string; text: string }

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** Whether monitoring runs, in one word, with the scope it covers. */
export function monitoringStatus(o: Overview): { label: string; tone: Tone; text: string } {
  const scope = [
    plural(o.rules, 'rule'),
    o.monitoredHubs != null ? plural(o.monitoredHubs, 'hub') : null,
  ]
    .filter(Boolean)
    .join(', ')
  if (o.state === 'not_started')
    return { label: 'Not started', tone: 'neutral', text: 'No check has run yet' }
  if (o.state === 'not_compared')
    return {
      label: 'Not compared',
      tone: 'warn',
      text: 'The last check could not load source data',
    }
  const problems = o.notCompared.length + o.failed.length
  if (problems > 0)
    return {
      label: 'Needs attention',
      tone: 'warn',
      text: `${problems} of ${plural(o.rules, 'rule')} not compared`,
    }
  return { label: 'Active', tone: 'ok', text: `Watching ${scope}` }
}

/** The headline of the page: what the latest check found, in plain words. */
export function headline(o: Overview): Banner {
  switch (o.state) {
    case 'not_started':
      return {
        tone: 'neutral',
        title: 'Monitoring has not started',
        text: 'Press Check now to record the current values. Changes appear from the next check on.',
      }
    case 'baseline':
      return {
        tone: 'accent',
        title: 'Monitoring started',
        text: 'The current values are the starting point. Changes will appear after the next check.',
      }
    case 'no_changes':
      return {
        tone: 'ok',
        title: 'No changes',
        text: 'Values and rankings match the previous check.',
      }
    case 'not_compared':
      return {
        tone: 'warn',
        title: 'Nothing could be compared',
        text: 'Source data could not be loaded. The last good data is kept and no alert was raised.',
      }
    case 'new_alerts': {
      const items = changeItems(o.newAlerts)
      const counts = new Map<string, number>()
      for (const item of items) {
        const word = itemWord(item)
        counts.set(word, (counts.get(word) ?? 0) + 1)
      }
      const parts = [...counts.entries()].map(([word, n]) => `${n} ${n === 1 ? word : `${word}s`}`)
      const alerts =
        o.newAlerts.length !== items.length ? ` (${plural(o.newAlerts.length, 'alert')})` : ''
      return {
        tone: 'accent',
        title: `${plural(items.length, 'change')} in the last check`,
        text: `${parts.join(' · ')}${alerts}`,
      }
    }
  }
}

/** Secondary notes under the headline: rules not compared or failed. Partial data is stated once, with
 * the rule's ranking (`coverageSummary`), not repeated here (D80). */
export function notes(o: Overview): Banner[] {
  const out: Banner[] = []
  if (o.state !== 'not_compared' && o.notCompared.length > 0) {
    out.push({
      tone: 'warn',
      title: `${plural(o.notCompared.length, 'rule')} not compared`,
      text: `${names(o.notCompared)}: source data could not be loaded. The last good data is kept and no alert was raised.`,
    })
  }
  if (o.failed.length > 0) {
    out.push({
      tone: 'danger',
      title: `${plural(o.failed.length, 'rule')} could not be checked`,
      text: `${names(o.failed)}. The reason is shown with the rule; its last good data is kept.`,
    })
  }
  return out
}

function names(rules: AlertRuleStatus[]): string {
  return rules.map((r) => r.rule.label).join('; ')
}

/** The check request itself failed (network or server): the page keeps the last good data it shows. */
export function checkFailed(message: string, last: string | null): Banner {
  return {
    tone: 'danger',
    title: 'The check failed',
    text: `${message} ${last ? 'The data below is from the last successful check.' : 'No data has been recorded yet.'}`,
  }
}

// --------------------------------------------------------------------------- one rule

export type RuleChip = { text: string; tone: Tone }

/** The rule's status in words. `alerts`: its alerts in the latest check. */
export function ruleChip(status: AlertRuleStatus, alerts: number): RuleChip {
  switch (status.last_status) {
    case 'baseline':
      return { text: 'Monitoring started', tone: 'accent' }
    case 'ok':
      return alerts > 0
        ? { text: plural(alerts, 'alert'), tone: 'accent' }
        : { text: 'No changes', tone: 'ok' }
    case 'incomplete':
      return { text: 'Not compared', tone: 'warn' }
    case 'error':
      return { text: 'Check failed', tone: 'danger' }
    default:
      return { text: 'Not started', tone: 'neutral' }
  }
}

const FAILURE_SUFFIX = ' Not compared; the last good snapshot is kept and no alert was raised.'

/** Plain explanation of a rule that was not compared or failed, and the backend's reason (without the
 * backend's own closing sentence, which the lead already says). */
export function ruleProblem(
  status: AlertRuleStatus,
): { lead: string; reason: string | null } | null {
  const reason = status.last_detail?.endsWith(FAILURE_SUFFIX)
    ? status.last_detail.slice(0, -FAILURE_SUFFIX.length)
    : (status.last_detail ?? null)
  const kept = status.hubs?.length
    ? 'The ranking shown is from the last successful check.'
    : 'No ranking has been recorded yet.'
  if (status.last_status === 'incomplete')
    return {
      lead: `Some source data could not be loaded, so this rule was not compared and no alert was raised. ${kept}`,
      reason,
    }
  if (status.last_status === 'error')
    return { lead: `This rule could not be checked. ${kept}`, reason }
  return null
}

/** Hubs of a ranking whose value covers only part of the period (weather: days with data < days). */
export function partialCoverage(hubs: AlertHubState[]): AlertHubState[] {
  return hubs.filter((h) => {
    const c = h.cell.coverage
    return c != null && c.valid_days < c.expected_days
  })
}

export type CoverageSummary = {
  /** "84 of 90 days available — 6 days missing", or "2 hubs have days missing". */
  text: string
  /** "Same for all 10 hubs.", "For 8 of 10 hubs; the others are marked in the ranking.", ... */
  scope: string
  /** Hubs whose coverage differs from the one stated: only these keep a coverage chip in the ranking. */
  marked: Set<string>
}

/** The coverage of a ranking, stated once (D80): the coverage most hubs share, when it is partial, and the
 * hubs that differ from it (marked in their row). Null when every hub has every day, or the metric has no
 * coverage (FEMA). Counts are copied; "days missing" is days in the period minus days with data. */
export function coverageSummary(hubs: AlertHubState[]): CoverageSummary | null {
  const withCoverage = hubs.filter((h) => h.cell.coverage != null)
  if (partialCoverage(withCoverage).length === 0) return null
  const key = (h: AlertHubState) =>
    `${h.cell.coverage?.valid_days}/${h.cell.coverage?.expected_days}`
  const counts = new Map<string, number>()
  for (const h of withCoverage) counts.set(key(h), (counts.get(key(h)) ?? 0) + 1)
  let common = key(withCoverage[0])
  for (const [k, n] of counts) if (n > (counts.get(common) ?? 0)) common = k
  const sharing = withCoverage.filter((h) => key(h) === common)
  const cov = sharing[0].cell.coverage!
  const all = withCoverage.length
  if (cov.valid_days >= cov.expected_days) {
    const partial = partialCoverage(withCoverage)
    return {
      text: `${plural(partial.length, 'hub')} ${partial.length === 1 ? 'has' : 'have'} days missing`,
      scope: `The other ${plural(all - partial.length, 'hub')} ${all - partial.length === 1 ? 'has' : 'have'} every day. Days with data are marked in the ranking.`,
      marked: new Set(partial.map((h) => h.hub_id)),
    }
  }
  const missing = cov.expected_days - cov.valid_days
  return {
    text: `${cov.valid_days} of ${cov.expected_days} days available — ${plural(missing, 'day')} missing`,
    scope:
      sharing.length === all
        ? `Same for all ${plural(all, 'hub')}.`
        : `For ${sharing.length} of ${all} hubs; the others are marked in the ranking.`,
    marked: new Set(withCoverage.filter((h) => key(h) !== common).map((h) => h.hub_id)),
  }
}

/** Why days are missing and how they are treated (D10): short, under the coverage line. */
export const COVERAGE_RULE = 'Missing days are left out, never counted as 0.'
export const COVERAGE_WHY = 'ERA5 weather history is published about 5 days late.'

export type RankingRow = {
  hub: AlertHubState
  /** Bar width 0..1 relative to the largest value in the ranking (`display.barWidths`); null for no value. */
  bar: number | null
  /** Another hub shares this rank (competition ranks from the engine: the rank is copied, never renumbered). */
  tied: boolean
  /** Show this hub's own coverage chip (its coverage differs from the one stated above the ranking). */
  coverage: boolean
}

export function rankingRows(hubs: AlertHubState[], coverage: CoverageSummary | null): RankingRow[] {
  const bars = barWidths(hubs.map((h) => h.cell))
  const ranks = new Map<number, number>()
  for (const h of hubs) if (h.rank != null) ranks.set(h.rank, (ranks.get(h.rank) ?? 0) + 1)
  return hubs.map((hub, i) => ({
    hub,
    bar: bars[i],
    tied: hub.rank != null && (ranks.get(hub.rank) ?? 0) > 1,
    coverage: coverage == null || coverage.marked.has(hub.hub_id),
  }))
}

// --------------------------------------------------------------------------- one change

/** What kind of change an alert is, for a business reader. */
export type ChangeKind = 'risk' | 'data' | 'ranking' | 'network' | 'hub'

export const KIND_ORDER: ChangeKind[] = ['risk', 'ranking', 'data', 'network', 'hub']

export const KIND_HINT: Record<ChangeKind, string> = {
  risk: "The hub's own value changed",
  data: 'The data behind the value changed (missing data or days with data), not the risk',
  ranking: "The rank moved while this hub's own value did not change",
  network: 'Hubs were added to or removed from monitoring; values did not change',
  hub: 'The hub was renamed, moved or restored',
}

export function changeKind(event: AlertEvent): ChangeKind {
  const c = event.changes
  if (c.includes('value')) return 'risk'
  if (c.includes('status') || c.includes('coverage')) return 'data'
  if (c.includes('joined') || c.includes('left')) return 'network'
  if (c.includes('rank')) return networkOnly(event) ? 'network' : 'ranking'
  return 'hub'
}

/** A rank moved only by hubs added above it or removed from above it (D82). An event stored before D82 counts
 * only after `attribute` verified it (`hubs_crossed` set). */
function networkOnly(event: AlertEvent): boolean {
  return event.rank_cause === 'hub_set' && event.hubs_crossed != null
}

/** A value change is a risk change for physical asset risk (FEMA) and an exposure change for disruption
 * exposure (weather): the two dimensions are never merged (D8). */
export function kindLabel(kind: ChangeKind, metric?: Pick<AlertMetricView, 'dimension'>): string {
  switch (kind) {
    case 'risk':
      return metric?.dimension === 'disruption_exposure' ? 'Exposure change' : 'Risk change'
    case 'data':
      return 'Data change'
    case 'ranking':
      return 'Ranking change'
    case 'network':
      return 'Network change'
    case 'hub':
      return 'Hub updated'
  }
}

/** Risk changes first, then ranking, data, network and hub updates; within a kind, the checker's order. */
export function byKind(events: AlertEvent[]): AlertEvent[] {
  return events
    .map((e, i) => ({ e, i, k: KIND_ORDER.indexOf(changeKind(e)) }))
    .sort((a, b) => a.k - b.k || a.i - b.i)
    .map((x) => x.e)
}

/** 1 -> "1st", 2 -> "2nd", 11 -> "11th", 23 -> "23rd". */
export function ordinal(n: number): string {
  const tens = n % 100
  const suffix =
    tens >= 11 && tens <= 13
      ? 'th'
      : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10]
  return `${n}${suffix ?? 'th'}`
}

/** "3rd of 9", or "not ranked". */
export function rankPlace(state: AlertHubState | null | undefined): string {
  if (!state) return '—'
  return state.rank != null ? `${ordinal(state.rank)} of ${state.ranked_of}` : 'not ranked'
}

function rankWord(state: AlertHubState | null | undefined): string {
  return state?.rank != null ? ordinal(state.rank) : 'not ranked'
}

function joinNames(list: string[]): string {
  if (list.length <= 1) return list.join('')
  return `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`
}

const was = (list: string[]) => (list.length === 1 ? 'was' : 'were')

/** "Denver, CO", "A and B", "A, B, C and 2 other hubs": at most three names. */
function someNames(list: string[]): string {
  if (list.length <= 3) return joinNames(list)
  const rest = list.length - 3
  return `${list.slice(0, 3).join(', ')} and ${rest} other ${rest === 1 ? 'hub' : 'hubs'}`
}

/** Why a rank moved, from the hubs that moved it (D82), in the direction it moved: "Chico, CA was added
 * above it", "Minneapolis, MN, ranked above it, was removed", "Denver, CO now ranks above it", "Denver, CO
 * no longer ranks above it"; "other hubs' values changed" when the crossing hubs are not named. */
function rankReason(event: AlertEvent, down: boolean): string {
  const network = down ? (event.hubs_joined ?? []) : (event.hubs_left ?? [])
  const crossed = event.hubs_crossed ?? []
  const parts: string[] = []
  if (network.length)
    parts.push(
      down
        ? `${someNames(network)} ${was(network)} added above it`
        : `${someNames(network)}, ranked above it, ${was(network)} removed`,
    )
  if (event.rank_cause !== 'hub_set') {
    const one = crossed.length === 1
    if (!crossed.length) parts.push("other hubs' values changed")
    else if (down) parts.push(`${someNames(crossed)} now ${one ? 'ranks' : 'rank'} above it`)
    else parts.push(`${someNames(crossed)} no longer ${one ? 'ranks' : 'rank'} above it`)
  }
  return parts.join(' and ')
}
/** "Memphis, TN was added and Minneapolis, MN was removed" */
function networkCause(added: string[], removed: string[]): string {
  const parts: string[] = []
  if (added.length) parts.push(`${joinNames(added)} ${was(added)} added`)
  if (removed.length) parts.push(`${joinNames(removed)} ${was(removed)} removed`)
  return parts.length ? parts.join(' and ') : 'hubs were added or removed'
}

export function spec(metric: AlertMetricView): NumberSpec {
  const { decimals, significant_digits, min_decimals, display_floor } = metric // D79 display rule
  return { decimals, significant_digits, min_decimals, display_floor }
}

const LOSS_UNIT = '$ per $1M/yr' // D79

function numeric(state: AlertHubState | null | undefined): number | null {
  const cell = state?.cell
  if (cell?.status === 'zero') return 0
  return cell?.status === 'value' && cell.value != null ? cell.value : null
}

function dollars(text: string): string {
  return text.startsWith('<') ? `<$${text.slice(1)}` : `$${text}`
}

/** One value with its unit, as the shared formatter shows it: "7 days", "$1,895 per $1M", "Insufficient
 * data" (a status, never a number). */
export function valueText(
  state: AlertHubState | null | undefined,
  metric: AlertMetricView,
): string {
  const text = formatCell(state?.cell, spec(metric))
  if (numeric(state) == null) return text
  if (metric.unit === LOSS_UNIT) return `${dollars(text)} per $1M`
  return `${text} ${unitFor(state, metric)}`
}

/** The unit after one displayed value: "1 day", "7 days" (a day count), otherwise the metric's unit. */
export function unitFor(state: AlertHubState | null | undefined, metric: AlertMetricView): string {
  return metric.unit === 'days' && formatCell(state?.cell, spec(metric)) === '1'
    ? 'day'
    : metric.unit
}

/** "from 6 to 7" (unit in the name: "Freezing days"), "from $1,895 to $2,150 per $1M of building value",
 * "from 4.2 to 5.0 °C". */
function fromTo(prev: AlertHubState, cur: AlertHubState, metric: AlertMetricView): string {
  const s = spec(metric)
  const a = formatCell(prev.cell, s)
  const b = formatCell(cur.cell, s)
  if (metric.unit === LOSS_UNIT)
    return `from ${dollars(a)} to ${dollars(b)} per $1M of building value`
  const inName = metricLabel(metric).toLowerCase().endsWith(metric.unit.toLowerCase())
  return inName ? `from ${a} to ${b}` : `from ${a} to ${b} ${metric.unit}`
}

/** What one counted day means, for count metrics whose value is a number of days. */
const DAY_MEANING: Record<string, string> = {
  freezing_days: 'with a modelled minimum below 0 °C',
}

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine']

/** "(one more day with a modelled minimum below 0 °C)": the difference of the two displayed whole
 * numbers of a day-count metric; nothing for any other metric. */
function dayDifference(prev: AlertHubState, cur: AlertHubState, metric: AlertMetricView): string {
  if (metric.unit !== 'days') return ''
  const s = spec(metric)
  const [a, b] = [formatCell(prev.cell, s), formatCell(cur.cell, s)].map((t) =>
    /^\d+$/.test(t) ? Number(t) : null,
  )
  if (a == null || b == null || a === b) return ''
  const n = Math.abs(b - a)
  const meaning = DAY_MEANING[metric.metric_id]
  return ` (${WORDS[n] ?? n} ${b > a ? 'more' : 'fewer'} ${n === 1 ? 'day' : 'days'}${meaning ? ` ${meaning}` : ''})`
}

/** " in the last 90 days" for a rolling rule (`last_n_days`, n copied from the rule). */
function periodPhrase(rule: AlertRuleStatus['rule'] | undefined): string {
  const period = rule?.metric.period
  return period?.relative === 'last_n_days' && period.n ? ` in the last ${period.n} days` : ''
}

function revisionText(event: AlertEvent): string {
  const { previous: prev, current: cur } = event
  return prev && cur ? `(revision ${prev.revision} to ${cur.revision})` : ''
}

/** One or two short sentences: what happened and why, from the stored snapshots only. `rule` (optional)
 * lets a rolling rule say "in the last 90 days". */
export function explain(event: AlertEvent, rule?: AlertRuleStatus['rule']): string {
  const prev = event.previous ?? null
  const cur = event.current ?? null
  const metric = event.metric
  const c = event.changes
  const name = metricLabel(metric)
  if (c.includes('joined'))
    return `Added to monitoring${cur?.rank != null ? `, ranked ${rankPlace(cur)}` : ''}.`
  if (c.includes('left'))
    return `Removed from monitoring (archived or no longer listed)${prev?.rank != null ? `; it was ranked ${rankPlace(prev)}` : ''}.`
  if (!prev || !cur) return 'Changed since the previous check.'
  const revised = c.includes('revision')
  const unchanged = `Its own value did not change (${valueText(cur, metric)}).`
  if (c.includes('value')) {
    const a = numeric(prev)
    const b = numeric(cur)
    const verb = a != null && b != null ? (b > a ? 'rose' : 'fell') : 'changed'
    const cause = revised
      ? ` after the hub was renamed, moved or restored ${revisionText(event)}`
      : periodPhrase(rule)
    const rank = c.includes('rank')
      ? ` Its rank moved from ${rankWord(prev)} to ${rankWord(cur)}.`
      : ''
    return `${name} ${verb} ${fromTo(prev, cur, metric)}${cause}${dayDifference(prev, cur, metric)}.${rank}`
  }
  const parts: string[] = []
  if (c.includes('status')) {
    parts.push(
      `${name} changed from ${valueText(prev, metric)} to ${valueText(cur, metric)}. Missing data is never counted as 0.`,
    )
  } else if (c.includes('coverage')) {
    const pc = prev.cell.coverage
    const cc = cur.cell.coverage
    const own =
      pc?.valid_days !== cc?.valid_days ||
      pc?.expected_days !== cc?.expected_days ||
      prev.comparable !== cur.comparable
    if (own && pc && cc)
      parts.push(
        `Days with data changed from ${pc.valid_days} of ${pc.expected_days} to ${cc.valid_days} of ${cc.expected_days}: a change in data coverage, not in risk.`,
      )
    else if (own)
      parts.push('The number of days with data changed: a change in data coverage, not in risk.')
    else
      parts.push(
        "Another hub's data coverage changed which hubs can be ranked: not a change in risk.",
      )
  } else if (c.includes('rank')) {
    const moved = `Moved from ${rankWord(prev)} to ${rankWord(cur)}`
    const verified =
      event.rank_cause === 'other_hubs' || (event.rank_cause != null && event.hubs_crossed != null)
    if (verified && prev.rank != null && cur.rank != null && prev.rank !== cur.rank)
      parts.push(`${moved} because ${rankReason(event, cur.rank > prev.rank)}. ${unchanged}`)
    // stored before D78, or a D78 cause `attribute` could not verify: no claim about why
    else parts.push(`${moved}. ${unchanged}`)
  } else if (revised) {
    return `The hub was renamed, moved or restored ${revisionText(event)}. Its value did not change (${valueText(cur, metric)}).`
  }
  if (revised) parts.push(`The hub was renamed, moved or restored ${revisionText(event)}.`)
  return parts.join(' ')
}

/** Whether the change's figure is a value (before -> after) or only a rank. */
export function showsValue(event: AlertEvent): boolean {
  return event.changes.some((c) => ['value', 'status', 'coverage', 'joined', 'left'].includes(c))
}

export function showsRank(event: AlertEvent): boolean {
  return event.changes.some((c) => ['rank', 'coverage'].includes(c))
}

// --------------------------------------------------------------------------- grouping one check

const UNVERIFIED = { rank_cause: null, hubs_joined: [], hubs_left: [], hubs_crossed: null }

/** [D82] The alerts of ONE check with every rank cause stated only as far as the snapshots support it.
 * Alerts derived since D82 (`hubs_crossed` set) and alerts without a hub-set cause pass unchanged. An alert
 * stored before D82 with `hub_set` or `mixed` may name every hub added or removed in the check, even one
 * that ranks below it; it is checked against the same check's `joined` / `left` alerts of its rule (they
 * carry the added hub's new rank and the removed hub's old rank): only hubs added above it (a drop) or
 * removed from above it (a rise) stay named. A `mixed` alert with none left is `other_hubs` (with no hub
 * added above it, only other hubs could have moved it); the hubs that crossed it are not known, so they are
 * not named (`hubs_crossed: []`). When a named hub's own alert is not in the list, nothing is claimed. */
export function attribute(events: AlertEvent[]): AlertEvent[] {
  return events.map((e) => {
    if (e.hubs_crossed != null || (e.rank_cause !== 'hub_set' && e.rank_cause !== 'mixed')) return e
    const before = e.previous?.rank
    const now = e.current?.rank
    if (before == null || now == null || before === now) return { ...e, ...UNVERIFIED }
    const down = now > before
    const named = down ? (e.hubs_joined ?? []) : (e.hubs_left ?? [])
    const moved: string[] = []
    for (const name of named) {
      const own = events.find(
        (o) =>
          o.rule_id === e.rule_id &&
          o.hub_name === name &&
          o.changes.includes(down ? 'joined' : 'left'),
      )
      if (!own) return { ...e, ...UNVERIFIED } // cannot verify: no claim
      const rank = down ? own.current?.rank : own.previous?.rank
      if (rank != null && rank < (down ? now : before)) moved.push(name) // strictly above it
    }
    const cause =
      e.rank_cause === 'mixed'
        ? moved.length
          ? 'mixed'
          : 'other_hubs'
        : moved.length
          ? 'hub_set'
          : null
    if (cause == null) return { ...e, ...UNVERIFIED }
    return {
      ...e,
      rank_cause: cause,
      hubs_joined: down ? moved : [],
      hubs_left: down ? [] : moved,
      hubs_crossed: [],
    }
  })
}

export type NetworkGroup = {
  /** Hubs added and removed in this check (names, first appearance order). */
  added: string[]
  removed: string[]
  /** "Chico, CA was added to monitoring" */
  title: string
  /** "2 rules · 3 other hubs moved down one place" */
  summary: string
  /** The group's alerts per rule, in the checker's order: nothing is dropped. */
  byRule: { ruleId: string; ruleLabel: string; events: AlertEvent[] }[]
  events: AlertEvent[]
}

export type ChangeItem =
  | { type: 'event'; kind: Exclude<ChangeKind, 'network'>; event: AlertEvent }
  | { type: 'network'; kind: 'network'; group: NetworkGroup }

function unique(list: string[]): string[] {
  return [...new Set(list)]
}

function places(n: number): string {
  return n === 1 ? 'one place' : `${n} places`
}

/** One network event from every alert of one check caused by hubs being added or removed: the added or
 * removed hubs themselves, and the hubs whose rank moved only because of them (`rank_cause: hub_set`, D82:
 * a hub added above it or removed from above it). */
export function networkGroup(events: AlertEvent[]): NetworkGroup {
  const added = unique([
    ...events.filter((e) => e.changes.includes('joined')).map((e) => e.hub_name),
    ...events.flatMap((e) => e.hubs_joined ?? []),
  ])
  const removed = unique([
    ...events.filter((e) => e.changes.includes('left')).map((e) => e.hub_name),
    ...events.flatMap((e) => e.hubs_left ?? []),
  ])
  let title: string
  if (added.length && removed.length) title = networkCause(added, removed)
  else if (added.length) title = `${joinNames(added)} ${was(added)} added to monitoring`
  else if (removed.length) title = `${joinNames(removed)} ${was(removed)} removed from monitoring`
  else title = 'Hubs were added or removed'

  const byRule: NetworkGroup['byRule'] = []
  for (const e of events) {
    let rule = byRule.find((r) => r.ruleId === e.rule_id)
    if (!rule) byRule.push((rule = { ruleId: e.rule_id, ruleLabel: e.rule_label, events: [] }))
    rule.events.push(e)
  }
  const moves = events.filter(
    (e) =>
      !e.changes.includes('joined') && !e.changes.includes('left') && e.changes.includes('rank'),
  )
  const parts = [plural(byRule.length, 'rule')]
  const movedHubs = new Set(moves.map((e) => e.hub_id)).size
  if (movedHubs > 0) {
    // places moved, from the two displayed ranks of each alert
    const steps = new Set(
      moves.map((e) =>
        e.previous?.rank != null && e.current?.rank != null
          ? e.current.rank - e.previous.rank
          : null,
      ),
    )
    const [step] = [...steps]
    const how =
      steps.size === 1 && step != null && step !== 0
        ? `moved ${step > 0 ? 'down' : 'up'} ${places(Math.abs(step))}`
        : 'changed rank'
    parts.push(`${movedHubs} other ${movedHubs === 1 ? 'hub' : 'hubs'} ${how}`)
  }
  return { added, removed, title, summary: parts.join(' · '), byRule, events }
}

/** One line for an alert inside a network event (the event's title already says which hubs joined or
 * left, so the line does not repeat it). */
export function groupLine(event: AlertEvent): string {
  const prev = event.previous ?? null
  const cur = event.current ?? null
  if (event.changes.includes('joined'))
    return cur?.rank != null ? `Added, ranked ${rankPlace(cur)}` : 'Added, not ranked'
  if (event.changes.includes('left'))
    return prev?.rank != null ? `Removed, was ranked ${rankPlace(prev)}` : 'Removed'
  return `Moved from ${rankWord(prev)} to ${rankPlace(cur)}; its value did not change`
}

/** The alerts of ONE check as the items a reader sees: every network alert in one network event, every
 * other alert on its own; risk changes first, then ranking, data, network and hub updates. */
export function changeItems(events: AlertEvent[]): ChangeItem[] {
  const sorted = byKind(attribute(events))
  const network = sorted.filter((e) => changeKind(e) === 'network')
  const items: ChangeItem[] = []
  let grouped = false
  for (const event of sorted) {
    const kind = changeKind(event)
    if (kind !== 'network') items.push({ type: 'event', kind, event })
    else if (!grouped) {
      items.push({ type: 'network', kind: 'network', group: networkGroup(network) })
      grouped = true
    }
  }
  return items
}

/** How the headline counts an item: "exposure change", "ranking change", "network change", ... */
function itemWord(item: ChangeItem): string {
  if (item.type === 'network') return 'network change'
  return kindLabel(item.kind, item.event.metric).toLowerCase().replace('hub updated', 'hub update')
}

export type SectionId = 'risk' | 'ranking' | 'data' | 'network'

export const SECTION_TITLE: Record<SectionId, string> = {
  risk: 'Risk and exposure',
  ranking: 'Rankings',
  data: 'Data coverage',
  network: 'Network activity',
}

const SECTION_OF: Record<ChangeKind, SectionId> = {
  risk: 'risk',
  ranking: 'ranking',
  data: 'data',
  network: 'network',
  hub: 'network',
}

/** The items of one check in separate sections: actual risk and exposure changes, ranking changes, data
 * coverage changes, and network activity (hubs added, removed or updated). Empty sections are left out. */
export function changeSections(events: AlertEvent[]): { id: SectionId; items: ChangeItem[] }[] {
  const items = changeItems(events)
  return (['risk', 'ranking', 'data', 'network'] as SectionId[])
    .map((id) => ({ id, items: items.filter((i) => SECTION_OF[i.kind] === id) }))
    .filter((s) => s.items.length > 0)
}

/** Events split by check (newest first, as the API returns them); each check's events keep their order. */
export function byCheck(events: AlertEvent[]): { checkedAt: string; events: AlertEvent[] }[] {
  const out: { checkedAt: string; events: AlertEvent[] }[] = []
  for (const e of events) {
    const last = out[out.length - 1]
    if (last && ms(last.checkedAt) === ms(e.checked_at)) last.events.push(e)
    else out.push({ checkedAt: e.checked_at, events: [e] })
  }
  return out
}
