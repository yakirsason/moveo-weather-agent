// Alerts view logic (M12f, D78): one test per page state, the summary counts, the kind and wording of each
// change (risk vs ranking vs network), and the partial-data note. Pure functions, no rendering.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type {
  AlertEvent,
  AlertHubState,
  AlertMetricView,
  AlertRuleStatus,
  AlertsView,
} from '../api/client.ts'
import {
  byKind,
  changeKind,
  checkFailed,
  coverageNote,
  explain,
  headline,
  MONITORING_MODE,
  notes,
  ordinal,
  overview,
  ruleChip,
  ruleProblem,
} from '../alerts.ts'

const T1 = '2026-12-03T09:00:00.123Z'
const T2 = '2026-12-03T10:00:00.456Z'
const T2_MICRO = '2026-12-03T10:00:00.456789Z' // events carry microseconds; the rule stamp milliseconds

const INDEX: AlertMetricView = {
  metric_id: 'aggregate_building_loss_rate',
  label: 'Building-loss index',
  unit: '%/yr',
  dimension: 'physical_asset_risk',
  decimals: 4,
  significant_digits: 3,
}

function hub(id: string, rank: number | null, of = 8, extra: Partial<AlertHubState> = {}): AlertHubState {
  return {
    hub_id: id,
    hub_name: `${id[0].toUpperCase()}${id.slice(1)}`,
    revision: 1,
    cell: { status: 'value', value: 0.05 },
    display: '0.0500',
    rank,
    ranked_of: of,
    comparable: true,
    ...extra,
  }
}

const HUBS = ['houston', 'miami', 'denver'].map((h, i) => hub(h, i + 1, 3))

function rule(id: string, extra: Partial<AlertRuleStatus> = {}): AlertRuleStatus {
  return {
    rule: {
      id,
      label: id === 'index' ? 'Building-loss index' : 'Freezing days',
      metric: { metric_id: 'aggregate_building_loss_rate' },
      order: 'desc',
      conditions: ['value', 'rank', 'status', 'revision'],
    },
    ...extra,
  } as AlertRuleStatus
}

function event(extra: Partial<AlertEvent>): AlertEvent {
  return {
    id: Math.random().toString(36).slice(2),
    rule_id: 'index',
    rule_label: 'Building-loss index',
    checked_at: T2_MICRO,
    hub_id: 'denver',
    hub_name: 'Denver, CO',
    changes: ['rank'],
    previous: hub('denver', 3, 8),
    current: hub('denver', 4, 9),
    metric: INDEX,
    message: 'Denver, CO: rank #3 of 8 -> #4 of 9.',
    ...extra,
  }
}

const view = (rules: AlertRuleStatus[], events: AlertEvent[] = []): AlertsView => ({ rules, events })

// --------------------------------------------------------------------------- page states

test('not started: no rule has been checked', () => {
  const o = overview(view([rule('index'), rule('freeze')]))
  assert.equal(o.state, 'not_started')
  assert.equal(o.monitoredHubs, null)
  assert.equal(o.lastCheckedAt, null)
  assert.equal(o.rules, 2)
  assert.equal(headline(o).title, 'Monitoring has not started')
  assert.deepEqual(notes(o), [])
})

test('initial baseline: the first check says monitoring started, no alert', () => {
  const o = overview(
    view([
      rule('index', { last_checked_at: T1, last_status: 'baseline', hubs: HUBS }),
      rule('freeze', { last_checked_at: T1, last_status: 'baseline', hubs: HUBS }),
    ]),
  )
  assert.equal(o.state, 'baseline')
  assert.equal(o.monitoredHubs, 3) // distinct hubs across the rules, not 6
  assert.equal(o.newAlerts.length, 0)
  const h = headline(o)
  assert.equal(h.title, 'Monitoring started')
  assert.match(h.text, /Changes will appear after the next check/)
  assert.equal(ruleChip(rule('index', { last_status: 'baseline' }), 0).text, 'Monitoring started')
})

test('no changes: compared with the previous check, nothing moved', () => {
  const o = overview(
    view(
      [rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS })],
      [event({ checked_at: T1 })], // an older check's alert is history, not new
    ),
  )
  assert.equal(o.state, 'no_changes')
  assert.equal(o.newAlerts.length, 0)
  assert.equal(headline(o).title, 'No changes')
  assert.equal(headline(o).tone, 'ok')
  assert.deepEqual(ruleChip(rule('index', { last_status: 'ok' }), 0), {
    text: 'No changes',
    tone: 'ok',
  })
})

