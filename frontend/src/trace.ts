// Analysis trace classification (M12, D74). The backend records a rejected answer (output check,
// `output_repair`) or rejected tool arguments (`tool_call` / `tool_validation`) as status "rejected" and sends
// a corrective retry to the model. The backend has no field saying whether that retry worked, so it is
// derived here from the existing events:
// - a rejected answer in a run that completed: the corrected answer passed the check;
// - rejected tool arguments followed by a successful tool call in a run that completed: the call was fixed.
// Those steps are self-corrections, not issues. A rejection that nothing fixed (for example a request for a
// future period that the model then explained instead of retrying), any rejection in a partial or failed
// run, and every error or failure stay issues.
import type { RunView, TraceEvent } from './api/client'

type Run = Pick<RunView, 'status'>
type Event = Pick<TraceEvent, 'kind' | 'status'>

const TOOL_DONE: ReadonlySet<TraceEvent['status']> = new Set(['ok', 'reused', 'partial'])

/** For each event (same order): is it a rejected step that the run corrected? */
export function selfCorrections(events: Event[], run: Run): boolean[] {
  return events.map((e, i) => {
    if (e.status !== 'rejected' || run.status !== 'complete') return false
    if (e.kind === 'output_repair') return true
    if (e.kind === 'tool_call' || e.kind === 'tool_validation') {
      return events
        .slice(i + 1)
        .some((later) => later.kind === 'tool_call' && TOOL_DONE.has(later.status))
    }
    return false
  })
}

/** Counts for the trace summary line ("4 steps, 1 self-correction, 1 issue"). */
export function traceCounts(events: Event[], run: Run): { corrections: number; issues: number } {
  const corrected = selfCorrections(events, run)
  return {
    corrections: corrected.filter(Boolean).length,
    issues: events.filter((e, i) => e.status !== 'ok' && e.status !== 'reused' && !corrected[i])
      .length,
  }
}
