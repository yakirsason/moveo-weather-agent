import type { ReactNode } from 'react'

// Minimal, safe Markdown subset for model text (paragraphs, bullet/numbered lists, headings, **bold**,
// `code`). Rendered as React nodes, never as HTML, so model output cannot inject markup. No dependency.

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={i} className="rounded bg-slate-100 px-1 text-[0.9em]">
          {part.slice(1, -1)}
        </code>
      )
    }
    return part
  })
}

const BULLET = /^\s*[-*]\s+/
const NUMBERED = /^\s*\d+[.)]\s+/

export function Markdown({ text }: { text: string }) {
  const blocks = text.trim().split(/\n\s*\n/)
  return (
    <div className="space-y-3 leading-relaxed">
      {blocks.map((block, i) => {
        const lines = block.split('\n').filter((l) => l.trim() !== '')
        if (lines.length > 0 && lines.every((l) => BULLET.test(l))) {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(BULLET, ''))}</li>
              ))}
            </ul>
          )
        }
        if (lines.length > 0 && lines.every((l) => NUMBERED.test(l))) {
          return (
            <ol key={i} className="list-decimal space-y-1 pl-5">
              {lines.map((l, j) => (
                <li key={j}>{inline(l.replace(NUMBERED, ''))}</li>
              ))}
            </ol>
          )
        }
        const heading = /^#{1,4}\s+(.*)$/.exec(lines[0] ?? '')
        if (heading && lines.length === 1) {
          return (
            <p key={i} className="font-semibold">
              {inline(heading[1])}
            </p>
          )
        }
        return <p key={i}>{inline(lines.join(' '))}</p>
      })}
    </div>
  )
}
