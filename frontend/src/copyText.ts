// Plain-text version of an answer for "Copy": narrative, each component as a tab-separated table formatted
// with the shared formatter (so copied numbers equal the displayed ones), caveats and sources.
import type { RunView } from './api/client'
import { formatCell, HAZARD_LABELS } from './format'
import { inlineText, parseMarkdown } from './markdown'

export function answerAsText(run: RunView): string {
  const parts: string[] = []
  if (run.premise_check) parts.push(`Note: ${run.premise_check}`)
  if (run.answer_markdown) {
    parts.push(
      parseMarkdown(run.answer_markdown)
        .map((b) =>
          b.kind === 'list'
            ? b.items
                .map((item, i) => `${b.ordered ? `${i + 1}.` : '-'} ${inlineText(item)}`)
                .join('\n')
            : inlineText(b.content),
        )
        .join('\n\n'),
    )
  }
  for (const c of run.components ?? []) {
    const header = [
      'Hub',
      'Hazard',
      'Period',
      ...c.columns.map((col) => `${col.label} (${col.unit})`),
    ]
    const lines = c.rows.map((r) =>
      [
        r.hub_name,
        r.hazard ? HAZARD_LABELS[r.hazard] : '',
        r.period_label ?? '',
        ...c.columns.map((col) => formatCell(r.cells[col.key], col)),
      ].join('\t'),
    )
    parts.push([`${c.title} [${c.evidence_id}]`, header.join('\t'), ...lines].join('\n'))
  }
  if ((run.caveats ?? []).length) parts.push(run.caveats!.map((c) => `- ${c}`).join('\n'))
  if ((run.sources ?? []).length) {
    parts.push(
      'Sources:\n' +
        run
          .sources!.map(
            (s) => `- ${s.name}${s.dataset_version ? ` (${s.dataset_version})` : ''}: ${s.url}`,
          )
          .join('\n'),
    )
  }
  return parts.join('\n\n')
}
