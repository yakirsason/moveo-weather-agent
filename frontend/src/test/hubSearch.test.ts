// Hub location search (M12e, D77): debounce, stale-response guard, explicit address/coordinate search and
// the 6 + "Show more" suggestions.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Schemas } from '../api/client.ts'
import {
  DEBOUNCE_MS,
  candidateText,
  countyLabel,
  createSearch,
  queryKind,
  visibleSuggestions,
  type SearchState,
} from '../hubSearch.ts'

type HubCandidate = Schemas['HubCandidate']

/** Manual timers: `tick(ms)` runs what is due. */
function fakeTimers() {
  let now = 0
  let next = 1
  const due = new Map<number, { at: number; fn: () => void }>()
  return {
    timers: {
      set: (fn: () => void, ms: number) => {
        const id = next++
        due.set(id, { at: now + ms, fn })
        return id
      },
      clear: (id: unknown) => void due.delete(id as number),
    },
    tick(ms: number) {
      now += ms
      for (const [id, t] of [...due]) {
        if (t.at <= now) {
          due.delete(id)
          t.fn()
        }
      }
    },
    pending: () => due.size,
  }
}

/** A search whose requests resolve only when the test says so. */
function harness() {
  const clock = fakeTimers()
  const calls: {
    query: string
    signal: AbortSignal
    resolve: (r: string[]) => void
    reject: (e: unknown) => void
  }[] = []
  const states: SearchState<string[]>[] = []
  const search = createSearch<string[]>({
    run: (query, signal) =>
      new Promise((resolve, reject) => calls.push({ query, signal, resolve, reject })),
    onChange: (s) => states.push(s),
    timers: clock.timers,
  })
  const flush = () => new Promise((r) => setTimeout(r, 0))
  return { clock, calls, states, search, flush }
}

test('autocomplete waits 350 ms after the last keystroke and searches only the latest text', () => {
  const { clock, calls, search } = harness()
  for (const text of ['m', 'me', 'mem', 'memp', 'memph']) {
    search.type(text)
    clock.tick(100) // typing faster than the debounce
  }
  assert.equal(calls.length, 0)
  clock.tick(DEBOUNCE_MS - 101)
  assert.equal(calls.length, 0, 'not before 350 ms of quiet')
  clock.tick(1)
  assert.deepEqual(
    calls.map((c) => c.query),
    ['memph'],
  )
})

test('fewer than 3 characters, addresses and coordinates never autocomplete', () => {
  const { clock, calls, states, search } = harness()
  for (const text of ['me', '125 N Main St, Memphis', '35.1495, -90.0490', '', '  ']) {
    search.type(text)
    clock.tick(1000)
  }
  assert.equal(calls.length, 0)
  assert.equal(clock.pending(), 0)
  assert.ok(states.every((s) => s.status === 'idle'))
})

test('a stale response never renders: the older request is aborted and its late answer ignored', async () => {
  const { clock, calls, states, search, flush } = harness()
  search.type('nash')
  clock.tick(DEBOUNCE_MS)
  search.type('nashvile')
  clock.tick(DEBOUNCE_MS)
  assert.equal(calls.length, 2)
  assert.equal(calls[0].signal.aborted, true, 'the first request is aborted')
  assert.equal(calls[1].signal.aborted, false)

  calls[1].resolve(['Nashville, TN'])
  await flush()
  calls[0].resolve(['Nash, TX']) // arrives last (e.g. the server ignored the abort)
  await flush()
  const done = states.filter((s) => s.status === 'done')
  assert.deepEqual(done, [{ status: 'done', query: 'nashvile', result: ['Nashville, TN'] }])
  assert.deepEqual(states.at(-1), done[0])
})

