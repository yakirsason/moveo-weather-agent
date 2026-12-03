import { useEffect, useState, type CSSProperties } from 'react'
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
  /** A live answer (just arrived, not loaded from history) reveals in a short sequence (D74 U21). */
  reveal?: boolean
}

/** Reveal order and start times (ms; each part rises in over 320 ms, so all is shown within ~1.2 s): the
 * direct answer, then the explanation, then the components, then caveats, follow-ups and the panels. Layout
 * is in place from the start (opacity and a small offset only), so scrolling is unaffected. */
const REVEAL = {
  lead: 0,
  rest: 150,
  component: 300,
  componentStep: 120,
  componentMax: 660,
  caveats: 760,
  panels: 860,
}
const REVEAL_MS = 1400

/** One assistant answer. Visual hierarchy (QA-06): status, premise check and the direct answer first, then
 * the validated components, then the supporting explanation, then caveats, follow-ups and the expandable
 * sources, limitations and trace. */
export function AnswerView({ run, onSuggestion, onRetry, busy, reveal = false }: Props) {
  const [copied, setCopied] = useState(false)
  // The classes go once the sequence is over, so showing the view again (it is hidden while Hubs is open)
  // does not replay it.
  const [revealing, setRevealing] = useState(reveal)
  useEffect(() => {
    if (!revealing) return
    const t = window.setTimeout(() => setRevealing(false), REVEAL_MS)
    return () => window.clearTimeout(t)
  }, [revealing])
  const rise = (ms: number): { className?: string; style?: CSSProperties } =>
    revealing ? { className: 'animate-rise', style: { animationDelay: `${ms}ms` } } : {}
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
        <div
          className={`text-prose text-ink ${rise(REVEAL.lead).className ?? ''}`}
          style={rise(REVEAL.lead).style}
        >
          <MarkdownBlocks blocks={lead} />
        </div>
      )}
      {components.map((c, i) => (
        <div
          key={`${c.evidence_id}-${c.type}-${i}`}
          {...rise(Math.min(REVEAL.component + i * REVEAL.componentStep, REVEAL.componentMax))}
        >
          <ComponentView component={c} showExcluded={!tableEvidence.has(c.evidence_id)} />
        </div>
      ))}
      {rest.length > 0 && (
        <div
          className={`text-prose text-ink-2 ${rise(REVEAL.rest).className ?? ''}`}
          style={rise(REVEAL.rest).style}
        >
          <MarkdownBlocks blocks={rest} />
        </div>
      )}
      {caveats.length > 0 && (
        <div
          className={`max-w-[72ch] text-body text-ink-2 ${rise(REVEAL.caveats).className ?? ''}`}
          style={rise(REVEAL.caveats).style}
        >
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
          className={`flex flex-wrap gap-2 ${rise(REVEAL.caveats).className ?? ''}`}
          style={rise(REVEAL.caveats).style}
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
      <div
        className={`space-y-2 border-t border-line pt-3 ${rise(REVEAL.panels).className ?? ''}`}
        style={rise(REVEAL.panels).style}
      >
        <SourcesPanel sources={run.sources ?? []} />
        <LimitationsPanel limitations={run.limitations ?? []} />
        <AnalysisTrace run={run} />
      </div>
      <div
        className={`flex gap-2 ${rise(REVEAL.panels).className ?? ''}`}
        style={rise(REVEAL.panels).style}
      >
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
