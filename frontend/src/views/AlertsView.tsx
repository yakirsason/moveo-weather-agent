// Alerts (D70, bonus A1; M12f UX, D78; architecture §9.6). Deterministic rule checks from backend/alerts.json:
// one metric over a set of hubs per rule (never a merged score, D8), recomputed by the engine with no AI model.
//
// Layout (dashboard-design "monitor" order: overview -> what needs attention -> closer look -> act):
//   header      title, one line of purpose, the monitoring mode (manual) and the one action, Check now
//   summary     monitored hubs · rules · new alerts · last checked (counts of what the API returns)
//   headline    what the latest check found (Monitoring started / No changes / N changes / Not compared),
//               then notes for rules not compared or failed and for partial data
//   changes     the latest check's changes first (risk, data, ranking, network, hub), each with hub, metric,
//               before -> after and a plain reason; earlier changes behind a disclosure (nothing dropped)
//   rules       one panel per rule: what it watches and why, its status, problems in plain words, the
//               partial-data note, and its current ranking collapsed by default
// The page logic (states, counts, kinds, wording) lives in src/alerts.ts and is unit-tested there.
// Numbers: every value is a Cell from the backend snapshot, formatted only by format.ts (CellText); missing
// data is a status chip, never 0 (D10). Ranks and coverage counts are copied as stored.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  BellRing,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Clock,
  Hand,
  Info,
  ListChecks,
  RefreshCw,
  TriangleAlert,
  Warehouse,
  type LucideIcon,
} from 'lucide-react'
import {
  api,
  isNetworkError,
  type AlertEvent,
  type AlertHubState,
  type AlertMetricView,
  type AlertRuleStatus,
  type AlertsView as AlertsData,
} from '../api/client'
import {
  byKind,
  changeKind,
  checkFailed,
  coverageNote,
  explain,
  headline,
  isFromLastCheck,
  KIND_HINT,
  KIND_LABEL,
  MONITORING_MODE,
  notes,
  overview,
  rankPlace,
  ruleChip,
  ruleProblem,
  showsRank,
  showsValue,
  type Banner as BannerData,
  type ChangeKind,
  type Overview,
  type Tone,
} from '../alerts'
import { Icon } from '../components/Icon'
import { CellText } from '../components/StatusBadge'
import { dateRange, metricLabel } from '../display'
import type { NumberSpec } from '../format'
import { activityLabel, activityTitle } from '../time'

const PRIMARY =
  'inline-flex items-center gap-1.5 rounded-full bg-accent px-3.5 py-1.5 text-body font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40'
const BUTTON =
  'rounded-full border border-line-strong bg-surface px-2.5 py-0.5 text-meta text-ink-2 hover:bg-subtle hover:text-ink disabled:opacity-40'

const TONE: Record<Tone, string> = {
  neutral: 'bg-subtle text-ink-2 ring-line',
  accent: 'bg-accent-soft text-accent ring-accent/20',
  ok: 'bg-ok-soft text-ok ring-ok/25',
  warn: 'bg-warn-soft text-warn ring-warn/25',
  danger: 'bg-danger-soft text-danger ring-danger/25',
}

const TONE_ICON: Record<Tone, LucideIcon> = {
  neutral: Info,
  accent: BellRing,
  ok: CircleCheck,
  warn: TriangleAlert,
  danger: CircleAlert,
}

// A risk change is what the reader acts on (accent); data changes are data-quality notes (warn); ranking,
// network and hub updates are neutral facts. Warm hues never decorate.
const KIND_TONE: Record<ChangeKind, Tone> = {
  risk: 'accent',
  data: 'warn',
  ranking: 'neutral',
  network: 'neutral',
  hub: 'neutral',
}

/** "Freezing days" + "days" reads "Freezing days", not "Freezing days days". */
function withUnit(label: string, unit: string): string {
  return label.toLowerCase().endsWith(unit.toLowerCase()) ? label : `${label}, ${unit}`
}

/** The backend message is ASCII (CLI logs); the tooltip uses the UI's arrow. */
function tooltip(message: string): string {
  return message.replaceAll(' -> ', ' → ')
}

type CheckState = { state: 'idle' } | { state: 'running' } | { state: 'failed'; message: string }

