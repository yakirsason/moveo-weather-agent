import { useState } from 'react'
import type { RunView } from '../api/client'
import { answerAsText } from '../copyText'
import { parseMarkdown, splitLead } from '../markdown'
import { ComponentView } from './ComponentView'
import { MarkdownBlocks } from './Markdown'
import { AnalysisTrace } from './AnalysisTrace'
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
        <AnalysisTrace run={run} />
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
