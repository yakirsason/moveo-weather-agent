import {
  Check,
  ChevronRight,
  Contrast,
  History,
  RotateCcw,
  TriangleAlert,
  X,
  type LucideIcon,
} from 'lucide-react'
import type { RunView, Schemas, TraceEvent } from '../api/client'
import { selfCorrections, traceCounts } from '../trace'
import { argumentSummary, traceNames, type TraceNames } from '../traceSummary'
import { Icon } from './Icon'
import { Section } from './SourcesPanel'

// Analysis Trace (D15, QA-09/11/13, D44). A technical log of what the run actually did, collapsed by default
// and secondary to the answer: each step with its outcome, duration, the actual tool arguments, where the data
// came from (cache, source requests, retries) and reuse of earlier evidence. Anything other than a plain
// success is marked with a status word and an icon (never colour alone). Model tokens and the estimated cost
// are hidden from the main view (D44) and kept in the collapsed "Usage details" inside the trace.
//
// Self-correction (M12, D74; derived in trace.ts): a rejected answer or rejected tool arguments that were fixed
// within a run that completed. It reads as a "self-correction" in a neutral tone, and the rejection reason
// stays visible. A rejection nothing fixed, or one in a partial or failed run, stays a warning; errors and
// failures (source failures, run_error, model errors) always stay errors. Nothing is hidden.

type SourceRequest = Schemas['SourceRequestTelemetry']
type TraceCache = Schemas['TraceCache']

const SOURCE_NAMES: Record<string, string> = {
  fema_nri: 'FEMA NRI',
  openmeteo_archive: 'Open-Meteo',
}

const ERROR_TEXT: Record<string, string> = {
  SOURCE_TIMEOUT: 'timed out',
  SOURCE_RATE_LIMITED: 'rate limited',
  SOURCE_UNAVAILABLE: 'unavailable',
  SOURCE_REJECTED: 'rejected the request',
  SOURCE_INVALID_RESPONSE: 'unusable response',
  SOURCE_DEADLINE: 'out of time',
}

type Look = { word: string; icon: LucideIcon; tone: string }

const STATUS: Record<TraceEvent['status'], Look> = {
  ok: { word: '', icon: Check, tone: 'text-muted' },
  reused: { word: 'reused', icon: History, tone: 'text-accent' },
  partial: { word: 'partial', icon: Contrast, tone: 'text-warn' },
  rejected: { word: 'rejected', icon: TriangleAlert, tone: 'text-warn' },
  failed: { word: 'failed', icon: X, tone: 'text-danger' },
  error: { word: 'error', icon: X, tone: 'text-danger' },
}

const CORRECTED: Look = { word: 'self-correction', icon: RotateCcw, tone: 'text-accent' }

