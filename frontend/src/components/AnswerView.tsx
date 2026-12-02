import type { RunView } from '../api/client'
import { DataTable } from './DataTable'
import { Markdown } from './Markdown'

const STATUS_NOTE: Partial<Record<RunView['status'], string>> = {
  partial:
    'Partial result: the analysis stopped early. Tables below show the data retrieved so far.',
  failed: 'The analysis could not be completed.',
}

export function AnswerView({ run }: { run: RunView }) {
  const components = run.components ?? []
  const caveats = run.caveats ?? []
  const limitations = run.limitations ?? []
  const sources = run.sources ?? []
  const events = run.trace?.events ?? []
  const durationMs = run.trace?.duration_ms
  const note = STATUS_NOTE[run.status]

  return (
    <article className="space-y-4">
      {note && (
        <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p>{note}</p>
          {run.error && <p className="mt-1 text-amber-800">{run.error.message}</p>}
        </div>
      )}
      {run.premise_check && (
        <div className="rounded-md border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          <Markdown text={run.premise_check} />
        </div>
      )}
      {run.answer_markdown && <Markdown text={run.answer_markdown} />}
      {components.map((table, i) => (
        <DataTable key={`${table.evidence_id}-${i}`} table={table} />
      ))}
      {caveats.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600">
          {caveats.map((c, i) => (
            <li key={i}>{c}</li>
          ))}
        </ul>
      )}
      {limitations.length > 0 && (
        <details className="text-sm text-slate-600">
          <summary className="cursor-pointer text-slate-500">
            Limitations ({limitations.length})
          </summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {limitations.map((l) => (
              <li key={l.code}>{l.text}</li>
            ))}
          </ul>
        </details>
      )}
      {sources.length > 0 && (
        <details className="text-sm text-slate-600">
          <summary className="cursor-pointer text-slate-500">Sources</summary>
          <ul className="mt-2 space-y-2">
            {sources.map((s) => (
              <li key={`${s.name}-${s.dataset_version ?? ''}`}>
                <a className="text-sky-700 underline" href={s.url} target="_blank" rel="noreferrer">
                  {s.name}
                </a>
                {s.dataset_version && <span> · {s.dataset_version}</span>}
                {s.accessed_at && (
                  <span> · retrieved {new Date(s.accessed_at).toLocaleDateString()}</span>
                )}
                <p className="mt-1 text-xs text-slate-500">{s.attribution_text}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
      {events.length > 0 && (
        <details className="text-xs text-slate-500">
          <summary className="cursor-pointer">
            Analysis steps ({events.length}
            {durationMs != null && `, ${(durationMs / 1000).toFixed(1)} s`})
          </summary>
          <ol className="mt-2 space-y-1 font-mono">
            {events.map((e) => (
              <li key={e.seq}>
                {e.seq}. {e.kind}
                {e.name ? ` ${e.name}` : ''} · {e.status}
                {e.evidence_id ? ` → ${e.evidence_id}` : ''}
                {e.duration_ms != null ? ` · ${e.duration_ms} ms` : ''}
              </li>
            ))}
          </ol>
        </details>
      )}
    </article>
  )
}