test('new alerts: counted from the latest check, by kind', () => {
  const risk = event({ hub_id: 'miami', changes: ['value'] })
  const network = event({ rank_cause: 'hub_set', hubs_joined: ['Memphis, TN'] })
  const joined = event({ hub_id: 'memphis', changes: ['joined'], previous: null })
  const old = event({ checked_at: T1 })
  const o = overview(
    view([rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS })], [
      network,
      risk,
      joined,
      old,
    ]),
  )
  assert.equal(o.state, 'new_alerts')
  assert.equal(o.lastCheckedAt, T2)
  assert.deepEqual(
    o.newAlerts.map((e) => e.id),
    [network.id, risk.id, joined.id],
  ) // microsecond event stamps match the millisecond rule stamp
  const h = headline(o)
  assert.equal(h.title, '3 changes in the last check')
  assert.equal(h.text, '1 risk change · 2 network changes')
  assert.equal(ruleChip(rule('index', { last_status: 'ok' }), 3).text, '3 changes')
  assert.deepEqual(
    byKind(o.newAlerts).map((e) => e.id),
    [risk.id, network.id, joined.id],
  ) // risk changes first, then the checker's order
})

test('incomplete data: a rule that was not compared keeps its last good data and raises nothing', () => {
  const detail =
    'FEMA National Risk Index did not respond for Houston, TX. Not compared; the last good snapshot is kept and no alert was raised.'
  const failedRule = rule('freeze', {
    last_checked_at: T2,
    last_status: 'incomplete',
    last_detail: detail,
    last_good_at: T1,
    hubs: HUBS,
  })
  const o = overview(
    view([rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS }), failedRule]),
  )
  assert.equal(o.state, 'no_changes') // the other rule was compared
  const [note] = notes(o)
  assert.equal(note.tone, 'warn')
  assert.equal(note.title, '1 rule not compared')
  assert.match(note.text, /last good data is kept and no alert was raised/)
  assert.equal(ruleChip(failedRule, 0).text, 'Not compared')
  const problem = ruleProblem(failedRule)
  assert.match(problem?.lead ?? '', /not compared and no alert was raised/)
  assert.equal(problem?.reason, 'FEMA National Risk Index did not respond for Houston, TX.')

  const only = overview(view([failedRule]))
  assert.equal(only.state, 'not_compared')
  assert.equal(headline(only).title, 'Nothing could be compared')
  assert.deepEqual(notes(only), []) // the headline already says it
})

test('incomplete data: partial weather coverage stays visible, in plain words, never as 0', () => {
  const partial = (id: string) =>
    hub(id, 1, 3, { cell: { status: 'value', value: 12, coverage: { valid_days: 83, expected_days: 90 } } })
  const hubs = [partial('houston'), partial('miami'), partial('denver')]
  const o = overview(view([rule('freeze', { last_checked_at: T2, last_status: 'ok', hubs })]))
  const note = notes(o).find((n) => n.title === 'Partial data')
  assert.ok(note)
  assert.match(note.text, /never counted as 0/)
  const text = coverageNote(hubs)
  assert.match(text ?? '', /^All 3 hubs have data for 83 of 90 days\./)
  assert.match(text ?? '', /published about 5 days late/)
  assert.equal(coverageNote(HUBS), null) // full coverage: no note
  const mixed = [partial('houston'), hub('miami', 2, 3, { cell: { status: 'value', value: 1, coverage: { valid_days: 80, expected_days: 90 } } }), HUBS[2]]
  assert.match(coverageNote(mixed) ?? '', /^2 hubs have data for only part of the period/)
})

test('error: a rule that could not be evaluated, and a check request that failed', () => {
  const broken = rule('freeze', {
    last_checked_at: T2,
    last_status: 'error',
    last_detail: 'Too many hubs (60); the maximum per result is 50.',
  })
  const o = overview(view([rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS }), broken]))
  const note = notes(o).find((n) => n.tone === 'danger')
  assert.equal(note?.title, '1 rule could not be checked')
  assert.deepEqual(ruleChip(broken, 0), { text: 'Check failed', tone: 'danger' })
  assert.equal(ruleProblem(broken)?.reason, 'Too many hubs (60); the maximum per result is 50.')
  assert.match(ruleProblem(broken)?.lead ?? '', /No ranking has been recorded yet/)

  const failed = checkFailed('Server error (500).', T2)
  assert.equal(failed.tone, 'danger')
  assert.match(failed.text, /The data below is from the last successful check/)
  assert.match(checkFailed('Offline.', null).text, /No data has been recorded yet/)
})

