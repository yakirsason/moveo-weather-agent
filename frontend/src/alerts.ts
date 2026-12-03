// Alerts view logic (M12f, D78): the page state, the summary counts, the kind of each change and its plain
// explanation. Pure functions over the alerts API (`GET /api/alerts`, `POST /api/alerts/check`), so every state
// has a unit test (src/test/alerts.test.ts) without rendering.
//
// Numbers: nothing is computed here beyond counting items the API returns. Values reach the screen only as the
// snapshot Cells through format.ts (CellText); ranks and coverage counts are copied as the engine stored them.
// A rank that moved while the hub's own value did not is explained with the backend's `rank_cause` (D78), so a
// network change (hubs added or removed) never reads as a change in risk.
import type {
  AlertEvent,
  AlertHubState,
  AlertRuleStatus,
  AlertsView,
} from './api/client'

/** The checks run only on request: the app has no internal timer (main.py: `POST /api/alerts/check` is the
 * "Check now" button and the inbound webhook for an external scheduler; architecture §12 "Not built: an
 * in-process timer"). The view states this; it never shows a schedule that does not exist. */
export const MONITORING_MODE = {
  label: 'Manual checks',
  text: 'Checks run when you press Check now. No automatic schedule is set up in this app; an external scheduler can trigger the same check.',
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
      const counts = kindCounts(o.newAlerts)
      return {
        tone: 'accent',
        title: `${plural(o.newAlerts.length, 'change')} in the last check`,
        text: KIND_ORDER.filter((k) => counts[k] > 0)
          .map((k) => `${counts[k]} ${(counts[k] === 1 ? KIND_ONE : KIND_MANY)[k]}`)
          .join(' · '),
      }
    }
  }
}