function errorText(err: unknown): string {
  if (isNetworkError(err))
    return 'The server could not be reached. Check that the backend is running.'
  return err instanceof Error ? err.message : String(err)
}

function spec(metric: AlertMetricView): NumberSpec {
  const { decimals, significant_digits, min_decimals, display_floor } = metric // D79 display rule
  return { decimals, significant_digits, min_decimals, display_floor }
}

/** Dimension, metric and unit, effective period and hub scope of the last good check. */
function ruleSubtitle(metric: AlertMetricView, status: AlertRuleStatus): string {
  const dimension =
    metric.dimension === 'physical_asset_risk' ? 'Physical asset risk' : 'Disruption exposure'
  const parts = [dimension, withUnit(metricLabel(metric), metric.unit)]
  if (metric.period) parts.push(dateRange(metric.period.start, metric.period.end))
  parts.push(status.rule.hub_ids ? `${status.rule.hub_ids.length} listed hubs` : 'all active hubs')
  return parts.join(' · ')
}

export function AlertsView() {
  const [data, setData] = useState<AlertsData | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [check, setCheck] = useState<CheckState>({ state: 'idle' })

  const load = useCallback(
    () =>
      api.alerts().then(
        (view) => {
          setData(view)
          setLoadError(null)
        },
        (err: unknown) => setLoadError(errorText(err)),
      ),
    [],
  )

  useEffect(() => {
    void load()
  }, [load])

  async function runCheck() {
    setCheck({ state: 'running' })
    try {
      await api.checkAlerts()
      setCheck({ state: 'idle' })
      await load()
    } catch (err) {
      setCheck({ state: 'failed', message: errorText(err) })
    }
  }

  const running = check.state === 'running'
  const o = data ? overview(data) : null

  return (
    <div className="space-y-6 pb-8">
      <header className="space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-title font-semibold text-ink">Alerts</h2>
            <p className="mt-0.5 text-meta text-muted">
              Watches your hubs for changes in risk values and rankings, straight from the source
              data, without the AI model.
            </p>
          </div>
          <button
            type="button"
            className={PRIMARY}
            onClick={() => void runCheck()}
            disabled={running || !data}
          >
            <Icon icon={RefreshCw} className={running ? 'animate-spin' : undefined} />
            {running ? 'Checking…' : 'Check now'}
          </button>
        </div>
        <p className="flex items-start gap-1.5 text-caption text-muted">
          <Icon icon={Hand} size={14} className="mt-px" />
          <span>
            <span className="font-medium text-ink-2">{MONITORING_MODE.label}.</span>{' '}
            {MONITORING_MODE.text}
          </span>
        </p>
      </header>

      {loadError && (
        <div className="space-y-2">
          <Banner
            banner={{
              tone: 'danger',
              title: 'Alerts could not be loaded',
              text: loadError,
            }}
            role="alert"
          />
          <button type="button" className={BUTTON} onClick={() => void load()}>
            Retry
          </button>
        </div>
      )}
      {!data && !loadError && <Skeleton />}

      {data && o && (
        <>
          <Summary o={o} />
          <div className="space-y-2">
            {check.state === 'failed' && (
              <Banner banner={checkFailed(check.message, o.lastCheckedAt)} role="alert" />
            )}
            <Banner banner={headline(o)} role="status" />
            {notes(o).map((n) => (
              <Banner key={n.title} banner={n} />
            ))}
          </div>
          {data.rules.length === 0 ? (
            <p className="rounded-panel border border-dashed border-line-strong px-4 py-6 text-center text-body text-muted">
              No alert rules are configured. Add rules to backend/alerts.json and restart the
              backend.
            </p>
          ) : (
            <>
              <RecentChanges events={data.events ?? []} o={o} />
              <section aria-labelledby="alert-rules" className="space-y-3">
                <h3 id="alert-rules" className="text-body font-medium text-ink">
                  Monitoring rules
                </h3>
                {data.rules.map((status) => (
                  <RulePanel
                    key={status.rule.id}
                    status={status}
                    changes={o.newAlerts.filter((e) => e.rule_id === status.rule.id).length}
                  />
                ))}
              </section>
            </>
          )}
        </>
      )}
    </div>
  )
}