test('an error of a stale or aborted request is ignored; the latest error is reported', async () => {
  const { clock, calls, states, search, flush } = harness()
  search.type('chi')
  clock.tick(DEBOUNCE_MS)
  search.type('chicgo')
  clock.tick(DEBOUNCE_MS)
  calls[0].reject(new DOMException('aborted', 'AbortError'))
  await flush()
  assert.ok(!states.some((s) => s.status === 'error'))
  calls[1].reject(new Error('Location search is unavailable'))
  await flush()
  const last = states.at(-1)
  assert.equal(last?.status, 'error')
  assert.equal(last?.status === 'error' && last.query, 'chicgo')
})

test('loading keeps the previous result for a calm transition; clearing the box cancels', async () => {
  const { clock, calls, states, search, flush } = harness()
  search.type('mem')
  clock.tick(DEBOUNCE_MS)
  calls[0].resolve(['Memphis, TN'])
  await flush()
  search.type('memphis')
  clock.tick(DEBOUNCE_MS)
  assert.deepEqual(states.at(-1), {
    status: 'loading',
    query: 'memphis',
    previous: ['Memphis, TN'],
  })
  search.type('') // cleared while the request runs
  assert.equal(calls[1].signal.aborted, true)
  calls[1].resolve(['Memphis, TN'])
  await flush()
  assert.deepEqual(states.at(-1), { status: 'idle' })
})

test('now() searches at once (Enter, Search button, popular city) and drops a pending autocomplete', () => {
  const { clock, calls, search } = harness()
  search.type('hous')
  void search.now('125 N Main St, Memphis, TN 38103')
  clock.tick(DEBOUNCE_MS * 2)
  assert.deepEqual(
    calls.map((c) => c.query),
    ['125 N Main St, Memphis, TN 38103'],
  )
})

test('cancel() makes a running search stale', async () => {
  const { clock, calls, states, search, flush } = harness()
  search.type('atl')
  clock.tick(DEBOUNCE_MS)
  search.cancel()
  calls[0].resolve(['Atlanta, GA'])
  await flush()
  assert.ok(!states.some((s) => s.status === 'done'))
})

test('query kinds', () => {
  assert.equal(queryKind(''), 'empty')
  assert.equal(queryKind('as'), 'short')
  assert.equal(queryKind('mem'), 'place')
  assert.equal(queryKind('Memphis TN'), 'place')
  assert.equal(queryKind('35.1495, -90.0490'), 'explicit')
  assert.equal(queryKind('125 N Main St, Memphis, TN 38103'), 'explicit')
  assert.equal(queryKind('38103'), 'explicit') // a ZIP code: searched on Enter
})

test('six suggestions first, then "Show more" reveals the rest', () => {
  const items = Array.from({ length: 20 }, (_, i) => i)
  assert.deepEqual(visibleSuggestions(items, false), { shown: [0, 1, 2, 3, 4, 5], more: 14 })
  assert.deepEqual(visibleSuggestions(items, true), { shown: items, more: 0 })
  assert.deepEqual(visibleSuggestions([1, 2, 3], false), { shown: [1, 2, 3], more: 0 })
  assert.deepEqual(visibleSuggestions(items.slice(0, 6), false).more, 0)
})

test('each place result shows only city, state and county', () => {
  const memphis = {
    kind: 'place',
    label: 'Memphis, Tennessee (TN), United States',
    name: 'Memphis, TN',
    admin1: 'Tennessee',
    admin2: 'Shelby',
  } as HubCandidate
  assert.deepEqual(candidateText(memphis), { title: 'Memphis, TN', county: 'Shelby County' })
  assert.equal(countyLabel('Saunders County'), 'Saunders County')
  assert.equal(countyLabel('Orleans Parish'), 'Orleans Parish')
  assert.equal(countyLabel(null), null)
  const address = {
    kind: 'address',
    label: '125 N MAIN ST, MEMPHIS, TN, 38103',
    name: 'Memphis, TN',
  } as HubCandidate
  assert.deepEqual(candidateText(address), {
    title: '125 N MAIN ST, MEMPHIS, TN, 38103',
    county: null,
  })
})
