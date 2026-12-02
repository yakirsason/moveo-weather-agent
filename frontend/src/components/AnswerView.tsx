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
  // QA-05: hubs a ranking excluded are listed once per answer. When a table shows the same evidence, it
  // lists them (as "Not ranked" rows with reasons), so a chart of that evidence does not repeat the list.
  const tableEvidence = new Set(
    components.filter((c) => c.type === 'table').map((c) => c.evidence_id),
  )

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
          className="rounded-control border border-warn/25 bg-warn-soft px-4 py-3 text-body text-ink-2"
        >
          <p className="font-medium text-warn">Partial result</p>
          <p>
            {components.length > 0
              ? 'The analysis stopped early. The data retrieved so far is shown below without a written explanation.'
              : 'The analysis stopped early before any data could be shown.'}
          </p>
          {run.error && <p className="mt-1 text-warn">What failed: {run.error.message}</p>}
          {run.error?.retryable && onRetry && (
            <RetryButton onRetry={onRetry} busy={busy} tone="warn" />
          )}
        </div>
      )}
      {run.status === 'failed' && (
        <div
          role="alert"
          className="rounded-control border border-danger/25 bg-danger-soft px-4 py-3 text-body text-danger"
        >
          <p className="font-medium">The analysis could not be completed.</p>
          {run.error && <p className="mt-1 text-ink-2">{run.error.message}</p>}
          {run.error?.retryable && onRetry && (
            <RetryButton onRetry={onRetry} busy={busy} tone="danger" />
          )}
        </div>
      )}
      {run.premise_check && (
        <div className="rounded-control border border-accent/20 bg-accent-soft px-4 py-3 text-ink-2">
          <p className="mb-1 text-meta font-medium text-accent">Premise check</p>
          <MarkdownBlocks blocks={parseMarkdown(run.premise_check)} />
        </div>
      )}
      {lead.length > 0 && (
        <div className="text-prose text-ink">
          <MarkdownBlocks blocks={lead} />
        </div>
      )}
      {components.map((c, i) => (
        <ComponentView
          key={`${c.evidence_id}-${c.type}-${i}`}
          component={c}
          showExcluded={!tableEvidence.has(c.evidence_id)}
        />
      ))}
      {rest.length > 0 && (
        <div className="text-prose text-ink-2">
          <MarkdownBlocks blocks={rest} />
        </div>
      )}
      {caveats.length > 0 && (
        <div className="max-w-[72ch] text-body text-ink-2">
          <p className="text-meta font-medium text-muted">Caveats</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 marker:text-faint">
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
              className="rounded-control border border-line bg-surface px-3 py-1 text-meta text-ink-2 enabled:hover:border-accent/40 enabled:hover:bg-accent-soft enabled:hover:text-ink disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <div className="space-y-2 border-t border-line pt-3">
        <SourcesPanel sources={run.sources ?? []} />
        <LimitationsPanel limitations={run.limitations ?? []} />
        <TracePanel run={run} />
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => void copy()}
          className="rounded-control border border-line-strong bg-surface px-2.5 py-0.5 text-caption text-ink-2 hover:bg-subtle hover:text-ink"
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
  tone: 'warn' | 'danger'
}) {
  const cls =
    tone === 'danger'
      ? 'border-danger/30 text-danger hover:bg-danger-soft'
      : 'border-warn/30 text-warn hover:bg-warn-soft'
  return (
    <button
      type="button"
      disabled={busy}
      onClick={onRetry}
      className={`mt-2 rounded-control border bg-surface px-3 py-1 text-meta disabled:opacity-50 ${cls}`}
    >
      Retry
    </button>
  )
}
