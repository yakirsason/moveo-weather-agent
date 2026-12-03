// Alerts (D70, bonus A1; architecture §9.6). Deterministic rule checks from backend/alerts.json: one metric
// over a set of hubs per rule (never a merged score, D8), recomputed by the engine with no AI model.
// Layout (chosen to match the Hubs view; dashboard-design "monitor" order): a header with the one action
// ("Check now"), then one panel per rule: its last check (status chip + time), the latest alerts for that rule
// (what changed, before -> after), and the last good snapshot behind a disclosure.
// Numbers: every value is a Cell from the backend snapshot, formatted only by format.ts (CellText); missing
// data is a status chip, never 0 (D10). Alerts raised by the check just run are highlighted.
import { useCallback, useEffect, useState } from 'react'
import { ChevronRight, CircleCheck, RefreshCw, TriangleAlert } from 'lucide-react'
import {
  api,
  isNetworkError,
  type AlertChange,
  type AlertEvent,
  type AlertHubState,
  type AlertMetricView,
  type AlertRuleStatus,
  type AlertsView as AlertsData,
} from '../api/client'
import { Icon } from '../components/Icon'
import { CellText } from '../components/StatusBadge'
import { dateRange, metricLabel } from '../display'
import type { NumberSpec } from '../format'
import { activityLabel, activityTitle } from '../time'

const PRIMARY =
  'inline-flex items-center gap-1.5 rounded-full bg-accent px-3 py-1.5 text-body font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40'
const BUTTON =
  'rounded-full border border-line-strong bg-surface px-2 py-0.5 text-caption text-ink-2 hover:bg-subtle hover:text-ink disabled:opacity-40'

/** "Freezing days" + "days" reads "Freezing days", not "Freezing days days". */
function withUnit(label: string, unit: string): string {
  return label.toLowerCase().endsWith(unit.toLowerCase()) ? label : `${label}, ${unit}`
}

/** The backend message is ASCII (CLI logs); the tooltip uses the UI's arrow. */
function tooltip(message: string): string {
  return message.replaceAll(' -> ', ' → ')
}

const CHANGE_LABEL: Record<AlertChange, string> = {
  rank: 'Rank',
  value: 'Value',
  status: 'Status',
  revision: 'Revision',
  coverage: 'Coverage',
  joined: 'Joined',
  left: 'Left',
}

const CHANGE_HINT: Record<AlertChange, string> = {
  rank: 'The rank among the rule’s hubs changed',
  value: 'The displayed value changed',
  status: 'The data status changed (missing data is never 0)',
  revision: 'The hub was renamed, relocated or restored (new revision)',
  coverage: 'Observed days changed: a change in data coverage, not in risk',
  joined: 'The hub entered the rule’s hubs (added or restored)',
  left: 'The hub left the rule’s hubs (archived)',
}

// Coverage is a data-quality note (warn); everything else is a neutral fact about the change.
const CHANGE_STYLE: Partial<Record<AlertChange, string>> = {
  coverage: 'bg-warn-soft text-warn ring-warn/25',
}

type CheckState =
  | { state: 'idle' }
  | { state: 'running' }
  | { state: 'done'; rules: number; alerts: number; incomplete: number; ids: Set<string> }
  | { state: 'failed'; message: string }

function errorText(err: unknown): string {
  if (isNetworkError(err))
    return 'The server could not be reached. Check that the backend is running.'
  return err instanceof Error ? err.message : String(err)
}

function spec(metric: AlertMetricView): NumberSpec {
  const { decimals, significant_digits, min_decimals, display_floor } = metric // D79 display rule
  return { decimals, significant_digits, min_decimals, display_floor }
}

/** Metric, unit, effective period and hub scope of the last good check. Before the first check there is no
 * column yet and the rule label already says the rest, so there is no subtitle. */
