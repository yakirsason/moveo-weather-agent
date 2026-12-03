// Alerts (D70, bonus A1; M12f UX, D78; M12h refinement, D80; architecture §9.6). Deterministic rule checks
// from backend/alerts.json: one metric over a set of hubs per rule (never a merged score, D8), recomputed by
// the engine with no AI model.
//
// Layout (dashboard-design "monitor" order: overview -> what needs attention -> closer look -> act):
//   header      title, one line of purpose and the one action, Check now
//   status      monitoring status · last check · how checks run (manual: no schedule exists in this app)
//   headline    what the latest check found, then notes for rules not compared or failed
//   changes     the latest check with changes, in separate sections: risk and exposure, rankings, data
//               coverage, network activity. All alerts caused by one hub addition or removal are ONE network
//               event that opens to every alert inside; earlier checks behind a disclosure (nothing dropped)
//   rules       one panel per rule: what it watches, its status, problems in plain words, the coverage stated
//               once above the ranking, and the ranking (compact bars + exact values) collapsed by default
// The page logic (states, counts, kinds, grouping, wording, coverage) lives in src/alerts.ts, unit-tested.
// Numbers: every value is a Cell from the backend snapshot, formatted only by format.ts (CellText,
// formatCell); missing data is a status chip, never 0 and never a bar (D10). Ranks and coverage counts are
// copied as stored.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  BellRing,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Hand,
  Info,
  RefreshCw,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react'
import {
  api,
  isNetworkError,
  type AlertEvent,
  type AlertMetricView,
  type AlertRuleStatus,
  type AlertsView as AlertsData,
} from '../api/client'
import {
  byCheck,
  changeKind,
  changeSections,
  checkFailed,
  checkTime,
  COVERAGE_RULE,
  COVERAGE_WHY,
  coverageSummary,
  explain,
  groupLine,
  headline,
  isFromLastCheck,
  KIND_HINT,
  kindLabel,
  monitoringStatus,
  MONITORING_MODE,
  notes,
  overview,
  rankingRows,
  rankPlace,
  ruleChip,
  ruleProblem,
  SECTION_TITLE,
  showsRank,
  showsValue,
  spec,
  unitFor,
  type Banner as BannerData,
  type ChangeItem,
  type ChangeKind,
  type CoverageSummary,
  type NetworkGroup,
  type Overview,
  type Tone,
} from '../alerts'
import { Icon } from '../components/Icon'
import { CellText } from '../components/StatusBadge'
import { dateRange, metricLabel } from '../display'
import { activityTitle } from '../time'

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

const TONE_TEXT: Record<Tone, string> = {
  neutral: 'text-ink',
  accent: 'text-accent',
  ok: 'text-ok',
  warn: 'text-warn',
  danger: 'text-danger',
}

const TONE_DOT: Record<Tone, string> = {
  neutral: 'bg-faint',
  accent: 'bg-accent',
  ok: 'bg-ok',
  warn: 'bg-warn',
  danger: 'bg-danger',
}

const TONE_ICON: Record<Tone, LucideIcon> = {
  neutral: Info,
  accent: BellRing,
  ok: CircleCheck,
  warn: TriangleAlert,
  danger: CircleAlert,
}

// A risk or exposure change is what the reader acts on (accent); data changes are data-quality notes
// (warn); ranking, network and hub updates are neutral facts. Warm hues never decorate.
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

/** Dimension, unit (unless the name says it), effective period and hub scope of the last good check. */
function ruleSubtitle(metric: AlertMetricView, status: AlertRuleStatus): string {
  const dimension =
    metric.dimension === 'physical_asset_risk' ? 'Physical asset risk' : 'Disruption exposure'
  const parts = [dimension]
  if (!metricLabel(metric).toLowerCase().endsWith(metric.unit.toLowerCase()))
    parts.push(metric.unit)
  if (metric.period) parts.push(dateRange(metric.period.start, metric.period.end))
  parts.push(status.rule.hub_ids ? `${status.rule.hub_ids.length} listed hubs` : 'all active hubs')
  return parts.join(' · ')
}