// --------------------------------------------------------------------------- risk vs ranking vs network

test('a value change is a risk change; its explanation names the rank move and the revision', () => {
  const moved = event({
    changes: ['revision', 'value', 'rank'],
    previous: hub('denver', 3, 9),
    current: { ...hub('denver', 2, 9), revision: 2 },
  })
  assert.equal(changeKind(moved), 'risk')
  assert.equal(
    explain(moved),
    'The value changed and the rank moved from 3rd to 2nd after the hub was renamed, moved or restored (revision 1 to 2).',
  )
})

test('a rank moved by a hub being added is a network change, not a risk change', () => {
  const e = event({ rank_cause: 'hub_set', hubs_joined: ['Memphis, TN'] })
  assert.equal(changeKind(e), 'network')
  assert.equal(
    explain(e),
    'Rank moved from 3rd to 4th because Memphis, TN was added. Its value did not change.',
  )
  const left = event({
    rank_cause: 'hub_set',
    hubs_left: ['Minneapolis, MN'],
    previous: hub('detroit', 8, 8),
    current: hub('detroit', 7, 7),
  })
  assert.match(explain(left), /^Rank moved from 8th to 7th because Minneapolis, MN was removed\./)
})

test('a rank moved by other hubs values is a ranking change; mixed causes say both', () => {
  const other = event({ rank_cause: 'other_hubs' })
  assert.equal(changeKind(other), 'ranking')
  assert.match(explain(other), /because other hubs' values changed\. Its own value did not change\./)
  const mixed = event({ rank_cause: 'mixed', hubs_left: ['Minneapolis, MN'] })
  assert.equal(changeKind(mixed), 'ranking')
  assert.match(explain(mixed), /Minneapolis, MN was removed, and other hubs' values changed/)
  const legacy = event({}) // stored before D78: no cause, no claim about why
  assert.equal(changeKind(legacy), 'ranking')
  assert.equal(explain(legacy), 'Rank moved from 3rd to 4th. Its own value did not change.')
})

test('joined and left hubs are network changes; coverage and status are data changes', () => {
  const joined = event({ changes: ['joined'], previous: null, current: hub('memphis', 4, 9) })
  assert.equal(changeKind(joined), 'network')
  assert.equal(explain(joined), 'Added to monitoring, ranked 4th of 9.')
  const left = event({ changes: ['left'], current: null, previous: hub('memphis', 4, 9) })
  assert.equal(explain(left), 'Removed from monitoring (archived or no longer listed); it was ranked 4th of 9.')
  const coverage = event({
    changes: ['coverage'],
    previous: hub('denver', 3, 8, { cell: { status: 'value', value: 1, coverage: { valid_days: 83, expected_days: 90 } } }),
    current: hub('denver', 4, 8, { cell: { status: 'value', value: 1, coverage: { valid_days: 85, expected_days: 90 } } }),
  })
  assert.equal(changeKind(coverage), 'data')
  assert.match(explain(coverage), /a change in data coverage, not in risk/)
  const status = event({ changes: ['status'] })
  assert.equal(changeKind(status), 'data')
  assert.match(explain(status), /never counted as 0/)
  const revision = event({ changes: ['revision'], current: { ...hub('denver', 4, 9), revision: 2 } })
  assert.equal(changeKind(revision), 'hub')
  assert.equal(explain(revision), 'The hub was renamed, moved or restored (revision 1 to 2).')
  assert.equal(explain(event({ changes: ['value'] })), 'The value changed.')
})

test('ordinals and the monitoring mode', () => {
  assert.deepEqual(
    [1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 101].map(ordinal),
    ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '23rd', '101st'],
  )
  assert.equal(MONITORING_MODE.label, 'Manual checks') // no internal schedule exists (architecture §12)
  assert.match(MONITORING_MODE.text, /No automatic schedule/)
})
