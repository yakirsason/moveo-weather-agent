import type { ReactNode } from 'react'
import { parseMarkdown, type Block, type Inline } from '../markdown'

function renderInline(content: Inline[]): ReactNode[] {
  return content.map((node, i) => {
    switch (node.kind) {
      case 'strong':
        return <strong key={i}>{renderInline(node.children)}</strong>
      case 'em':
        return <em key={i}>{renderInline(node.children)}</em>
      case 'code':
        return (
          <code key={i} className="rounded bg-slate-100 px-1 text-[0.9em]">
            {node.text}
          </code>
        )
      default:
        return node.text
    }
  })
}

const HEADING_CLASS = [
  'text-base font-semibold',
  'text-base font-semibold',
  'text-sm font-semibold',
]

export function MarkdownBlocks({ blocks }: { blocks: Block[] }) {
  return (
    <div className="space-y-3 leading-relaxed">
      {blocks.map((block, i) => {
        if (block.kind === 'heading') {
          const cls = HEADING_CLASS[Math.min(block.level, 3) - 1]
          return (
            <p key={i} role="heading" aria-level={block.level} className={`${cls} text-slate-900`}>
              {renderInline(block.content)}
            </p>
          )
        }
        if (block.kind === 'list') {
          const items = block.items.map((item, j) => <li key={j}>{renderInline(item)}</li>)
          return block.ordered ? (
            <ol key={i} className="list-decimal space-y-1 pl-5">
              {items}
            </ol>
          ) : (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {items}
            </ul>
          )
        }
        return <p key={i}>{renderInline(block.content)}</p>
      })}
    </div>
  )
}

export function Markdown({ text }: { text: string }) {
  return <MarkdownBlocks blocks={parseMarkdown(text)} />
}