/** "1 step", "2 steps". */
function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function seconds(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

function sourceName(source: string | null | undefined): string {
  return source ? (SOURCE_NAMES[source] ?? source) : 'source'
}

function stepLabel(e: TraceEvent): string {
  switch (e.kind) {
    case 'model_request':
      return 'Model request'
    case 'tool_call':
      return `Tool ${e.name ?? ''}`.trim()
    case 'tool_validation':
      return `Tool arguments ${e.name ?? ''}`.trim()
    case 'output_repair':
      return 'Answer check'
    case 'fallback':
      return 'Fallback model'
    case 'run_error':
      return 'Run stopped'
    default:
      return e.kind
  }
}

/** How the step's data was obtained: "cached", "2 cached", "1 fetched", "stale copy". */
function dataOrigin(e: TraceEvent): string[] {
  const out: string[] = []
  const c: TraceCache | null | undefined = e.cache
  if (c) {
    const fetched = c.misses + c.expired
    if (c.hits > 0 && fetched === 0 && c.stale_served === 0) out.push('cached')
    else {
      if (c.hits > 0) out.push(`${c.hits} cached`)
      if (fetched > 0) out.push(`${fetched} fetched`)
    }
    if (c.stale_served > 0) out.push(`${c.stale_served} stale copy`)
    if (c.deduplicated > 0) out.push(`${c.deduplicated} shared`)
  }
  return out
}

function requestText(r: SourceRequest): string {
  const name = sourceName(r.source)
  const attempts = r.retries?.length
    ? `${plural(r.attempts, 'attempt')} (${r.retries.length} ${r.retries.length === 1 ? 'retry' : 'retries'})`
    : null
  const outcome = r.ok
    ? null
    : `failed: ${ERROR_TEXT[r.error_code ?? ''] ?? r.error_code ?? 'error'}`
  return [name, attempts, outcome, seconds(r.duration_ms)].filter(Boolean).join(', ')
}

function Step({
  e,
  index,
  corrected,
  names,
}: {
  e: TraceEvent
  index: number
  corrected: boolean
  names: TraceNames
}) {
  const status = corrected ? CORRECTED : (STATUS[e.status] ?? STATUS.error)
  const origin = dataOrigin(e)
  const requests = e.source_requests ?? []
  const problem = e.status !== 'ok' && e.status !== 'reused' && !corrected
  return (
    <li className="grid grid-cols-[1.25rem_1fr_auto] gap-x-2 py-1.5">
      <span className="flex justify-center pt-[3px]">
        <Icon icon={status.icon} size={14} className={status.tone} />
      </span>
      <div className="min-w-0">
        <p className="text-ink-2">
          <span className="sr-only">{index}. </span>
          {stepLabel(e)}
          {status.word && <span className={`ml-1 ${status.tone}`}> {status.word}</span>}
          {e.kind === 'model_request' && e.detail && e.status === 'ok' && (
            <span className="ml-1 text-muted"> {e.detail}</span>
          )}
          {e.evidence_id && <span className="ml-1 text-muted"> → {e.evidence_id}</span>}
        </p>
        {/* D74 U17: a readable line of what the tool was asked; the actual arguments (QA-09) stay one
            click away under "Details". */}
        {e.arguments && (
          <ToolArguments summary={argumentSummary(e.name, e.arguments, names)} raw={e.arguments} />
        )}
        {(origin.length > 0 || requests.length > 0) && (
          <p className="mt-0.5 flex flex-wrap gap-x-3 text-caption text-muted">
            {origin.map((o) => (
              <span key={o} className="rounded-chip bg-subtle px-1.5">
                {o}
              </span>
            ))}
            {requests.map((r, i) => (
              <span
                key={i}
                className={r.ok ? undefined : 'text-danger'}
                title={r.retries?.map((x) => `attempt ${x.attempt}: ${x.detail}`).join('\n')}
              >
                {requestText(r)}
              </span>
            ))}
          </p>
        )}
        {e.detail && corrected && (
          <p className="mt-0.5 text-caption whitespace-pre-wrap text-muted">
            Rejected, then corrected within the run: {e.detail}
          </p>
        )}
        {e.detail &&
          !corrected &&
          e.kind !== 'model_request' &&
          (problem || (e.warnings ?? []).length > 0) && (
            <p
              className={`mt-0.5 text-caption whitespace-pre-wrap ${problem ? status.tone : 'text-muted'}`}
            >
              {e.detail}
            </p>
          )}
        {e.detail && e.kind === 'model_request' && e.status !== 'ok' && (
          <p className={`mt-0.5 text-caption whitespace-pre-wrap ${status.tone}`}>{e.detail}</p>
        )}
      </div>
      <span className="text-right text-caption tabular-nums text-muted">
        {e.duration_ms != null ? seconds(e.duration_ms) : ''}
      </span>
    </li>
  )
}

function ToolArguments({ summary, raw }: { summary: string | null; raw: string }) {
  return (
    <div className="mt-0.5 text-caption text-muted">
      {summary && <p className="text-ink-2">{summary}</p>}
      <details className="group/args">
        <summary className="flex w-fit select-none items-center gap-1 hover:text-ink">
          <Icon
            icon={ChevronRight}
            size={14}
            className="transition-transform group-open/args:rotate-90"
          />
          Details
        </summary>
        <p className="mt-0.5 pl-[18px] font-mono break-all" title="Tool arguments">
          {raw}
        </p>
      </details>
    </div>
  )
}

/** D44: model, requests, tokens and the estimated cost, kept out of the main view. */
function UsageDetails({ run }: { run: RunView }) {
  const usage = run.trace?.usage
  const requests = (run.trace?.events ?? []).filter(
    (e) => e.kind === 'model_request' && e.input_tokens != null,
  )
  if (!usage) return null
  return (
    <details className="group/usage mt-2 text-caption text-muted">
      <summary className="flex w-fit cursor-pointer select-none items-center gap-1 hover:text-ink">
        <Icon
          icon={ChevronRight}
          size={14}
          className="transition-transform group-open/usage:rotate-90"
        />
        Usage details
      </summary>
      <div className="mt-1 space-y-0.5 pl-3 tabular-nums">
        <p>
          {usage.model_id ?? 'model'}, {plural(usage.requests, 'model request')},{' '}
          {usage.input_tokens.toLocaleString('en-US')} input and{' '}
          {usage.output_tokens.toLocaleString('en-US')} output tokens
        </p>
        <p>
          Estimated cost:{' '}
          {usage.cost_usd != null ? `$${usage.cost_usd.toFixed(4)}` : 'not priced for this model'}
        </p>
        {requests.length > 1 && (
          <ol className="list-decimal pl-5">
            {requests.map((e) => (
              <li key={e.seq}>
                {e.input_tokens?.toLocaleString('en-US')} in,{' '}
                {e.output_tokens?.toLocaleString('en-US')} out
              </li>
            ))}
          </ol>
        )}
      </div>
    </details>
  )
}

/** The collapsible Analysis Trace of one run. */
export function AnalysisTrace({ run }: { run: RunView }) {
  const events = run.trace?.events ?? []
  if (events.length === 0) return null
  const duration = run.trace?.duration_ms
  const corrected = selfCorrections(events, run)
  const names = traceNames(run.components ?? [])
  const { corrections, issues } = traceCounts(events, run)
  const meta = [
    plural(events.length, 'step'),
    duration != null ? seconds(duration) : null,
    corrections > 0 ? plural(corrections, 'self-correction') : null,
    issues > 0 ? plural(issues, 'issue') : null,
  ]
    .filter(Boolean)
    .join(', ')
  return (
    <Section title="Analysis trace" meta={meta}>
      <ol className="divide-y divide-line/70 py-0.5 text-meta">
        {events.map((e, i) => (
          <Step key={e.seq} e={e} index={i + 1} corrected={corrected[i]} names={names} />
        ))}
      </ol>
      <UsageDetails run={run} />
    </Section>
  )
}