function Skeleton() {
  return (
    <div className="space-y-3" aria-busy="true">
      <span className="sr-only">Loading alerts…</span>
      <div className="h-24 rounded-panel bg-subtle" />
      <div className="h-12 rounded-control bg-subtle" />
      {[0, 1].map((i) => (
        <div key={i} className="h-28 rounded-panel bg-subtle" />
      ))}
    </div>
  )
}

function Banner({ banner, role }: { banner: BannerData; role?: 'status' | 'alert' }) {
  return (
    <div
      role={role}
      className={`flex items-start gap-2.5 rounded-control px-3.5 py-2.5 ring-1 ring-inset ${TONE[banner.tone]}`}
    >
      <Icon icon={TONE_ICON[banner.tone]} className="mt-0.5" />
      <p className="min-w-0 text-body">
        <span className="font-medium">{banner.title}.</span>{' '}
        <span className="text-ink-2">{banner.text}</span>
      </p>
    </div>
  )
}

// --------------------------------------------------------------------------- summary

function Summary({ o }: { o: Overview }) {
  const notCompared = o.notCompared.length + o.failed.length
  return (
    <dl
      aria-label="Monitoring summary"
      className="grid grid-cols-2 gap-px overflow-hidden rounded-panel border border-line bg-line shadow-panel sm:grid-cols-4"
    >
      <Kpi
        icon={Warehouse}
        label="Monitored hubs"
        value={o.monitoredHubs ?? '—'}
        sub={o.monitoredHubs == null ? 'After the first check' : 'In the current rankings'}
      />
      <Kpi
        icon={ListChecks}
        label="Active rules"
        value={o.rules}
        sub={
          notCompared > 0 ? (
            <span className="text-warn">{notCompared} not compared</span>
          ) : o.lastCheckedAt ? (
            'All compared'
          ) : (
            'Not checked yet'
          )
        }
      />
      <Kpi
        icon={BellRing}
        label="New alerts"
        value={o.lastCheckedAt ? o.newAlerts.length : '—'}
        highlight={o.newAlerts.length > 0}
        sub={o.lastCheckedAt ? 'In the last check' : 'No check yet'}
      />
      <Kpi
        icon={Clock}
        label="Last checked"
        value={
          o.lastCheckedAt ? (
            <time dateTime={o.lastCheckedAt} title={activityTitle(o.lastCheckedAt)}>
              {activityLabel(o.lastCheckedAt)}
            </time>
          ) : (
            '—'
          )
        }
        sub={MONITORING_MODE.label}
      />
    </dl>
  )
}

function Kpi({
  icon,
  label,
  value,
  sub,
  highlight = false,
}: {
  icon: LucideIcon
  label: string
  value: ReactNode
  sub: ReactNode
  highlight?: boolean
}) {
  return (
    <div className="min-w-0 bg-surface px-4 py-3">
      <dt className="flex items-center gap-1.5 text-caption text-muted">
        <Icon icon={icon} size={14} />
        {label}
      </dt>
      <dd
        className={`mt-1 text-figure font-medium tabular-nums ${highlight ? 'text-accent' : 'text-ink'}`}
      >
        {value}
      </dd>
      <dd className="truncate text-caption text-muted">{sub}</dd>
    </div>
  )
}

// --------------------------------------------------------------------------- recent changes

const SUMMARY =
  'group/summary flex cursor-pointer items-center gap-1.5 px-4 py-2.5 text-meta text-ink-2 hover:text-ink focus-visible:-outline-offset-2'

/** The disclosure chevron of a <details> summary (turns when open), as in the answer's Sources. */
function Chevron() {
  return (
    <Icon
      icon={ChevronRight}
      size={14}
      className="transition-transform group-open/details:rotate-90"
    />
  )
}

