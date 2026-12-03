// D74 U21: live progress steps in words, from the recorded steps only (no answer content).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { ProgressStep, ProgressView } from '../api/client.ts'
import { liveSteps } from '../progress.ts'

const view = (steps: Partial<ProgressStep>[], extra: Partial<ProgressView> = {}): ProgressView => ({
  running: true,
  steps: steps.map((s, i) => ({ seq: i + 1, status: 'ok', ...s }) as ProgressStep),
  hub_names: { chicago: 'Chicago, IL', detroit: 'Detroit, MI' },
  metric_labels: {
    aggregate_building_loss_rate: 'Building-loss index',
    total_precipitation: 'Total precipitation',
  },
  ...extra,
})

const titles = (v: ProgressView | null) => liveSteps(v).map((s) => [s.title, s.state])

test('nothing recorded yet: reading the question', () => {
  assert.deepEqual(titles(null), [['Reading the question', 'current']])
  assert.deepEqual(titles(view([])), [['Reading the question', 'current']])
})

test('the model asked for a tool: that tool is in progress', () => {
  assert.deepEqual(titles(view([{ kind: 'model_request', tool_calls: ['rank_hubs'] }])), [
    ['Reading the question', 'done'],
    ['Ranking hubs', 'current'],
  ])
})

test('a recorded tool call reads as what was asked, with its source', () => {
  const steps = liveSteps(
    view([
      { kind: 'model_request', tool_calls: ['compare_hubs'] },
      {
        kind: 'tool_call',
        name: 'compare_hubs',
        sources: ['Open-Meteo ERA5'],
        arguments: JSON.stringify({
          hubs: { hub_ids: ['chicago', 'detroit'] },
          metrics: [
            { metric_id: 'total_precipitation', period: { relative: 'last_n_years', n: 5 } },
          ],
          group_by: 'year',
        }),
      },
    ]),
  )
  assert.deepEqual(steps[1], {
    key: 's2',
    title: 'Comparing hubs',
    detail: 'Open-Meteo ERA5 · Chicago, Detroit · Total precipitation · last 5 years · by year',
    state: 'done',
  })
  assert.deepEqual(steps[2].title, 'Reading the results')
  assert.equal(steps[2].state, 'current')
})

test('the answer is written, then checked; a repair reads as a self-correction', () => {
  const ranked = [
    { kind: 'model_request', tool_calls: ['rank_hubs'] },
    {
      kind: 'tool_call',
      name: 'rank_hubs',
      sources: ['FEMA NRI'],
      arguments: '{"metric": {"metric_id": "aggregate_building_loss_rate"}}',
    },
    { kind: 'model_request', tool_calls: [], wrote_answer: true },
  ] as Partial<ProgressStep>[]
  assert.deepEqual(titles(view(ranked)), [
    ['Reading the question', 'done'],
    ['Ranking hubs', 'done'],
    ['Writing the answer', 'done'],
    ['Checking the numbers', 'current'],
  ])
  assert.equal(liveSteps(view(ranked))[1].detail, 'FEMA NRI · all hubs · Building-loss index')
  const repaired = [
    ...ranked,
    { kind: 'output_repair', status: 'rejected' },
  ] as Partial<ProgressStep>[]
  assert.deepEqual(titles(view(repaired)).slice(-2), [
    ['Correcting the answer', 'corrected'],
    ['Rewriting the answer', 'current'],
  ])
})

test('reused, rejected and failed tool calls say so', () => {
  const steps = liveSteps(
    view([
      { kind: 'model_request', tool_calls: ['rank_hubs', 'rank_hubs', 'rank_hubs'] },
      { kind: 'tool_call', name: 'rank_hubs', status: 'reused', arguments: '{}' },
      { kind: 'tool_call', name: 'rank_hubs', status: 'rejected', arguments: '{}' },
      { kind: 'tool_call', name: 'rank_hubs', status: 'failed', arguments: '{}' },
    ]),
  )
  assert.deepEqual(
    steps.slice(1, 4).map((s) => [s.detail, s.state]),
    [
      ['all hubs · earlier result', 'done'],
      ['Request corrected', 'corrected'],
      ['Data unavailable', 'issue'],
    ],
  )
})