function When({ iso, className }: { iso: string; className?: string }) {
  return (
    <time dateTime={iso} title={activityTitle(iso)} className={className}>
      {checkTime(iso)}
    </time>
  )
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
      <header className="flex flex-wrap items-start justify-between gap-3">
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
          <StatusStrip o={o} />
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
              <RecentChanges events={data.events ?? []} rules={data.rules} o={o} />
              <section aria-labelledby="alert-rules" className="space-y-3">
                <h3 id="alert-rules" className="text-body font-medium text-ink">
                  Monitoring rules
                </h3>
                {data.rules.map((status) => (
                  <RulePanel
                    key={status.rule.id}
                    status={status}
                    alerts={o.newAlerts.filter((e) => e.rule_id === status.rule.id).length}
                    lastCheckedAt={o.lastCheckedAt}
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
      <div className="h-20 rounded-panel bg-subtle" />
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

// --------------------------------------------------------------------------- status

/** Monitoring status, last check and how checks run, each stated once. */
function StatusStrip({ o }: { o: Overview }) {
  const status = monitoringStatus(o)
  const problems = o.notCompared.length + o.failed.length
  return (
    <dl
      aria-label="Monitoring summary"
      className="grid grid-cols-2 gap-px overflow-hidden rounded-panel border border-line bg-line shadow-panel sm:grid-cols-3"
    >
      <Tile
        label="Status"
        value={
          <span className="inline-flex items-center gap-2">
            <span aria-hidden="true" className={`size-2 rounded-full ${TONE_DOT[status.tone]}`} />
            <span className={TONE_TEXT[status.tone]}>{status.label}</span>
          </span>
        }
        sub={status.text}
      />
      <Tile
        label="Last check"
        value={o.lastCheckedAt ? <When iso={o.lastCheckedAt} /> : '—'}
        sub={
          !o.lastCheckedAt ? (
            'Not checked yet'
          ) : problems > 0 ? (
            <span className="text-warn">
              {problems} of {o.rules} rules not compared
            </span>
          ) : (
            `All ${o.rules} rules compared`
          )
        }
      />
      <Tile
        label="Checks"
        className="col-span-2 sm:col-span-1"
        title={`${MONITORING_MODE.text} ${MONITORING_MODE.detail}`}
        value={
          <span className="inline-flex items-center gap-2">
            <Icon icon={Hand} className="text-muted" />
            {MONITORING_MODE.label}
          </span>
        }
        sub={MONITORING_MODE.text}
      />
    </dl>
  )
}

function Tile({
  label,
  value,
  sub,
  className = '',
  title,
}: {
  label: string
  value: ReactNode
  sub: ReactNode
  className?: string
  title?: string
}) {
  return (
    <div className={`min-w-0 bg-surface px-4 py-3 ${className}`} title={title}>
      <dt className="text-caption text-muted">{label}</dt>
      <dd className="mt-0.5 text-body font-semibold text-ink tabular-nums">{value}</dd>
      <dd className="mt-0.5 text-caption text-muted">{sub}</dd>
    </div>
  )
}

// --------------------------------------------------------------------------- recent changes

const SUMMARY =
  'flex cursor-pointer items-center gap-1.5 px-4 py-2.5 text-meta text-ink-2 hover:text-ink focus-visible:-outline-offset-2'

/** The disclosure chevron of a <details> summary (turns when open). Two group names, because a network
 * event (group/event) can sit inside the earlier-changes disclosure (group/details). */
function Chevron({ group = 'details' }: { group?: 'details' | 'event' }) {
  return (
    <Icon
      icon={ChevronRight}
      size={14}
      className={`transition-transform ${
        group === 'event' ? 'group-open/event:rotate-90' : 'group-open/details:rotate-90'
      }`}
    />
  )
}

function RecentChanges({
  events,
  rules,
  o,
}: {
  events: AlertEvent[]
  rules: AlertRuleStatus[]
  o: Overview
}) {
  // Events arrive newest check first. The most recent check with changes is shown in full, in sections;
  // older checks sit behind a disclosure with their count, so nothing is dropped silently.
  const [latest, ...earlier] = byCheck(events)
  const isNew = latest ? isFromLastCheck(latest.events[0], o.lastCheckedAt) : false
  const earlierCount = earlier.reduce(
    (n, c) => n + changeSections(c.events).flatMap((s) => s.items).length,
    0,
  )
  return (
    <section aria-labelledby="recent-changes" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h3 id="recent-changes" className="text-body font-medium text-ink">
          Recent changes
        </h3>
        {latest && (
          <p className="text-caption text-muted">
            {isNew ? (
              'From the last check'
            ) : (
              <>
                From an earlier check, <When iso={latest.checkedAt} />
              </>
            )}
          </p>
        )}
      </div>
      {!latest ? (
        <p className="rounded-panel border border-dashed border-line-strong px-4 py-5 text-center text-meta text-muted">
          {o.state === 'not_started' || o.state === 'baseline'
            ? 'Changes will be listed here after the next check.'
            : 'No changes recorded yet.'}
        </p>
      ) : (
        <div className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
          <div data-check="latest">
            <CheckChanges events={latest.events} rules={rules} isNew={isNew} />
          </div>
          {earlier.length > 0 && (
            <details className="group/details border-t border-line">
              <summary className={SUMMARY}>
                <Chevron />
                {earlierCount} earlier {earlierCount === 1 ? 'change' : 'changes'}
              </summary>
              <div className="border-t border-line/70 bg-page/60">
                {earlier.map((c) => (
                  <div key={c.checkedAt} className="border-t border-line/70 first:border-t-0">
                    <p className="px-4 pt-2.5 text-caption font-medium text-muted">
                      Check of <When iso={c.checkedAt} />
                    </p>
                    <CheckChanges events={c.events} rules={rules} isNew={false} />
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </section>
  )
}

/** One check's alerts in sections: risk and exposure, rankings, data coverage, network activity. */
function CheckChanges({
  events,
  rules,
  isNew,
}: {
  events: AlertEvent[]
  rules: AlertRuleStatus[]
  isNew: boolean
}) {
  return (
    <div className="divide-y divide-line/70">
      {changeSections(events).map((section) => (
        <div key={section.id} className="py-1">
          <h4 className="px-4 pt-2 pb-0.5 text-caption font-medium text-muted">
            {SECTION_TITLE[section.id]}{' '}
            <span className="font-normal text-faint tabular-nums">{section.items.length}</span>
          </h4>
          <ul aria-label={SECTION_TITLE[section.id]} data-section={section.id}>
            {section.items.map((item) => (
              <Item key={itemKey(item)} item={item} rules={rules} isNew={isNew} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

function itemKey(item: ChangeItem): string {
  return item.type === 'network' ? `network-${item.group.events[0].id}` : item.event.id
}

function Item({
  item,
  rules,
  isNew,
}: {
  item: ChangeItem
  rules: AlertRuleStatus[]
  isNew: boolean
}) {
  if (item.type === 'network') return <NetworkRow group={item.group} isNew={isNew} />
  const rule = rules.find((r) => r.rule.id === item.event.rule_id)?.rule
  return <ChangeRow event={item.event} rule={rule} isNew={isNew} />
}

function KindChip({ kind, metric }: { kind: ChangeKind; metric?: AlertMetricView }) {
  return (
    <span
      title={KIND_HINT[kind]}
      className={`shrink-0 rounded-chip px-2 py-px text-caption ring-1 ring-inset ${TONE[KIND_TONE[kind]]}`}
    >
      {kindLabel(kind, metric)}
    </span>
  )
}

function ChangeRow({
  event,
  rule,
  isNew,
}: {
  event: AlertEvent
  rule: AlertRuleStatus['rule'] | undefined
  isNew: boolean
}) {
  const kind = changeKind(event)
  const s = spec(event.metric)
  const prev = event.previous ?? null
  const cur = event.current ?? null
  return (
    <li
      title={tooltip(event.message)}
      data-alert={event.id}
      data-new={isNew ? 'true' : undefined}
      data-kind={kind}
      className="grid gap-x-6 gap-y-1.5 px-4 py-2.5 sm:grid-cols-[minmax(0,1fr)_auto]"
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <KindChip kind={kind} metric={event.metric} />
          <span className="font-medium text-ink" data-hub>
            {event.hub_name}
          </span>
        </div>
        <p className="mt-1 text-meta text-ink-2">{explain(event, rule)}</p>
      </div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 sm:flex-col sm:items-end sm:text-right">
        <span className="text-caption text-muted">{metricLabel(event.metric)}</span>
        {showsValue(event) && (
          <span className="text-body tabular-nums text-ink" data-figure="value">
            {prev && <CellText cell={prev.cell} spec={s} coverage={false} />}
            {prev && cur && <Arrow />}
            {cur && <CellText cell={cur.cell} spec={s} coverage={false} />}
            <span className="ml-1 text-caption text-muted">
              {unitFor(cur ?? prev, event.metric)}
            </span>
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
      </div>
    </li>
  )
}

/** One hub addition or removal: a single row that opens to every alert it caused, per rule. */
function NetworkRow({ group, isNew }: { group: NetworkGroup; isNew: boolean }) {
  return (
    <li data-kind="network" data-network>
      <details className="group/event">
        <summary className="flex cursor-pointer items-start gap-2 px-4 py-2.5 focus-visible:-outline-offset-2">
          <span className="mt-1 text-muted">
            <Chevron group="event" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <KindChip kind="network" />
              <span className="font-medium text-ink" data-title>
                {group.title}
              </span>
            </span>
            <span className="mt-1 block text-meta text-ink-2" data-summary>
              {group.summary}. Values did not change.{' '}
              <span className="text-muted group-open/event:hidden">
                Show {group.events.length} {group.events.length === 1 ? 'alert' : 'alerts'}
              </span>
            </span>
          </span>
        </summary>
        <div className="space-y-2 px-4 pb-3 sm:pl-10">
          {group.byRule.map((r) => (
            <div key={r.ruleId}>
              <p className="text-caption font-medium text-muted">{r.ruleLabel}</p>
              <ul
                aria-label={r.ruleLabel}
                className="mt-1 divide-y divide-line/60 rounded-control border border-line/70"
              >
                {r.events.map((e) => (
                  <GroupLine key={e.id} event={e} isNew={isNew} />
                ))}
              </ul>
            </div>
          ))}
        </div>
      </details>
    </li>
  )
}

function GroupLine({ event, isNew }: { event: AlertEvent; isNew: boolean }) {
  const state = event.current ?? event.previous
  return (
    <li
      title={tooltip(event.message)}
      data-alert={event.id}
      data-new={isNew ? 'true' : undefined}
      className="flex items-baseline justify-between gap-x-3 px-3 py-1.5 text-meta"
    >
      <span className="min-w-0">
        <span className="font-medium text-ink" data-hub>
          {event.hub_name}
        </span>{' '}
        <span className="text-ink-2">{groupLine(event)}</span>
      </span>
      {state && (
        <span className="shrink-0 text-right tabular-nums text-ink-2">
          <CellText cell={state.cell} spec={spec(event.metric)} coverage={false} />
          <span className="ml-1 text-caption text-muted">{unitFor(state, event.metric)}</span>
        </span>
      )}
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

function RulePanel({
  status,
  alerts,
  lastCheckedAt,
}: {
  status: AlertRuleStatus
  alerts: number
  /** The page's last check: a rule checked then does not repeat the time. */
  lastCheckedAt: string | null
}) {
  const chip = ruleChip(status, alerts)
  const hubs = status.hubs ?? []
  const problem = ruleProblem(status)
  const coverage = coverageSummary(hubs)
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
            {status.last_checked_at && status.last_checked_at !== lastCheckedAt && (
              <When iso={status.last_checked_at} className="tabular-nums text-muted" />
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
      {coverage && <CoverageLine coverage={coverage} />}

      {hubs.length > 0 && status.metric ? (
        <details className="group/details border-t border-line/70">
          <summary className={SUMMARY}>
            <Chevron />
            <span className="group-open/details:hidden">
              Show current ranking ({hubs.length} hubs)
            </span>
            <span className="hidden group-open/details:inline">
              Hide current ranking ({hubs.length} hubs)
            </span>
          </summary>
          <RankingTable status={status} metric={status.metric} coverage={coverage} />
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

/** The ranking's coverage, stated once (D80): "84 of 90 days available — 6 days missing". */
function CoverageLine({ coverage }: { coverage: CoverageSummary }) {
  return (
    <div className="mx-4 mb-3 flex items-start gap-2 text-meta" data-coverage title={COVERAGE_WHY}>
      <Icon icon={TriangleAlert} size={14} className="mt-0.5 text-warn" />
      <p className="min-w-0">
        <span className="font-medium text-warn">{coverage.text}.</span>{' '}
        <span className="text-ink-2">
          {coverage.scope} {COVERAGE_WHY} {COVERAGE_RULE}
        </span>
      </p>
    </div>
  )
}

function RankingTable({
  status,
  metric,
  coverage,
}: {
  status: AlertRuleStatus
  metric: AlertMetricView
  coverage: CoverageSummary | null
}) {
  const s = spec(metric)
  const rows = rankingRows(status.hubs ?? [], coverage)
  return (
    <table className="w-full table-fixed text-body">
      <caption className="px-4 pb-1.5 text-left text-caption text-muted">
        Current ranking
        {status.last_good_at && (
          <>
            {' '}
            from the check of <When iso={status.last_good_at} />
          </>
        )}
      </caption>
      <thead className="text-left text-caption text-muted">
        <tr className="border-t border-line/70">
          <th className="w-14 py-1.5 pl-4 font-medium">Rank</th>
          <th className="px-2 py-1.5 font-medium">Hub</th>
          <th className="w-[46%] py-1.5 pr-4 text-right font-medium sm:w-[52%]">
            {withUnit(metricLabel(metric), metric.unit)}
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ hub, bar, tied, coverage: chip }) => (
          <tr key={hub.hub_id} className="border-t border-line/50">
            <td className="py-1.5 pl-4 tabular-nums text-ink-2">
              {hub.rank ?? '—'}
              {tied && <span className="text-caption text-muted"> tied</span>}
            </td>
            <td className="px-2 py-1.5 break-words text-ink">{hub.hub_name}</td>
            <td className="py-1.5 pr-4">
              <div className="flex items-center justify-end gap-2.5">
                {/* Decorative bar (aria-hidden): the exact value is beside it; no bar for missing data */}
                <span
                  aria-hidden="true"
                  className={`relative h-1.5 min-w-0 flex-1 overflow-hidden rounded-full ${
                    bar != null ? 'bg-subtle' : ''
                  }`}
                >
                  {bar != null && (
                    <span
                      className="absolute inset-y-0 left-0 rounded-full bg-accent/55"
                      style={{ width: `${(bar * 100).toFixed(2)}%` }}
                    />
                  )}
                </span>
                <span className="shrink-0 text-right tabular-nums text-ink" data-value>
                  <CellText cell={hub.cell} spec={s} coverage={chip} />
                </span>
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