function ruleSubtitle(metric: AlertMetricView, status: AlertRuleStatus): string {
  const parts = [withUnit(metricLabel(metric), metric.unit)]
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
      const result = await api.checkAlerts()
      setCheck({
        state: 'done',
        rules: result.rules.length,
        alerts: result.events?.length ?? 0,
        incomplete: result.rules.filter(
          (r) => r.last_status === 'incomplete' || r.last_status === 'error',
        ).length,
        ids: new Set((result.events ?? []).map((e) => e.id)),
      })
      await load()
    } catch (err) {
      setCheck({ state: 'failed', message: errorText(err) })
    }
  }

  const running = check.state === 'running'
  const rules = data?.rules ?? []
  const events = data?.events ?? []
  const fresh = check.state === 'done' ? check.ids : new Set<string>()

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-title font-semibold text-ink">Alerts</h2>
          <p className="mt-0.5 text-meta text-muted">
            Rule checks recomputed from the source data, without the AI model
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

      {check.state === 'done' && (
        <p
          role="status"
          className={`flex items-center gap-2 rounded-control border px-3 py-2 text-body ${
            check.incomplete
              ? 'border-warn/20 bg-warn-soft text-warn'
              : 'border-ok/20 bg-ok-soft text-ok'
          }`}
        >
          <Icon icon={check.incomplete ? TriangleAlert : CircleCheck} />
          Checked {check.rules} {check.rules === 1 ? 'rule' : 'rules'}:{' '}
          {check.alerts === 0
            ? 'no new alerts'
            : `${check.alerts} new ${check.alerts === 1 ? 'alert' : 'alerts'}`}
          {check.incomplete > 0 && `, ${check.incomplete} not compared`}.
        </p>
      )}
      {check.state === 'failed' && <ErrorNote text={`The check did not run: ${check.message}`} />}

      {loadError && (
        <div className="space-y-2">
          <ErrorNote text={`Alerts could not be loaded: ${loadError}`} />
          <button type="button" className={BUTTON} onClick={() => void load()}>
            Retry
          </button>
        </div>
      )}
      {!data && !loadError && (
        <div className="space-y-3" aria-busy="true">
          <span className="sr-only">Loading alerts…</span>
          {[0, 1].map((i) => (
            <div key={i} className="h-28 rounded-panel bg-subtle" />
          ))}
        </div>
      )}
      {data && rules.length === 0 && (
        <p className="rounded-panel border border-dashed border-line-strong px-4 py-6 text-center text-body text-muted">
          No alert rules are configured. Add rules to backend/alerts.json and restart the backend.
        </p>
      )}
      {rules.map((status) => (
        <RulePanel
          key={status.rule.id}
          status={status}
          events={events.filter((e) => e.rule_id === status.rule.id)}
          fresh={fresh}
        />
      ))}
    </div>
  )
}

function ErrorNote({ text }: { text: string }) {
  return (
    <p
      role="alert"
      className="rounded-control border border-danger/20 bg-danger-soft px-3 py-2 text-body text-danger"
    >
      {text}
    </p>
  )
}

// Inside an overflow-hidden card the focus ring is drawn inset, so the card edge never clips it.
const SUMMARY =
  'group/summary flex cursor-pointer items-center gap-1.5 px-4 py-2 text-muted hover:text-ink focus-visible:-outline-offset-2'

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

const EMPTY_TEXT: Record<string, string> = {
  none: 'Not checked yet. The first check stores a baseline; later checks report changes.',
  baseline: 'Baseline set. Later checks report changes in value, rank, status or revision.',
  ok: 'No alerts. Values and ranks match the last good snapshot.',
  incomplete: 'No alerts. The last check could not be compared.',
  error: 'No alerts. The rule could not be evaluated.',
}

const STATUS_CHIP: Record<string, { text: string; style: string }> = {
  baseline: { text: 'Baseline set', style: 'bg-accent-soft text-accent ring-accent/20' },
  ok: { text: 'Checked', style: 'bg-ok-soft text-ok ring-ok/25' },
  incomplete: { text: 'Not compared', style: 'bg-warn-soft text-warn ring-warn/25' },
  error: { text: 'Error', style: 'bg-danger-soft text-danger ring-danger/25' },
}

