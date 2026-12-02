import { useState } from 'react'
import type { RunView } from '../api/client'
import { answerAsText } from '../copyText'
import { parseMarkdown, splitLead } from '../markdown'
import { ComponentView } from './ComponentView'
import { MarkdownBlocks } from './Markdown'
import { LimitationsPanel, SourcesPanel, TracePanel } from './SourcesPanel'

type Props = {
  run: RunView
  onSuggestion?: (text: string) => void
  onRetry?: () => void
  busy?: boolean
}

/** One assistant answer. Visual hierarchy (QA-06): status, premise check and the direct answer first, then
 * the validated components, then the supporting explanation, then caveats, follow-ups and the expandable
 * sources, limitations and trace. */
export function AnswerView({ run, onSuggestion, onRetry, busy }: Props) {
  const [copied, setCopied] = useState(false)
  const components = run.components ?? []
  const caveats = run.caveats ?? []
  const suggestions = run.suggestions ?? []
  const { lead, rest } = splitLead(run.answer_markdown ? parseMarkdown(run.answer_markdown) : [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(answerAsText(run))
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  return (
    <article className="space-y-4">
      {run.status === 'partial' && (
        <div
          role="status"
          className="rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
        >
          <p className="font-medium">Partial result</p>
          <p>
            {components.length > 0
              ? 'The analysis stopped early. The data retrieved so far is shown below without a written explanation.'
              : 'The analysis stopped early before any data could be shown.'}
          </p>
          {run.error && <p className="mt-1 text-amber-800">What failed: {run.error.message}</p>}
          {run.error?.retryable && onRetry && (
            <RetryButton onRetry={onRetry} busy={busy} tone="amber" />
          )}
        </div>
      )}
      {run.status === 'failed' && (
        <div
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900"
        >
          <p className="font-medium">The analysis could not be completed.</p>
          {run.error && <p className="mt-1 text-red-800">{run.error.message}</p>}
          {run.error?.retryable && onRetry && (
            <RetryButton onRetry={onRetry} busy={busy} tone="red" />
          )}
        </div>
      )}
      {run.premise_check && (
        <div className="rounded-md border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-sky-700">
            Premise check
          </p>
          <MarkdownBlocks blocks={parseMarkdown(run.premise_check)} />
        </div>
      )}
      {lead.length > 0 && (
        <div className="text-slate-900">
          <MarkdownBlocks blocks={lead} />
        </div>
      )}
      {components.map((c, i) => (
        <ComponentView key={`${c.evidence_id}-${c.type}-${i}`} component={c} />
      ))}
      {rest.length > 0 && (
        <div className="text-slate-700">
          <MarkdownBlocks blocks={rest} />
        </div>
      )}
      {caveats.length > 0 && (
        <div className="text-sm text-slate-600">
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Caveats</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {caveats.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </div>
      )}
      {suggestions.length > 0 && onSuggestion && (
        <div className="flex flex-wrap gap-2" aria-label="Suggested follow-up questions">
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              disabled={busy}
              onClick={() => onSuggestion(s)}
              className="rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-sm text-sky-800 hover:border-sky-300 disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <div className="space-y-2 border-t border-slate-200 pt-3">
        <SourcesPanel sources={run.sources ?? []} />
        <LimitationsPanel limitations={run.limitations ?? []} />
        <TracePanel run={run} />
      </div>
      <div className="flex gap-3 text-xs">
        <button
          type="button"
          onClick={() => void copy()}
          className="text-slate-500 hover:text-slate-800"
        >
          {copied ? 'Copied' : 'Copy answer'}
        </button>
      </div>
    </article>
  )
}

function RetryButton({
  onRetry,
  busy,
  tone,
}: {
  onRetry: () => void
  busy?: boolean
  tone: 'amber' | 'red'
}) {
  const cls =
    tone === 'red'
      ? 'border-red-300 text-red-800 hover:bg-red-100'
      : 'border-amber-300 text-amber-900 hover:bg-amber-100'
  return (
    <button
      type="button"
      disabled={busy}
      onClick={onRetry}
      className={`mt-2 rounded-md border bg-white px-3 py-1 text-sm disabled:opacity-50 ${cls}`}
    >
      Retry
    </button>
  )
}
