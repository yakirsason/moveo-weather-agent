// Alerts view logic (M12f, D78; M12h, D80): one test per page state, the monitoring status, the kind and
// wording of each change (risk vs ranking vs network), one network event per hub addition or removal, the
// coverage stated once per ranking and the ranking bars. Pure functions, no rendering.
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
  attribute,
  byCheck,
  byKind,
  changeItems,
  changeKind,
  changeSections,
  checkFailed,
  checkTime,
  coverageSummary,
  explain,
  groupLine,
  headline,
  kindLabel,
  monitoringStatus,
  MONITORING_MODE,
  networkGroup,
  notes,
  ordinal,
  overview,
  rankingRows,
  ruleChip,
  ruleProblem,
  unitFor,
  valueText,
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

/** D79: the index in dollars per $1M of building value. */
const LOSS: AlertMetricView = {
  metric_id: 'aggregate_building_loss_rate',
  label: 'Building-loss index',
  unit: '$ per $1M/yr',
  dimension: 'physical_asset_risk',
  decimals: 2,
  significant_digits: 3,
  min_decimals: 0,
  display_floor: 0.01,
}

const FREEZE: AlertMetricView = {
  metric_id: 'freezing_days',
  label: 'Freezing days — 2026-09-04..2026-12-02',
  unit: 'days',
  dimension: 'disruption_exposure',
  decimals: 0,
  period: { start: '2026-09-04', end: '2026-12-02' },
}

