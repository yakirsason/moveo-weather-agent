import { useState } from 'react'
import { Check, Copy } from 'lucide-react'
import type { RunView } from '../api/client'
import { answerAsText } from '../copyText'
import { parseMarkdown, splitLead } from '../markdown'
import { ComponentView } from './ComponentView'
import { MarkdownBlocks } from './Markdown'
import { AnalysisTrace } from './AnalysisTrace'
import { Icon } from './Icon'
import { LimitationsPanel, SourcesPanel } from './SourcesPanel'
import { StatusBanner } from './StatusBanner'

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
      <StatusBanner run={run} onRetry={onRetry} busy={busy} />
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
          <ul className="mt-1 list-disc space-y-1 ps-5 marker:text-faint">
            {caveats.map((c, i) => (
              <li key={i} dir="auto">
                {c}
              </li>
            ))}
          </ul>
        </div>
      )}
      {suggestions.length > 0 && onSuggestion && (
        <div
          role="group"
          aria-label="Suggested follow-up questions"
          className="flex flex-wrap gap-2"
        >
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              disabled={busy}
              onClick={() => onSuggestion(s)}
              dir="auto"
              className="rounded-full border border-line bg-surface px-3 py-1 text-start text-meta text-ink-2 enabled:hover:border-accent/40 enabled:hover:bg-accent-soft enabled:hover:text-ink disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <div className="space-y-2 border-t border-line pt-3">
        <SourcesPanel sources={run.sources ?? []} />
        <LimitationsPanel limitations={run.limitations ?? []} />
        <AnalysisTrace run={run} />
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => void copy()}
          className="flex items-center gap-1.5 rounded-full border border-line-strong bg-surface px-2.5 py-0.5 text-caption text-ink-2 hover:bg-subtle hover:text-ink"
        >
          <Icon icon={copied ? Check : Copy} size={14} />
          {copied ? 'Copied' : 'Copy answer'}
        </button>
      </div>
    </article>
  )
}
