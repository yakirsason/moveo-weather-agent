import type { ReactNode } from 'react'
import type { LimitationView, RunView, SourceRef, TraceEvent } from '../api/client'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="text-sm text-slate-600">
      <summary className="cursor-pointer select-none text-slate-500 hover:text-slate-700">
        {title}
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  )
}

/** Sources and periods: citation/attribution statements, dataset versions, access times, freshness. */
export function SourcesPanel({ sources }: { sources: SourceRef[] }) {
  if (sources.length === 0) return null
  return (
    <Section title={`Sources (${sources.length})`}>
      <ul className="space-y-3">
        {sources.map((s) => (
          <li key={`${s.name}-${s.dataset_version ?? ''}`}>
            <a className="text-sky-700 underline" href={s.url} target="_blank" rel="noreferrer">
              {s.name}
            </a>
            {s.dataset_version && <span> · version {s.dataset_version}</span>}
            {s.accessed_at && <span> · retrieved {new Date(s.accessed_at).toLocaleString()}</span>}
            {s.stale && (
              <span className="ml-1 rounded bg-amber-50 px-1.5 text-xs text-amber-800">
                cached copy (source unavailable)
              </span>
            )}
            <p className="mt-1 text-xs text-slate-500">{s.attribution_text}</p>
          </li>
        ))}
      </ul>
    </Section>
  )
}

/** Canonical place for methodological limitations (QA-05). */
export function LimitationsPanel({ limitations }: { limitations: LimitationView[] }) {
  if (limitations.length === 0) return null
  return (
    <Section title={`Limitations (${limitations.length})`}>
      <ul className="list-disc space-y-1 pl-5">
        {limitations.map((l) => (
          <li key={l.code}>{l.text}</li>
        ))}
      </ul>
    </Section>
  )
}

function eventLabel(e: TraceEvent): string {
  return `${e.kind.replace('_', ' ')}${e.name ? ` ${e.name}` : ''}`
}

/** Analysis Trace: ordered events with status and duration, plus usage. */
export function TracePanel({ run }: { run: RunView }) {
  const events = run.trace?.events ?? []
  if (events.length === 0) return null
  const usage = run.trace?.usage
  const duration = run.trace?.duration_ms
  return (
    <Section
      title={`Analysis trace (${events.length} steps${duration != null ? `, ${(duration / 1000).toFixed(1)} s` : ''})`}
    >
      <ol className="space-y-1 font-mono text-xs">
        {events.map((e) => (
          <li key={e.seq} className={e.status === 'ok' ? '' : 'text-amber-800'}>
            {e.seq}. {eventLabel(e)} · {e.status}
            {e.evidence_id ? ` → ${e.evidence_id}` : ''}
            {e.duration_ms != null ? ` · ${e.duration_ms} ms` : ''}
            {e.detail && e.status !== 'ok' && (
              <span className="block pl-4 whitespace-pre-wrap text-slate-500">{e.detail}</span>
            )}
          </li>
        ))}
      </ol>
      {usage && (
        <p className="mt-2 text-xs text-slate-500">
          {usage.model_id} · {usage.requests} model requests · {usage.input_tokens} in /{' '}
          {usage.output_tokens} out tokens
          {usage.cost_usd != null && ` · $${usage.cost_usd.toFixed(4)}`}
        </p>
      )}
    </Section>
  )
}