function RecentChanges({ events, o }: { events: AlertEvent[]; o: Overview }) {
  // Events arrive newest check first. The most recent check with changes is shown in full (risk changes
  // first); older checks sit behind a disclosure with their count, so nothing is dropped silently.
  const latestAt = events[0]?.checked_at
  const latest = byKind(events.filter((e) => e.checked_at === latestAt))
  const earlier = events.filter((e) => e.checked_at !== latestAt)
  return (
    <section aria-labelledby="recent-changes" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h3 id="recent-changes" className="text-body font-medium text-ink">
          Recent changes
        </h3>
        {latest.length > 0 && latestAt && !isFromLastCheck(latest[0], o.lastCheckedAt) && (
          <p className="text-caption text-muted">
            From an earlier check,{' '}
            <time dateTime={latestAt} title={activityTitle(latestAt)}>
              {activityLabel(latestAt)}
            </time>
          </p>
        )}
      </div>
      {latest.length === 0 ? (
        <p className="rounded-panel border border-dashed border-line-strong px-4 py-5 text-center text-meta text-muted">
          {o.state === 'not_started' || o.state === 'baseline'
            ? 'Changes will be listed here after the next check.'
            : 'No changes recorded yet.'}
        </p>
      ) : (
        <div className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
          <ul aria-label="Changes in the latest check with changes">
            {latest.map((event) => (
              <ChangeRow
                key={event.id}
                event={event}
                isNew={isFromLastCheck(event, o.lastCheckedAt)}
              />
            ))}
          </ul>
          {earlier.length > 0 && (
            <details className="group/details border-t border-line">
              <summary className={SUMMARY}>
                <Chevron />
                {earlier.length} earlier {earlier.length === 1 ? 'change' : 'changes'}
              </summary>
              <ul aria-label="Earlier changes" className="border-t border-line/70">
                {earlier.map((event) => (
                  <ChangeRow key={event.id} event={event} isNew={false} />
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </section>
  )
}

function ChangeRow({ event, isNew }: { event: AlertEvent; isNew: boolean }) {
  const kind = changeKind(event)
  const s = spec(event.metric)
  const prev = event.previous ?? null
  const cur = event.current ?? null
  return (
    <li
      title={tooltip(event.message)}
      data-new={isNew ? 'true' : undefined}
      data-kind={kind}
      className="grid gap-x-6 gap-y-2 border-t border-line/60 px-4 py-3 first:border-t-0 sm:grid-cols-[minmax(0,1fr)_auto]"
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span
            title={KIND_HINT[kind]}
            className={`rounded-chip px-2 py-px text-caption ring-1 ring-inset ${TONE[KIND_TONE[kind]]}`}
          >
            {KIND_LABEL[kind]}
          </span>
          <span className="font-medium text-ink" data-hub>
            {event.hub_name}
          </span>
          {isNew && (
            <span className="inline-flex items-center gap-1 text-caption font-medium text-accent">
              <span aria-hidden="true" className="size-1.5 rounded-full bg-accent" />
              New
            </span>
          )}
        </div>
        <p className="mt-1 text-meta text-ink-2">{explain(event)}</p>
      </div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 sm:flex-col sm:items-end sm:text-right">
        <span className="text-caption text-muted">{metricLabel(event.metric)}</span>
        {showsValue(event) && (
          <span className="text-body tabular-nums text-ink" data-figure="value">
            {prev && <CellText cell={prev.cell} spec={s} coverage={false} />}
            {prev && cur && <Arrow />}
            {cur && <CellText cell={cur.cell} spec={s} coverage={false} />}
            <span className="ml-1 text-caption text-muted">{event.metric.unit}</span>
          </span>
        )}
        {showsRank(event) && prev && cur && (
          <span className="text-meta tabular-nums text-ink-2" data-figure="rank">
            Rank {rankPlace(prev)} <Arrow /> {rankPlace(cur)}
          </span>
        )}
        {event.changes.includes('coverage') && prev?.cell.coverage && cur?.cell.coverage && (
          <span className="text-meta tabular-nums text-warn">
            {prev.cell.coverage.valid_days}/{prev.cell.coverage.expected_days} <Arrow />{' '}
            {cur.cell.coverage.valid_days}/{cur.cell.coverage.expected_days} days
          </span>
        )}
        <time
          dateTime={event.checked_at}
          title={activityTitle(event.checked_at)}
          className="text-caption tabular-nums text-muted"
        >
          {activityLabel(event.checked_at)}
        </time>
      </div>
    </li>
  )
}

function Arrow() {
  return (
    <span aria-label="to" className="mx-1 text-faint">
      →
    </span>
  )
}

// --------------------------------------------------------------------------- rules

function RulePanel({ status, changes }: { status: AlertRuleStatus; changes: number }) {
  const chip = ruleChip(status, changes)
  const hubs = status.hubs ?? []
  const problem = ruleProblem(status)
  const coverage = coverageNote(hubs)
  const headingId = `alert-rule-${status.rule.id}`
  return (
    <section
      aria-labelledby={headingId}
      className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel"
    >
      <header className="px-4 pt-3.5 pb-3">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
          <h4 id={headingId} className="min-w-0 text-body font-semibold text-ink">
            {status.rule.label}
          </h4>
          <div className="flex shrink-0 items-center gap-2 text-caption">
            <span className={`rounded-chip px-2 py-px ring-1 ring-inset ${TONE[chip.tone]}`}>
              {chip.text}
            </span>
            {status.last_checked_at && (
              <time
                dateTime={status.last_checked_at}
                title={activityTitle(status.last_checked_at)}
                className="tabular-nums text-muted"
              >
                {activityLabel(status.last_checked_at)}
              </time>
            )}
          </div>
        </div>
        {status.rule.description && (
          <p className="mt-1 text-meta text-ink-2">{status.rule.description}</p>
        )}
        {status.metric && (
          <p className="mt-1 text-caption text-muted">{ruleSubtitle(status.metric, status)}</p>
        )}
      </header>

      {problem && (
        <div
          className={`mx-4 mb-3 rounded-control px-3 py-2 text-meta ring-1 ring-inset ${
            TONE[status.last_status === 'error' ? 'danger' : 'warn']
          }`}
        >
          <p>{problem.lead}</p>
          {problem.reason && <p className="mt-1 text-caption text-ink-2">{problem.reason}</p>}
        </div>
      )}
      {coverage && (
        <p
          className={`mx-4 mb-3 flex items-start gap-2 rounded-control px-3 py-2 text-meta ring-1 ring-inset ${TONE.warn}`}
        >
          <Icon icon={TriangleAlert} size={14} className="mt-0.5" />
          <span>{coverage}</span>
        </p>
      )}

      {hubs.length > 0 && status.metric ? (
        <details className="group/details border-t border-line/70">
          <summary className={SUMMARY}>
            <Chevron />
            <span className="group-open/details:hidden">Show current ranking ({hubs.length} hubs)</span>
            <span className="hidden group-open/details:inline">
              Hide current ranking ({hubs.length} hubs)
            </span>
          </summary>
          <RankingTable hubs={hubs} metric={status.metric} status={status} />
        </details>
      ) : (
        <p className="border-t border-line/70 px-4 py-2.5 text-meta text-muted">
          {status.last_checked_at
            ? 'No ranking recorded yet.'
            : 'Not checked yet. The first check records the current ranking.'}
        </p>
      )}
    </section>
  )
}

function RankingTable({
  hubs,
  metric,
  status,
}: {
  hubs: AlertHubState[]
  metric: AlertMetricView
  status: AlertRuleStatus
}) {
  const s = spec(metric)
  return (
    <table className="w-full text-body">
      <caption className="px-4 pb-1.5 text-left text-caption text-muted">
        Current ranking
        {status.last_good_at && (
          <>
            {' '}
            from the check at{' '}
            <time dateTime={status.last_good_at} title={activityTitle(status.last_good_at)}>
              {activityLabel(status.last_good_at)}
            </time>
          </>
        )}
      </caption>
      <thead className="text-left text-caption text-muted">
        <tr className="border-t border-line/70">
          <th className="w-14 py-1.5 pl-4 font-medium">Rank</th>
          <th className="px-3 py-1.5 font-medium">Hub</th>
          <th className="py-1.5 pr-4 text-right font-medium">
            {withUnit(metricLabel(metric), metric.unit)}
          </th>
        </tr>
      </thead>
      <tbody>
        {hubs.map((h) => (
          <tr key={h.hub_id} className="border-t border-line/50">
            <td className="py-1.5 pl-4 tabular-nums text-ink-2">{h.rank ?? '—'}</td>
            <td className="px-3 py-1.5 break-words text-ink">{h.hub_name}</td>
            <td className="py-1.5 pr-4 text-right tabular-nums text-ink">
              <CellText cell={h.cell} spec={s} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