function RulePanel({
  status,
  events,
  fresh,
}: {
  status: AlertRuleStatus
  events: AlertEvent[]
  fresh: Set<string>
}) {
  const chip = status.last_status ? STATUS_CHIP[status.last_status] : null
  const dimension =
    status.metric?.dimension === 'physical_asset_risk'
      ? 'Physical asset risk'
      : 'Disruption exposure'
  const hubs = status.hubs ?? []
  // Events arrive newest check first, each check in the checker's order. The alerts of the rule's most recent
  // check with alerts are always shown in full; older checks are behind a disclosure with their count.
  const latestAt = events[0]?.checked_at
  const latest = events.filter((e) => e.checked_at === latestAt)
  const earlier = events.filter((e) => e.checked_at !== latestAt)
  const headingId = `alert-rule-${status.rule.id}`
  return (
    <section
      aria-labelledby={headingId}
      className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel"
    >
      <header className="flex flex-wrap items-start justify-between gap-3 px-4 pt-3 pb-2.5">
        <div className="min-w-0">
          <h3 id={headingId} className="text-body font-semibold text-ink">
            {status.rule.label}
          </h3>
          {status.metric && (
            <p className="mt-0.5 text-caption text-muted">
              <span className="text-ink-2">{dimension}</span> ·{' '}
              {ruleSubtitle(status.metric, status)}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2 text-caption">
          {chip ? (
            <span className={`rounded-chip px-1.5 py-px ring-1 ring-inset ${chip.style}`}>
              {chip.text}
            </span>
          ) : (
            <span className="rounded-chip bg-subtle px-1.5 py-px text-ink-2">Not checked</span>
          )}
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
      </header>

      {(status.last_status === 'incomplete' || status.last_status === 'error') &&
        status.last_detail && (
          <p
            className={`mx-4 mb-2.5 rounded-control px-3 py-2 text-meta ${
              status.last_status === 'error'
                ? 'bg-danger-soft text-danger'
                : 'bg-warn-soft text-warn'
            }`}
          >
            {status.last_detail}
          </p>
        )}

      <div className="border-t border-line/70">
        {latest.length > 0 ? (
          <ul aria-label={`Alerts for ${status.rule.label}`}>
            {latest.map((event) => (
              <EventRow key={event.id} event={event} fresh={fresh.has(event.id)} />
            ))}
          </ul>
        ) : (
          <p className="px-4 py-3 text-meta text-muted">
            {EMPTY_TEXT[status.last_status ?? 'none']}
          </p>
        )}
      </div>

      {earlier.length > 0 && (
        <details className="group/details border-t border-line/70 text-meta">
          <summary className={SUMMARY}>
            <Chevron />
            {earlier.length} earlier {earlier.length === 1 ? 'alert' : 'alerts'}
          </summary>
          <ul aria-label={`Earlier alerts for ${status.rule.label}`}>
            {earlier.map((event) => (
              <EventRow key={event.id} event={event} fresh={false} />
            ))}
          </ul>
        </details>
      )}

      {hubs.length > 0 && status.metric && (
        <details className="group/details border-t border-line/70 text-meta">
          <summary className={SUMMARY}>
            <Chevron />
            Last good snapshot ({hubs.length} hubs)
          </summary>
          <SnapshotTable hubs={hubs} metric={status.metric} />
        </details>
      )}
    </section>
  )
}

function rankText(state: AlertHubState | null | undefined): string {
  if (!state) return '—'
  return state.rank != null ? `#${state.rank}` : 'Not ranked'
}

function EventRow({ event, fresh }: { event: AlertEvent; fresh: boolean }) {
  const s = spec(event.metric)
  const prev = event.previous ?? null
  const cur = event.current ?? null
  const showsRank = event.changes.some((c) => ['rank', 'joined', 'left', 'coverage'].includes(c))
  const showsValue = event.changes.some((c) =>
    ['value', 'status', 'coverage', 'joined', 'left'].includes(c),
  )
  return (
    <li
      title={tooltip(event.message)}
      data-new={fresh ? 'true' : undefined}
      className={`grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-1 border-t border-line/50 px-4 py-2 text-body first:border-t-0 sm:grid-cols-[11rem_minmax(0,1fr)_auto] ${
        fresh ? 'bg-accent-soft' : ''
      }`}
    >
      <span className="truncate font-medium text-ink">{event.hub_name}</span>
      <span className="col-span-2 row-start-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 sm:col-span-1 sm:row-start-auto">
        <span className="flex gap-1">
          {event.changes.map((c) => (
            <span
              key={c}
              title={CHANGE_HINT[c]}
              className={`rounded-chip px-1.5 py-px text-caption ring-1 ring-inset ${
                CHANGE_STYLE[c] ?? 'bg-subtle text-ink-2 ring-line'
              }`}
            >
              {CHANGE_LABEL[c]}
            </span>
          ))}
        </span>
        {showsRank && (
          <span className="tabular-nums text-ink-2">
            {prev && cur ? (
              <>
                {rankText(prev)} <Arrow /> {rankText(cur)}
              </>
            ) : cur ? (
              rankText(cur)
            ) : (
              `was ${rankText(prev)}`
            )}
          </span>
        )}
        {showsValue && (
          <span className="tabular-nums text-ink">
            {prev && <CellText cell={prev.cell} spec={s} coverage={false} />}
            {prev && cur && <Arrow />}
            {cur && <CellText cell={cur.cell} spec={s} coverage={false} />}
            <span className="ml-1 text-caption text-muted">{event.metric.unit}</span>
          </span>
        )}
        {event.changes.includes('revision') && prev && cur && (
          <span className="tabular-nums text-ink-2">
            Revision {prev.revision} <Arrow /> {cur.revision}
          </span>
        )}
        {event.changes.includes('coverage') && prev?.cell.coverage && cur?.cell.coverage && (
          <span className="tabular-nums text-warn">
            {prev.cell.coverage.valid_days}/{prev.cell.coverage.expected_days} <Arrow />{' '}
            {cur.cell.coverage.valid_days}/{cur.cell.coverage.expected_days} days
          </span>
        )}
      </span>
      <time
        dateTime={event.checked_at}
        title={activityTitle(event.checked_at)}
        className="text-right text-caption tabular-nums text-muted"
      >
        {activityLabel(event.checked_at)}
      </time>
    </li>
  )
}

function Arrow() {
  return (
    <span aria-label="to" className="mx-0.5 text-faint">
      →
    </span>
  )
}

function SnapshotTable({ hubs, metric }: { hubs: AlertHubState[]; metric: AlertMetricView }) {
  const s = spec(metric)
  return (
    <table className="w-full text-body">
      <thead className="text-left text-caption text-muted">
        <tr className="border-t border-line/70">
          <th className="w-16 py-1.5 pl-4 font-medium">Rank</th>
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
            <td className="px-3 py-1.5 text-ink">{h.hub_name}</td>
            <td className="py-1.5 pr-4 text-right tabular-nums text-ink">
              <CellText cell={h.cell} spec={s} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
