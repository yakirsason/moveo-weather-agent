import type { ReactNode } from 'react'
import { parseMarkdown, type Block, type Inline } from '../markdown'

function renderInline(content: Inline[]): ReactNode[] {
  return content.map((node, i) => {
    switch (node.kind) {
      case 'strong':
        return (
          <strong key={i} className="font-semibold text-ink">
            {renderInline(node.children)}
          </strong>
        )
      case 'em':
        return <em key={i}>{renderInline(node.children)}</em>
      case 'code':
        return (
          <code key={i} className="rounded-chip bg-subtle px-1 py-px font-mono text-[0.85em]">
            {node.text}
          </code>
        )
      default:
        return node.text
    }
  })
}

const HEADING_CLASS = [
  'text-title font-semibold text-ink',
  'text-prose font-semibold text-ink pt-1',
  'text-body font-semibold text-ink pt-1',
]

/** Analyst prose: 15 px with a readable measure (about 72 characters), headings by weight, not size jumps.
 * Each block sets its own direction (`dir="auto"`, M12 D74): a Hebrew paragraph reads right to left, an
 * English one left to right; list indents use logical padding so they follow the direction. */
export function MarkdownBlocks({ blocks }: { blocks: Block[] }) {
  return (
    <div className="max-w-[72ch] space-y-3 text-prose">
      {blocks.map((block, i) => {
        if (block.kind === 'heading') {
          const cls = HEADING_CLASS[Math.min(block.level, 3) - 1]
          return (
            <p key={i} dir="auto" role="heading" aria-level={block.level} className={cls}>
              {renderInline(block.content)}
            </p>
          )
        }
        if (block.kind === 'list') {
          const items = block.items.map((item, j) => (
            <li key={j} dir="auto" className="ps-1">
              {renderInline(item)}
            </li>
          ))
          return block.ordered ? (
            <ol key={i} dir="auto" className="list-decimal space-y-1.5 ps-5 marker:text-muted">
              {items}
            </ol>
          ) : (
            <ul key={i} dir="auto" className="list-disc space-y-1.5 ps-5 marker:text-faint">
              {items}
            </ul>
          )
        }
        return (
          <p key={i} dir="auto">
            {renderInline(block.content)}
          </p>
        )
      })}
    </div>
  )
}

export function Markdown({ text }: { text: string }) {
  return <MarkdownBlocks blocks={parseMarkdown(text)} />
}
