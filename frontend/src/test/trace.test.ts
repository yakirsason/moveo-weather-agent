// Analysis trace: self-corrections vs issues (M12, D74).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { TraceEvent } from '../api/client.ts'
import { selfCorrections, traceCounts } from '../trace.ts'

type E = Pick<TraceEvent, 'kind' | 'status'>
const complete = { status: 'complete' as const }
const partial = { status: 'partial' as const }
const failed = { status: 'failed' as const }

const ev = (kind: E['kind'], status: E['status']): E => ({ kind, status })
const model = ev('model_request', 'ok')

test('a rejected answer in a completed run is a self-correction', () => {
  const events = [model, ev('output_repair', 'rejected'), model]
  assert.deepEqual(selfCorrections(events, complete), [false, true, false])
  assert.deepEqual(traceCounts(events, complete), { corrections: 1, issues: 0 })
})

test('rejected tool arguments followed by a successful call are a self-correction', () => {
  for (const kind of ['tool_call', 'tool_validation'] as const) {
    for (const done of ['ok', 'reused', 'partial'] as const) {
      const events = [model, ev(kind, 'rejected'), model, ev('tool_call', done), model]
      assert.equal(selfCorrections(events, complete)[1], true, `${kind} then ${done}`)
    }
  }
})

test('a rejected tool call that nothing fixed stays an issue, even in a completed run', () => {
  // e.g. a future period: the model explained it instead of calling the tool again
  const events = [model, ev('tool_call', 'rejected'), model]
  assert.deepEqual(selfCorrections(events, complete), [false, false, false])
  assert.deepEqual(traceCounts(events, complete), { corrections: 0, issues: 1 })
  const failedAgain = [model, ev('tool_call', 'rejected'), model, ev('tool_call', 'failed'), model]
  assert.equal(selfCorrections(failedAgain, complete)[1], false)
})

test('rejections in a partial or failed run stay issues', () => {
  const events = [
    model,
    ev('output_repair', 'rejected'),
    ev('tool_call', 'rejected'),
    ev('tool_call', 'ok'),
  ]
  for (const run of [partial, failed]) {
    assert.deepEqual(selfCorrections(events, run), [false, false, false, false])
  }
  assert.deepEqual(traceCounts(events, partial), { corrections: 0, issues: 2 })
})

test('errors and failures are never self-corrections', () => {
  const events = [
    ev('model_request', 'error'),
    ev('fallback', 'error'),
    ev('tool_call', 'failed'),
    ev('tool_call', 'partial'),
    ev('run_error', 'error'),
  ]
  assert.deepEqual(selfCorrections(events, complete), [false, false, false, false, false])
  assert.deepEqual(traceCounts(events, complete), { corrections: 0, issues: 5 })
})
