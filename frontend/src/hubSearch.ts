// Hub location search (M12e, D77): the logic behind the shared Add / Relocate search dialog, kept free of
// React so it can be unit-tested.
// - Place names autocomplete from 3 characters, 350 ms after the last keystroke.
// - Street addresses and "lat, lon" are searched explicitly (Enter or the Search button), as before.
// - Only the latest query's response may render: each search aborts the previous request and carries a
//   sequence number, so a slow, older response is ignored even if it arrives after a newer one.
import type { Schemas } from './api/client'

type HubCandidate = Schemas['HubCandidate']

export const MIN_AUTOCOMPLETE_CHARS = 3
export const DEBOUNCE_MS = 350
export const INITIAL_SUGGESTIONS = 6

// Same patterns as the backend resolver (hubs.classify_query): coordinates, then a street number.
const COORDINATES = /^\s*[+-]?\d{1,2}(?:\.\d+)?\s*[,;\s]\s*[+-]?\d{1,3}(?:\.\d+)?\s*$/
const STREET_ADDRESS = /^\s*\d+[A-Za-z]?(?:-\d+)?\s+[A-Za-z0-9]/

/**
 * What the search box holds:
 * - `empty`: nothing typed (popular cities are shown);
 * - `short`: a place name under 3 characters (no request yet);
 * - `place`: a place name to autocomplete;
 * - `explicit`: something that starts with a digit (coordinates, a street address, or one being typed),
 *   searched only on Enter or the Search button.
 */
export type QueryKind = 'empty' | 'short' | 'place' | 'explicit'

export function queryKind(text: string): QueryKind {
  const t = text.trim()
  if (!t) return 'empty'
  if (COORDINATES.test(t) || STREET_ADDRESS.test(t) || /^[+-]?\d/.test(t)) return 'explicit'
  return t.length < MIN_AUTOCOMPLETE_CHARS ? 'short' : 'place'
}

/** The first `INITIAL_SUGGESTIONS` items, or all of them once "Show more" was chosen. */
export function visibleSuggestions<T>(items: T[], expanded: boolean): { shown: T[]; more: number } {
  if (expanded || items.length <= INITIAL_SUGGESTIONS) return { shown: items, more: 0 }
  return { shown: items.slice(0, INITIAL_SUGGESTIONS), more: items.length - INITIAL_SUGGESTIONS }
}

// GeoNames names most counties without the word ("Shelby"); a few already carry their type.
const COUNTY_TYPE = /\b(county|parish|borough|census area|municipality|city|city and borough)\b/i

/** "Shelby" -> "Shelby County"; "Orleans Parish" and "Saunders County" stay as they are. */
export function countyLabel(admin2: string | null | undefined): string | null {
  const name = admin2?.trim()
  if (!name) return null
  return COUNTY_TYPE.test(name) ? name : `${name} County`
}

/**
 * The text of one result: city and state ("Memphis, TN") and the county. Addresses and coordinates show the
 * matched address or the coordinates themselves, since that is what the user must confirm.
 */
export function candidateText(c: HubCandidate): { title: string; county: string | null } {
  if (c.kind !== 'place') return { title: c.label, county: null }
  return { title: c.name, county: countyLabel(c.admin2) }
}

/** Popular US cities offered before typing; picking one runs the normal search and confirmation. */
export const POPULAR_CITIES: readonly string[] = [
  'New York, NY',
  'Los Angeles, CA',
  'Chicago, IL',
  'Houston, TX',
  'Phoenix, AZ',
  'Philadelphia, PA',
  'Atlanta, GA',
  'Memphis, TN',
]

export type SearchState<R> =
  | { status: 'idle' }
  | { status: 'loading'; query: string; previous: R | null }
  | { status: 'done'; query: string; result: R }
  | { status: 'error'; query: string; error: unknown }

type Timers = {
  set: (fn: () => void, ms: number) => unknown
  clear: (id: unknown) => void
}

const realTimers: Timers = {
  set: (fn, ms) => setTimeout(fn, ms),
  clear: (id) => clearTimeout(id as ReturnType<typeof setTimeout>),
}

/**
 * A debounced search with a stale-response guard.
 * - `type(text)`: autocomplete; place names of 3+ characters are searched 350 ms after the last call.
 *   Anything else cancels the pending and running search and reports `idle`.
 * - `now(text)`: search immediately (Enter, the Search button, a popular city).
 * - `cancel()`: drop the pending and running search (dialog closed, a result chosen).
 */
export function createSearch<R>(options: {
  run: (query: string, signal: AbortSignal) => Promise<R>
  onChange: (state: SearchState<R>) => void
  delayMs?: number
  timers?: Timers
}) {
  const { run, onChange, delayMs = DEBOUNCE_MS, timers = realTimers } = options
  let timer: unknown = null
  let controller: AbortController | null = null
  let seq = 0
  let last: R | null = null

  function clearTimer() {
    if (timer !== null) timers.clear(timer)
    timer = null
  }

  function cancel() {
    clearTimer()
    controller?.abort()
    controller = null
    seq += 1 // any response still on its way is now stale
  }

  async function start(text: string) {
    clearTimer()
    controller?.abort()
    const mine = ++seq
    const ctrl = new AbortController()
    controller = ctrl
    const query = text.trim()
    onChange({ status: 'loading', query, previous: last })
    try {
      const result = await run(query, ctrl.signal)
      if (mine !== seq) return // a newer search started (or the search was cancelled)
      last = result
      onChange({ status: 'done', query, result })
    } catch (error) {
      if (mine !== seq || ctrl.signal.aborted) return
      onChange({ status: 'error', query, error })
    } finally {
      if (controller === ctrl) controller = null
    }
  }

  return {
    type(text: string) {
      clearTimer()
      if (queryKind(text) !== 'place') {
        cancel()
        onChange({ status: 'idle' })
        return
      }
      timer = timers.set(() => {
        timer = null
        void start(text)
      }, delayMs)
    },
    now(text: string): Promise<void> {
      return start(text)
    },
    cancel,
  }
}