/** Secondary notes under the headline: rules not compared or failed, and partial data. */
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
  if (o.partial.length > 0) {
    out.push({
      tone: 'warn',
      title: 'Partial data',
      text: `${names(o.partial)}: some days have no data yet. Missing days are left out, never counted as 0; details are with the rule.`,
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

/** The rule's status in words. `changes`: its alerts in the latest check. */
export function ruleChip(status: AlertRuleStatus, changes: number): RuleChip {
  switch (status.last_status) {
    case 'baseline':
      return { text: 'Monitoring started', tone: 'accent' }
    case 'ok':
      return changes > 0
        ? { text: plural(changes, 'change'), tone: 'accent' }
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
export function ruleProblem(status: AlertRuleStatus): { lead: string; reason: string | null } | null {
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

/** The partial-data note of a rule, in plain words, with the counts as the engine stored them. */
export function coverageNote(hubs: AlertHubState[]): string | null {
  const partial = partialCoverage(hubs)
  if (partial.length === 0) return null
  const counts = new Set(
    partial.map((h) => `${h.cell.coverage?.valid_days}/${h.cell.coverage?.expected_days}`),
  )
  const who = partial.length === hubs.length ? `All ${hubs.length} hubs` : plural(partial.length, 'hub')
  const first = partial[0].cell.coverage
  const have = partial.length === 1 ? 'has' : 'have'
  const lead =
    counts.size === 1 && first
      ? `${who} ${have} data for ${first.valid_days} of ${first.expected_days} days.`
      : `${who} ${have} data for only part of the period (days with data are shown next to each value).`
  return `${lead} ERA5 weather history is published about 5 days late, or some days are missing; missing days are left out, never counted as 0.`
}

// --------------------------------------------------------------------------- one change

/** What kind of change an alert is, for a business reader. */
export type ChangeKind = 'risk' | 'data' | 'ranking' | 'network' | 'hub'

export const KIND_ORDER: ChangeKind[] = ['risk', 'data', 'ranking', 'network', 'hub']

export const KIND_LABEL: Record<ChangeKind, string> = {
  risk: 'Risk change',
  data: 'Data change',
  ranking: 'Ranking change',
  network: 'Network change',
  hub: 'Hub updated',
}

const KIND_ONE: Record<ChangeKind, string> = {
  risk: 'risk change',
  data: 'data change',
  ranking: 'ranking change',
  network: 'network change',
  hub: 'hub update',
}
const KIND_MANY: Record<ChangeKind, string> = {
  risk: 'risk changes',
  data: 'data changes',
  ranking: 'ranking changes',
  network: 'network changes',
  hub: 'hub updates',
}

export const KIND_HINT: Record<ChangeKind, string> = {
  risk: "The hub's own value changed",
  data: 'The data behind the value changed (missing data or days with data), not the risk',
  ranking: "The rank moved because other hubs' values changed; this hub's value did not",
  network: 'Hubs were added to or removed from monitoring; values did not change',
  hub: 'The hub was renamed, moved or restored',
}

export function changeKind(event: AlertEvent): ChangeKind {
  const c = event.changes
  if (c.includes('value')) return 'risk'
  if (c.includes('status') || c.includes('coverage')) return 'data'
  if (c.includes('joined') || c.includes('left')) return 'network'
  if (c.includes('rank')) return event.rank_cause === 'hub_set' ? 'network' : 'ranking'
  return 'hub'
}

export function kindCounts(events: AlertEvent[]): Record<ChangeKind, number> {
  const counts: Record<ChangeKind, number> = { risk: 0, data: 0, ranking: 0, network: 0, hub: 0 }
  for (const e of events) counts[changeKind(e)] += 1
  return counts
}

/** Risk changes first, then data, ranking, network and hub updates; within a kind, the checker's order. */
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
    tens >= 11 && tens <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10]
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

/** "because Memphis, TN was added and Minneapolis, MN was removed" */
function networkCause(event: AlertEvent): string {
  const joined = event.hubs_joined ?? []
  const left = event.hubs_left ?? []
  const parts: string[] = []
  if (joined.length) parts.push(`${joinNames(joined)} ${joined.length === 1 ? 'was' : 'were'} added`)
  if (left.length) parts.push(`${joinNames(left)} ${left.length === 1 ? 'was' : 'were'} removed`)
  return parts.length ? parts.join(' and ') : 'hubs were added or removed'
}

/** One or two short sentences: what happened and why, never a number the snapshots do not hold. */
export function explain(event: AlertEvent): string {
  const prev = event.previous ?? null
  const cur = event.current ?? null
  const c = event.changes
  if (c.includes('joined'))
    return `Added to monitoring${cur?.rank != null ? `, ranked ${rankPlace(cur)}` : ''}.`
  if (c.includes('left'))
    return `Removed from monitoring (archived or no longer listed)${prev?.rank != null ? `; it was ranked ${rankPlace(prev)}` : ''}.`
  const moved = prev && cur ? `from ${rankWord(prev)} to ${rankWord(cur)}` : ''
  const parts: string[] = []
  const revised = c.includes('revision') && prev && cur
  const revision = revised ? `(revision ${prev.revision} to ${cur.revision})` : ''
  if (c.includes('value')) {
    const what = c.includes('rank')
      ? `The value changed and the rank moved ${moved}`
      : 'The value changed'
    return revised
      ? `${what} after the hub was renamed, moved or restored ${revision}.`
      : `${what}.`
  } else if (c.includes('status')) {
    parts.push('The data status changed. Missing data is never counted as 0.')
  } else if (c.includes('coverage')) {
    const own =
      prev?.cell.coverage?.valid_days !== cur?.cell.coverage?.valid_days ||
      prev?.cell.coverage?.expected_days !== cur?.cell.coverage?.expected_days ||
      prev?.comparable !== cur?.comparable
    parts.push(
      own
        ? 'The number of days with data changed: a change in data coverage, not in risk.'
        : "Another hub's data coverage changed which hubs can be ranked: not a change in risk.",
    )
  } else if (c.includes('rank')) {
    switch (event.rank_cause) {
      case 'hub_set':
        parts.push(`Rank moved ${moved} because ${networkCause(event)}. Its value did not change.`)
        break
      case 'mixed':
        parts.push(
          `Rank moved ${moved}: ${networkCause(event)}, and other hubs' values changed. Its own value did not change.`,
        )
        break
      case 'other_hubs':
        parts.push(`Rank moved ${moved} because other hubs' values changed. Its own value did not change.`)
        break
      default:
        parts.push(`Rank moved ${moved}. Its own value did not change.`)
    }
  }
  if (revised) parts.push(`The hub was renamed, moved or restored ${revision}.`)
  return parts.join(' ')
}

/** Whether the change's figure is a value (before -> after) or only a rank. */
export function showsValue(event: AlertEvent): boolean {
  return event.changes.some((c) => ['value', 'status', 'coverage', 'joined', 'left'].includes(c))
}

export function showsRank(event: AlertEvent): boolean {
  return event.changes.some((c) => ['rank', 'coverage'].includes(c))
}