function hub(
  id: string,
  rank: number | null,
  of = 8,
  extra: Partial<AlertHubState> = {},
): AlertHubState {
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

/** A freezing-days state: `days` freezing days, 84 of 90 days with data unless given. */
function days(id: string, n: number, rank: number | null, of = 10, valid = 84): AlertHubState {
  return hub(id, rank, of, {
    cell: { status: 'value', value: n, coverage: { valid_days: valid, expected_days: 90 } },
    display: String(n),
  })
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

const FREEZE_RULE = {
  id: 'freeze',
  label: 'Freezing days, last 90 days, all active hubs',
  metric: { metric_id: 'freezing_days', period: { relative: 'last_n_days', n: 90 } },
  order: 'desc',
  conditions: ['value', 'rank', 'status', 'revision'],
} as AlertRuleStatus['rule']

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

const view = (rules: AlertRuleStatus[], events: AlertEvent[] = []): AlertsView => ({
  rules,
  events,
})

/** The owner's deployed check, as stored before D82: Chico, CA added (two rules), three hubs moved down one
 * place only because of it (four alerts), St. Louis moved 1st -> 2nd with the over-broad D78 cause "mixed,
 * Chico, CA joined" although Chico ranks 7th (below it), and Denver's freezing days rose from 6 to 7. */
function chicoCheck(): AlertEvent[] {
  const joined = (ruleId: string, label: string, rank: number) =>
    event({
      rule_id: ruleId,
      rule_label: label,
      hub_id: 'chico',
      hub_name: 'Chico, CA',
      changes: ['joined'],
      previous: null,
      current: hub('chico', rank, 10),
    })
  const shifted = (ruleId: string, label: string, id: string, name: string, from: number) =>
    event({
      rule_id: ruleId,
      rule_label: label,
      hub_id: id,
      hub_name: name,
      rank_cause: 'hub_set',
      hubs_joined: ['Chico, CA'],
      previous: hub(id, from, 9),
      current: hub(id, from + 1, 10),
    })
  return [
    event({
      rule_id: 'freeze',
      rule_label: FREEZE_RULE.label,
      metric: FREEZE,
      changes: ['value'],
      previous: days('denver', 6, 3, 9),
      current: days('denver', 7, 3, 10),
    }),
    event({
      rule_id: 'freeze',
      rule_label: FREEZE_RULE.label,
      metric: FREEZE,
      hub_id: 'st_louis',
      hub_name: 'St. Louis, MO',
      rank_cause: 'mixed',
      hubs_joined: ['Chico, CA'],
      previous: days('st_louis', 5, 1, 9),
      current: days('st_louis', 5, 2, 10),
    }),
    joined('index', 'Building-loss index', 7),
    shifted('index', 'Building-loss index', 'memphis', 'Memphis, TN', 7),
    shifted('index', 'Building-loss index', 'minneapolis', 'Minneapolis, MN', 8),
    shifted('index', 'Building-loss index', 'detroit', 'Detroit, MI', 9),
    joined('freeze', FREEZE_RULE.label, 7),
    shifted('freeze', FREEZE_RULE.label, 'memphis', 'Memphis, TN', 7),
  ]
}

// --------------------------------------------------------------------------- page states

test('not started: no rule has been checked', () => {
  const o = overview(view([rule('index'), rule('freeze')]))
  assert.equal(o.state, 'not_started')
  assert.equal(o.monitoredHubs, null)
  assert.equal(o.lastCheckedAt, null)
  assert.equal(o.rules, 2)
  assert.equal(headline(o).title, 'Monitoring has not started')
  assert.deepEqual(notes(o), [])
  assert.deepEqual(monitoringStatus(o), {
    label: 'Not started',
    tone: 'neutral',
    text: 'No check has run yet',
  })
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
  assert.deepEqual(monitoringStatus(o), {
    label: 'Active',
    tone: 'ok',
    text: 'Watching 2 rules, 3 hubs',
  })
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

test('new alerts: the headline counts what the reader sees (one network event), and the alerts', () => {
  const events = chicoCheck()
  const old = event({ checked_at: T1 })
  const o = overview(
    view([rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS })], [...events, old]),
  )
  assert.equal(o.state, 'new_alerts')
  assert.equal(o.lastCheckedAt, T2)
  assert.equal(o.newAlerts.length, 8) // microsecond event stamps match the millisecond rule stamp
  const h = headline(o)
  assert.equal(h.title, '3 changes in the last check')
  assert.equal(h.text, '1 exposure change · 1 ranking change · 1 network change (8 alerts)')
  assert.equal(ruleChip(rule('index', { last_status: 'ok' }), 4).text, '4 alerts')

  const risk = event({ hub_id: 'miami', changes: ['value'] })
  const one = overview(view([rule('index', { last_checked_at: T2, last_status: 'ok' })], [risk]))
  assert.equal(headline(one).title, '1 change in the last check')
  assert.equal(headline(one).text, '1 risk change') // no "(1 alert)" when the counts agree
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
  assert.deepEqual(monitoringStatus(o), {
    label: 'Needs attention',
    tone: 'warn',
    text: '1 of 2 rules not compared',
  })

  const only = overview(view([failedRule]))
  assert.equal(only.state, 'not_compared')
  assert.equal(headline(only).title, 'Nothing could be compared')
  assert.deepEqual(notes(only), []) // the headline already says it
  assert.equal(monitoringStatus(only).label, 'Not compared')
})

test('error: a rule that could not be evaluated, and a check request that failed', () => {
  const broken = rule('freeze', {
    last_checked_at: T2,
    last_status: 'error',
    last_detail: 'Too many hubs (60); the maximum per result is 50.',
  })
  const o = overview(
    view([rule('index', { last_checked_at: T2, last_status: 'ok', hubs: HUBS }), broken]),
  )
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

// --------------------------------------------------------------------------- coverage, once per ranking

test('coverage identical across hubs is stated once, with the days missing; no row repeats it', () => {
  const hubs = ['denver', 'chicago', 'detroit'].map((h, i) => days(h, 7 - i, i + 1, 3))
  const summary = coverageSummary(hubs)
  assert.ok(summary)
  assert.equal(summary.text, '84 of 90 days available — 6 days missing')
  assert.equal(summary.scope, 'Same for all 3 hubs.')
  assert.equal(summary.marked.size, 0)
  assert.ok(rankingRows(hubs, summary).every((r) => !r.coverage)) // no per-row chip
  // partial data is not repeated as a page note (it is stated with the rule)
  const o = overview(view([rule('freeze', { last_checked_at: T2, last_status: 'ok', hubs })]))
  assert.equal(o.partial.length, 1)
  assert.deepEqual(notes(o), [])
  const one = coverageSummary([days('denver', 1, 1, 2, 89), days('miami', 0, 2, 2, 89)])
  assert.equal(one?.text, '89 of 90 days available — 1 day missing')
})

test('hubs whose coverage differs keep their own chip; full coverage or FEMA has no line', () => {
  const hubs = [
    days('denver', 7, 1, 4),
    days('chicago', 6, 2, 4),
    days('detroit', 5, 3, 4, 80),
    days('miami', 0, 4, 4),
  ]
  const summary = coverageSummary(hubs)
  assert.equal(summary?.text, '84 of 90 days available — 6 days missing')
  assert.equal(summary?.scope, 'For 3 of 4 hubs; the others are marked in the ranking.')
  assert.deepEqual(
    rankingRows(hubs, summary).map((r) => r.coverage),
    [false, false, true, false],
  )
  const mostlyFull = [
    days('denver', 7, 1, 3, 90),
    days('chicago', 6, 2, 3, 90),
    days('detroit', 5, 3, 3, 83),
  ]
  const s2 = coverageSummary(mostlyFull)
  assert.equal(s2?.text, '1 hub has days missing')
  assert.deepEqual([...(s2?.marked ?? [])], ['detroit'])
  assert.equal(coverageSummary([days('denver', 7, 1, 1, 90)]), null)
  assert.equal(coverageSummary(HUBS), null) // FEMA: no coverage at all
})

test('ranking bars: relative to the largest value, none for missing data, ties keep their shared rank', () => {
  const hubs = [
    days('denver', 8, 1, 4),
    days('chicago', 4, 2, 4),
    days('detroit', 4, 2, 4),
    hub('miami', null, 4, { cell: { status: 'insufficient_data' }, display: 'Insufficient data' }),
  ]
  const rows = rankingRows(hubs, coverageSummary(hubs))
  assert.deepEqual(
    rows.map((r) => r.bar),
    [1, 0.5, 0.5, null],
  )
  assert.deepEqual(
    rows.map((r) => [r.hub.rank, r.tied]),
    [
      [1, false],
      [2, true],
      [2, true],
      [null, false],
    ],
  )
})

// --------------------------------------------------------------------------- risk vs ranking vs network

test('an exposure change explains the value in words: direction, period and what a day means', () => {
  const denver = chicoCheck()[0]
  assert.equal(changeKind(denver), 'risk')
  assert.equal(kindLabel('risk', denver.metric), 'Exposure change') // weather: disruption exposure
  assert.equal(
    explain(denver, FREEZE_RULE),
    'Freezing days rose from 6 to 7 in the last 90 days (one more day with a modelled minimum below 0 °C).',
  )
  const fell = event({
    metric: FREEZE,
    changes: ['value', 'rank'],
    previous: days('denver', 9, 1, 10),
    current: days('denver', 6, 3, 10),
  })
  assert.equal(
    explain(fell, FREEZE_RULE),
    'Freezing days fell from 9 to 6 in the last 90 days (three fewer days with a modelled minimum below 0 °C). Its rank moved from 1st to 3rd.',
  )
  assert.equal(
    explain(denver),
    'Freezing days rose from 6 to 7 (one more day with a modelled minimum below 0 °C).',
  ) // no rule: no period claimed
})

test('a risk change after a relocation names the values in dollars per $1M and the revision', () => {
  const moved = event({
    metric: LOSS,
    changes: ['revision', 'value', 'rank'],
    previous: hub('denver', 3, 9, { cell: { status: 'value', value: 1894.78 } }),
    current: { ...hub('denver', 2, 9, { cell: { status: 'value', value: 2150.2 } }), revision: 2 },
  })
  assert.equal(changeKind(moved), 'risk')
  assert.equal(kindLabel('risk', moved.metric), 'Risk change')
  assert.equal(
    explain(moved),
    'Building-loss index rose from $1,895 to $2,150 per $1M of building value after the hub was renamed, moved or restored (revision 1 to 2). Its rank moved from 3rd to 2nd.',
  )
  assert.equal(valueText(moved.current, LOSS), '$2,150 per $1M')
  assert.equal(
    valueText(hub('x', 1, 1, { cell: { status: 'value', value: 0.004 } }), LOSS),
    '<$0.01 per $1M',
  )
  assert.equal(
    valueText(hub('x', null, 1, { cell: { status: 'insufficient_data' } }), LOSS),
    'Insufficient data',
  )
})

test('a rank moved by other hubs values is a ranking change; mixed causes say both; old events make no claim', () => {
  const other = event({ rank_cause: 'other_hubs' })
  assert.equal(changeKind(other), 'ranking')
  assert.equal(
    explain(other),
    "Moved from 3rd to 4th because other hubs' values changed. Its own value did not change (0.0500 %/yr).",
  )
  const stLouis = chicoCheck()[1]
  assert.equal(changeKind(stLouis), 'ranking')
  assert.equal(
    explain(stLouis), // stored before D82 and not verified against its check: no claim
    'Moved from 1st to 2nd. Its own value did not change (5 days).',
  )
  const legacy = event({}) // stored before D78: no cause, no claim about why
  assert.equal(changeKind(legacy), 'ranking')
  assert.equal(
    explain(legacy),
    'Moved from 3rd to 4th. Its own value did not change (0.0500 %/yr).',
  )
})

test('a rank moved only by a hub being added is a network change, not a risk change', () => {
  const e = event({ rank_cause: 'hub_set', hubs_joined: ['Memphis, TN'], hubs_crossed: [] })
  assert.equal(changeKind(e), 'network')
  assert.equal(
    explain(e),
    'Moved from 3rd to 4th because Memphis, TN was added above it. Its own value did not change (0.0500 %/yr).',
  )
  const left = event({
    rank_cause: 'hub_set',
    hubs_left: ['Minneapolis, MN'],
    hubs_crossed: [],
    previous: hub('detroit', 8, 8),
    current: hub('detroit', 7, 7),
  })
  assert.match(
    explain(left),
    /^Moved from 8th to 7th because Minneapolis, MN, ranked above it, was removed\./,
  )
})

// --------------------------------------------------------------------------- which hubs moved it (D82)

test('D82: the hubs that moved a rank are named in the direction it moved', () => {
  const overtaken = event({
    metric: FREEZE,
    rank_cause: 'other_hubs',
    hubs_crossed: ['Denver, CO'],
    previous: days('st_louis', 5, 4, 9),
    current: days('st_louis', 5, 5, 10),
  })
  assert.equal(changeKind(overtaken), 'ranking')
  assert.equal(
    explain(overtaken),
    'Moved from 4th to 5th because Denver, CO now ranks above it. Its own value did not change (5 days).',
  )
  const rose = event({
    rank_cause: 'other_hubs',
    hubs_crossed: ['Dallas, TX', 'Denver, CO'],
    previous: hub('chicago', 6, 8),
    current: hub('chicago', 4, 8),
  })
  assert.match(
    explain(rose),
    /^Moved from 6th to 4th because Dallas, TX and Denver, CO no longer rank above it\./,
  )
  const mixed = event({
    rank_cause: 'mixed',
    hubs_joined: ['Chico, CA'],
    hubs_crossed: ['Denver, CO'],
    previous: hub('st_louis', 4, 9),
    current: hub('st_louis', 6, 10),
  })
  assert.equal(changeKind(mixed), 'ranking') // other hubs' values also moved it: not a network change
  assert.match(
    explain(mixed),
    /^Moved from 4th to 6th because Chico, CA was added above it and Denver, CO now ranks above it\./,
  )
  const many = event({
    rank_cause: 'other_hubs',
    hubs_crossed: ['A', 'B', 'C', 'D', 'E'],
    previous: hub('x', 1, 8),
    current: hub('x', 6, 8),
  })
  assert.match(explain(many), /because A, B, C and 2 other hubs now rank above it\./)
  const unnamed = event({ rank_cause: 'other_hubs', hubs_crossed: [] })
  assert.match(explain(unnamed), /because other hubs' values changed\./)
})

test('D82: the owner example (St. Louis 4th -> 5th, Chico, CA added 8th) never names Chico for St. Louis', () => {
  const check = [
    event({
      metric: FREEZE,
      hub_id: 'chico',
      hub_name: 'Chico, CA',
      changes: ['joined'],
      previous: null,
      current: days('chico', 1, 8, 10),
    }),
    event({
      metric: FREEZE,
      hub_id: 'st_louis',
      hub_name: 'St. Louis, MO',
      rank_cause: 'mixed', // as stored before D82
      hubs_joined: ['Chico, CA'],
      previous: days('st_louis', 5, 4, 9),
      current: days('st_louis', 5, 5, 10),
    }),
    event({
      metric: FREEZE,
      hub_id: 'houston',
      hub_name: 'Houston, TX',
      rank_cause: 'hub_set',
      hubs_joined: ['Chico, CA'],
      previous: days('houston', 0, 8, 9),
      current: days('houston', 0, 9, 10),
    }),
  ]
  const [, stLouis, houston] = attribute(check)
  assert.equal(stLouis.rank_cause, 'other_hubs') // Chico (8th) ranks below St. Louis (5th)
  assert.deepEqual(stLouis.hubs_joined, [])
  assert.equal(
    explain(stLouis),
    "Moved from 4th to 5th because other hubs' values changed. Its own value did not change (5 days).",
  )
  assert.doesNotMatch(explain(stLouis), /Chico/)
  assert.equal(houston.rank_cause, 'hub_set') // Chico (8th) ranks above Houston (9th): verified
  assert.deepEqual(houston.hubs_joined, ['Chico, CA'])
  const sections = changeSections(check)
  assert.deepEqual(
    sections.map((s) => [s.id, s.items.length]),
    [
      ['ranking', 1],
      ['network', 1],
    ],
  )
  const net = sections[1].items[0]
  assert.ok(net.type === 'network')
  if (net.type !== 'network') return
  assert.deepEqual(
    net.group.events.map((e) => e.hub_name),
    ['Chico, CA', 'Houston, TX'],
  ) // St. Louis is not in the Chico event
  assert.equal(net.group.summary, '1 rule · 1 other hub moved down one place')
})

test('D82: stored events are verified against their own check, or make no claim', () => {
  // two hubs added, one above and one below; a removal below a hub that rose
  const check = [
    event({
      hub_id: 'a',
      hub_name: 'A, TX',
      changes: ['joined'],
      previous: null,
      current: hub('a', 2, 10),
    }),
    event({
      hub_id: 'b',
      hub_name: 'B, TX',
      changes: ['joined'],
      previous: null,
      current: hub('b', 6, 10),
    }),
    event({
      hub_id: 'x',
      rank_cause: 'hub_set',
      hubs_joined: ['A, TX', 'B, TX'],
      previous: hub('x', 3, 8),
      current: hub('x', 4, 10),
    }),
    event({
      hub_id: 'c',
      hub_name: 'C, OH',
      changes: ['left'],
      current: null,
      previous: hub('c', 7, 8),
    }),
    event({
      hub_id: 'y',
      rank_cause: 'mixed',
      hubs_left: ['C, OH'],
      previous: hub('y', 5, 8),
      current: hub('y', 4, 10),
    }),
  ]
  const out = attribute(check)
  assert.deepEqual(out[2].hubs_joined, ['A, TX']) // B ranks below X: not named
  assert.match(explain(out[2]), /^Moved from 3rd to 4th because A, TX was added above it\./)
  assert.equal(out[4].rank_cause, 'other_hubs') // C was below Y: it cannot have lifted Y
  assert.match(explain(out[4]), /because other hubs' values changed\./)
  // the added hub's own alert is not in the list (e.g. an older, truncated page): nothing is claimed
  const alone = attribute([check[2]])[0]
  assert.equal(alone.rank_cause, null)
  assert.equal(changeKind(alone), 'ranking')
  assert.equal(explain(alone), 'Moved from 3rd to 4th. Its own value did not change (0.0500 %/yr).')
  // derived since D82: passed through unchanged
  const fresh = event({ rank_cause: 'hub_set', hubs_joined: ['A, TX'], hubs_crossed: [] })
  assert.equal(attribute([fresh])[0], fresh)
})

test('D82 / D4: counts are not inflated; a move with other causes leaves the network event', () => {
  const events = chicoCheck()
  const items = changeItems(events)
  assert.equal(items.length, 3) // one network event for 6 alerts, one ranking change, one exposure change
  assert.equal(events.length, 8)
  const net = items.find((i) => i.type === 'network')
  assert.ok(net?.type === 'network' && net.group.events.length === 6)
  const ranking = items.find((i) => i.kind === 'ranking')
  assert.ok(ranking?.type === 'event')
  if (ranking?.type !== 'event') return
  assert.equal(
    explain(ranking.event),
    "Moved from 1st to 2nd because other hubs' values changed. Its own value did not change (5 days).",
  ) // Chico, CA (7th) is not named for St. Louis (2nd)
})

test('joined and left hubs are network changes; coverage and status are data changes', () => {
  const joined = event({ changes: ['joined'], previous: null, current: hub('memphis', 4, 9) })
  assert.equal(changeKind(joined), 'network')
  assert.equal(explain(joined), 'Added to monitoring, ranked 4th of 9.')
  const left = event({ changes: ['left'], current: null, previous: hub('memphis', 4, 9) })
  assert.equal(
    explain(left),
    'Removed from monitoring (archived or no longer listed); it was ranked 4th of 9.',
  )
  const coverage = event({
    metric: FREEZE,
    changes: ['coverage'],
    previous: days('denver', 6, 3, 8, 83),
    current: days('denver', 7, 4, 8, 85),
  })
  assert.equal(changeKind(coverage), 'data')
  assert.equal(
    explain(coverage),
    'Days with data changed from 83 of 90 to 85 of 90: a change in data coverage, not in risk.',
  )
  const status = event({
    metric: FREEZE,
    changes: ['status'],
    previous: days('denver', 6, 3),
    current: hub('denver', null, 9, { cell: { status: 'insufficient_data' } }),
  })
  assert.equal(changeKind(status), 'data')
  assert.equal(
    explain(status),
    'Freezing days changed from 6 days to Insufficient data. Missing data is never counted as 0.',
  )
  const revision = event({
    changes: ['revision'],
    current: { ...hub('denver', 4, 9), revision: 2 },
  })
  assert.equal(changeKind(revision), 'hub')
  assert.equal(
    explain(revision),
    'The hub was renamed, moved or restored (revision 1 to 2). Its value did not change (0.0500 %/yr).',
  )
  assert.doesNotMatch(explain(event({ changes: ['value'] })), /The value changed/)
})

// --------------------------------------------------------------------------- one event per hub addition

test('one hub addition across two rules becomes ONE network event, with every alert inside', () => {
  const events = chicoCheck()
  const items = changeItems(events)
  assert.deepEqual(
    items.map((i) => i.kind),
    ['risk', 'ranking', 'network'],
  )
  const net = items[2]
  assert.equal(net.type, 'network')
  if (net.type !== 'network') return
  const g = net.group
  assert.equal(g.title, 'Chico, CA was added to monitoring')
  assert.equal(g.summary, '2 rules · 3 other hubs moved down one place') // Memphis counted once
  assert.deepEqual(g.added, ['Chico, CA'])
  assert.equal(g.events.length, 6) // nothing dropped
  assert.deepEqual(
    g.byRule.map((r) => [r.ruleLabel, r.events.length]),
    [
      ['Building-loss index', 4],
      [FREEZE_RULE.label, 2],
    ],
  )
  assert.equal(groupLine(g.byRule[0].events[0]), 'Added, ranked 7th of 10')
  assert.equal(unitFor(days('chico', 1, 8), FREEZE), 'day') // "1 day", never "1 days"
  assert.equal(unitFor(days('chico', 3, 8), FREEZE), 'days')
  assert.equal(valueText(days('chico', 1, 8), FREEZE), '1 day')
  assert.equal(
    groupLine(g.byRule[0].events[1]),
    'Moved from 7th to 8th of 10; its value did not change',
  )
  // separate sections: risk/exposure, rankings, network activity
  assert.deepEqual(
    changeSections(events).map((s) => [s.id, s.items.length]),
    [
      ['risk', 1],
      ['ranking', 1],
      ['network', 1],
    ],
  )
})

test('a removal, an addition and a removal together, and moves of different sizes', () => {
  const removed = networkGroup([
    event({
      changes: ['left'],
      hub_id: 'chico',
      hub_name: 'Chico, CA',
      current: null,
      previous: hub('chico', 7, 10),
    }),
    event({
      rank_cause: 'hub_set',
      hubs_left: ['Chico, CA'],
      previous: hub('memphis', 8, 10),
      current: hub('memphis', 7, 9),
    }),
  ])
  assert.equal(removed.title, 'Chico, CA was removed from monitoring')
  assert.equal(removed.summary, '1 rule · 1 other hub moved up one place')
  assert.equal(groupLine(removed.events[0]), 'Removed, was ranked 7th of 10')
  const both = networkGroup([
    event({
      rank_cause: 'hub_set',
      hubs_joined: ['A, TX', 'B, TX'],
      hubs_left: ['C, OH'],
      hub_id: 'x',
      previous: hub('x', 2, 8),
      current: hub('x', 4, 9),
    }),
    event({
      rank_cause: 'hub_set',
      hubs_joined: ['A, TX', 'B, TX'],
      hubs_left: ['C, OH'],
      hub_id: 'y',
      previous: hub('y', 3, 8),
      current: hub('y', 4, 9),
    }),
  ])
  assert.equal(both.title, 'A, TX and B, TX were added and C, OH was removed')
  assert.equal(both.summary, '1 rule · 2 other hubs changed rank')
})

test('older events (before D78, no rank_cause) still group the added hub and keep rank moves as rankings', () => {
  const legacy = [
    event({
      changes: ['joined'],
      hub_id: 'memphis',
      hub_name: 'Memphis, TN',
      previous: null,
      current: hub('memphis', 7, 9),
    }),
    event({
      hub_id: 'detroit',
      hub_name: 'Detroit, MI',
      previous: hub('detroit', 8, 8),
      current: hub('detroit', 9, 9),
    }),
  ]
  const items = changeItems(legacy)
  assert.deepEqual(
    items.map((i) => i.kind),
    ['ranking', 'network'],
  )
  const net = items[1]
  assert.ok(net.type === 'network' && net.group.title === 'Memphis, TN was added to monitoring')
  assert.ok(net.type === 'network' && net.group.summary === '1 rule')
})

test('events split by check, newest first; byKind puts risk first', () => {
  const a = event({ checked_at: T2_MICRO, changes: ['value'] })
  const b = event({ checked_at: T2, rank_cause: 'other_hubs' })
  const c = event({ checked_at: T1 })
  const checks = byCheck([a, b, c])
  assert.deepEqual(
    checks.map((x) => x.events.length),
    [2, 1],
  )
  assert.deepEqual(
    byKind([b, a]).map((e) => e.id),
    [a.id, b.id],
  )
})

test('ordinals, the check time and the monitoring mode', () => {
  assert.deepEqual([1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 101].map(ordinal), [
    '1st',
    '2nd',
    '3rd',
    '4th',
    '11th',
    '12th',
    '13th',
    '21st',
    '22nd',
    '23rd',
    '101st',
  ])
  const now = new Date(2026, 11, 3, 15, 0)
  assert.match(
    checkTime(new Date(2026, 11, 3, 10, 5).toISOString(), now, 'en-US'),
    /^Today, 10:05\sAM$/,
  )
  assert.match(
    checkTime(new Date(2026, 11, 2, 9, 30).toISOString(), now, 'en-US'),
    /^Yesterday, 9:30\sAM$/,
  )
  assert.match(
    checkTime(new Date(2026, 10, 20, 8, 0).toISOString(), now, 'en-US'),
    /^Nov 20, 8:00\sAM$/,
  )
  // no internal schedule exists (architecture §12): stated as manual, never as a schedule
  assert.equal(MONITORING_MODE.title, 'Manual checks')
  assert.match(MONITORING_MODE.text, /Checks run when someone presses Check now/)
  assert.match(MONITORING_MODE.text, /No automatic schedule/)
})
