// Live progress (M12, D74 U21). While `POST …/messages` is pending the UI polls the running run's recorded
// steps (`GET …/progress`) and shows them as a short list: "Reading the question", one line per tool call
// (what was asked, through traceSummary.ts), "Writing the answer", "Checking the numbers". The view carries
// no model text and no result values, so nothing unvalidated is ever shown; the answer itself still arrives
// only as the validated RunView (D70: token streaming stays not built).
import type { ProgressView } from './api/client'
import { argumentSummary, type TraceNames } from './traceSummary.ts'

export type LiveStepState = 'done' | 'current' | 'corrected' | 'issue'
export type LiveStep = { key: string; title: string; detail?: string; state: LiveStepState }

/** Steps shown at once (phones: the latest few; older ones are not needed while waiting). */
export const VISIBLE_STEPS = 4

/** What a tool does, in words (a tool not listed reads "Running <name>"). */
const TOOL_TITLES: Record<string, string> = {
  rank_hubs: 'Ranking hubs',
  compare_hubs: 'Comparing hubs',
  analyze_hub: 'Analyzing the hub',
  get_hubs: 'Reading the hub list',
  get_metrics: 'Reading the metric catalog',
}

const toolTitle = (name: string | null | undefined) =>
  (name && TOOL_TITLES[name]) ?? `Running ${(name ?? 'a tool').replace(/_/g, ' ')}`

/** The view's steps in words, ending with the step in progress (`current`). A null view (nothing recorded
 * yet) reads "Reading the question". */
export function liveSteps(view: ProgressView | null): LiveStep[] {
  const recorded = view?.steps ?? []
  const names: TraceNames = {
    hubs: new Map(Object.entries(view?.hub_names ?? {})),
    metrics: new Map(Object.entries(view?.metric_labels ?? {})),
  }
  const out: LiveStep[] = [
    { key: 'question', title: 'Reading the question', state: recorded.length ? 'done' : 'current' },
  ]
  if (!recorded.length) return out
  let pending: string[] = [] // tools the last model response asked for, not yet recorded
  let checking = false // the last model response was the answer: it is being validated
  for (const s of recorded) {
    const key = `s${s.seq}`
    switch (s.kind) {
      case 'model_request':
        if (s.status !== 'ok') break
        pending = [...(s.tool_calls ?? [])]
        checking = !!s.wrote_answer
        if (checking) out.push({ key, title: 'Writing the answer', state: 'done' })
        break
      case 'tool_call': {
        const at = pending.indexOf(s.name ?? '')
        if (at >= 0) pending.splice(at, 1)
        const asked = argumentSummary(s.name, s.arguments, names)
        const sources = (s.sources ?? []).join(' + ')
        const what = [sources, asked].filter(Boolean).join(' · ')
        if (s.status === 'rejected') {
          out.push({
            key,
            title: toolTitle(s.name),
            detail: 'Request corrected',
            state: 'corrected',
          })
        } else if (s.status === 'error' || s.status === 'failed') {
          out.push({ key, title: toolTitle(s.name), detail: 'Data unavailable', state: 'issue' })
        } else {
          const note =
            s.status === 'reused'
              ? 'earlier result'
              : s.status === 'partial'
                ? 'some data unavailable'
                : ''
          out.push({
            key,
            title: toolTitle(s.name),
            detail: [what, note].filter(Boolean).join(' · ') || undefined,
            state: s.status === 'partial' ? 'issue' : 'done',
          })
        }
        break
      }
      case 'tool_validation': {
        const at = pending.indexOf(s.name ?? '')
        if (at >= 0) pending.splice(at, 1)
        out.push({ key, title: 'Correcting the request', state: 'corrected' })
        break
      }
      case 'output_repair':
        checking = false
        out.push({ key, title: 'Correcting the answer', state: 'corrected' })
        break
      default:
        break // fallback attempts and run errors: the finished answer explains them
    }
  }
  const last = recorded[recorded.length - 1]
  const current = pending.length
    ? toolTitle(pending[0])
    : checking
      ? 'Checking the numbers'
      : last.kind === 'output_repair'
        ? 'Rewriting the answer'
        : 'Reading the results'
  out.push({ key: `current-${last.seq}`, title: current, state: 'current' })
  return out
}
