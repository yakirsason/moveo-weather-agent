// QA-04: headings, lists and emphasis are parsed into blocks (rendered by Markdown.tsx), not shown literally.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { inlineText, parseInline, parseMarkdown, splitLead } from '../markdown.ts'

const answer = [
  '### Key finding',
  '**Houston** ranks first, driven by *inland flooding*.',
  '',
  'Drivers:',
  '- Inland Flooding is the `IFLD` hazard',
  '- Hurricane second',
  '1. Check elevation',
  '2. Check drainage',
  '',
  '## Next steps',
  'Plain paragraph',
  'continues here.',
].join('\n')

test('headings, paragraphs, bullet and numbered lists', () => {
  const blocks = parseMarkdown(answer)
  assert.deepEqual(
    blocks.map((b) => b.kind),
    ['heading', 'paragraph', 'paragraph', 'list', 'list', 'heading', 'paragraph'],
  )
  const [h1, , , ul, ol, h2, last] = blocks
  assert.ok(h1.kind === 'heading' && h1.level === 3 && inlineText(h1.content) === 'Key finding')
  assert.ok(ul.kind === 'list' && !ul.ordered && ul.items.length === 2)
  assert.ok(ol.kind === 'list' && ol.ordered && ol.items.length === 2)
  assert.ok(h2.kind === 'heading' && h2.level === 2)
  assert.ok(
    last.kind === 'paragraph' && inlineText(last.content) === 'Plain paragraph continues here.',
  )
  assert.ok(!JSON.stringify(blocks).includes('###'))
})

test('inline emphasis, bold and code', () => {
  assert.deepEqual(parseInline('a **b** *c* `d` _e_'), [
    { kind: 'text', text: 'a ' },
    { kind: 'strong', children: [{ kind: 'text', text: 'b' }] },
    { kind: 'text', text: ' ' },
    { kind: 'em', children: [{ kind: 'text', text: 'c' }] },
    { kind: 'text', text: ' ' },
    { kind: 'code', text: 'd' },
    { kind: 'text', text: ' ' },
    { kind: 'em', children: [{ kind: 'text', text: 'e' }] },
  ])
  // arithmetic-looking asterisks and snake_case stay plain text
  assert.equal(inlineText(parseInline('2 * 3 and hub_id')), '2 * 3 and hub_id')
})

test('the lead (direct answer) is the first paragraph with its heading (QA-06)', () => {
  const { lead, rest } = splitLead(parseMarkdown(answer))
  assert.deepEqual(
    lead.map((b) => b.kind),
    ['heading', 'paragraph'],
  )
  assert.equal(rest.length, 5)
})
