import { useEffect, useState } from 'react'
import { api, isNetworkError, type HealthResponse, type Hub } from '../api/client'

// Starter questions are ordinary prompts (P2): clicking one sends it like typed text.
const STARTER_QUESTIONS = [
  'Which distribution hubs are most at risk?',
  // An explicit, supported period (D83): winters are Dec–Feb date ranges, never calendar years.
  'Analyze Midwest winter disruption over the last 3 winters (Dec–Feb)',
  'Compare Miami and Houston',
  'Where should we prioritize resilience investments?',
]

// The two analysis lenses and their configured sources, in one line (D74 U16). They stay separate dimensions
// (never one score); per-answer citations, versions and access times come from the evidence (SourcesPanel).
const LENSES = [
  {
    lens: 'Physical asset risk',
    source: 'FEMA NRI v1.20',
    title: 'FEMA National Risk Index v1.20 (December 2025), county level',
  },
  {
    lens: 'Disruption exposure',
    source: 'Open-Meteo ERA5 (1940–present)',
    title: 'Open-Meteo Historical Weather (ERA5), daily, 1940 to present, CC BY 4.0',
  },
]

const REGION_ORDER = ['Northeast', 'Midwest', 'South', 'West'] as const

type Overview =
  | { state: 'loading' }
  | { state: 'ready'; hubs: Hub[]; health: HealthResponse | null }
  | { state: 'error'; message: string }

/** Welcome screen: network overview from the registry (`/api/hubs`, `/api/health`) and starter prompts.
 * It makes no model request on load (P2). Layout: one compact panel for the network (summary line, hub pills,
 * the two analysis lenses), then the starter questions. */
export function WelcomeView({
  onAsk,
  disabled,
}: {
  onAsk: (text: string) => void
  disabled?: boolean
}) {
  const [overview, setOverview] = useState<Overview>({ state: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    Promise.all([api.hubs(), api.health().catch(() => null)])
      .then(([hubs, health]) => !cancelled && setOverview({ state: 'ready', hubs, health }))
      .catch((err: unknown) => {
        if (cancelled) return
        setOverview({
          state: 'error',
          message: isNetworkError(err)
            ? 'The backend is not reachable. Start it and retry.'
            : err instanceof Error
              ? err.message
              : String(err),
        })
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  return (
    <section className="space-y-8">
      {/* Compact by design (D74 U16): a title with one summary line, the hubs as small pills, one line on the
          two dimensions and their sources. On a phone it takes at most about a third of the screen. */}
      <div className="rounded-panel border border-line bg-surface px-5 py-4 shadow-panel">
        {overview.state === 'ready' ? (
          <NetworkOverview hubs={overview.hubs} />
        ) : (
          <>
            <h2 className="text-body font-medium text-ink">Your distribution network</h2>
            {overview.state === 'loading' && (
              <ul className="mt-3 flex flex-wrap gap-1.5" aria-busy="true">
                <li className="sr-only">Loading hubs…</li>
                {[20, 24, 16, 22, 18].map((w, i) => (
                  <li
                    key={i}
                    className="h-6 rounded-chip bg-subtle"
                    style={{ width: `${w * 4}px` }}
                  />
                ))}
              </ul>
            )}
            {overview.state === 'error' && (
              <div className="mt-3 flex flex-wrap items-center gap-3 rounded-control bg-danger-soft px-3 py-2 text-body text-danger">
                <p>Could not load the hub registry: {overview.message}</p>
                <button
                  type="button"
                  onClick={() => {
                    setOverview({ state: 'loading' })
                    setAttempt((a) => a + 1)
                  }}
                  className="rounded-full border border-danger/30 bg-surface px-2.5 py-0.5 text-meta hover:bg-danger-soft"
                >
                  Retry
                </button>
              </div>
            )}
          </>
        )}
        <p className="mt-3 text-caption text-muted">
          {LENSES.map((l, i) => (
            <span key={l.lens} title={l.title}>
              {i > 0 && ' · '}
              {l.lens}: <span className="text-ink-2">{l.source}</span>
            </span>
          ))}
        </p>
        {overview.state === 'ready' &&
          overview.health &&
          !overview.health.api_key_configured &&
          overview.health.model_id.startsWith('google:') && (
            <p className="mt-2 w-fit rounded-chip bg-warn-soft px-2 text-caption text-warn">
              API key not configured: questions cannot be answered yet
            </p>
          )}
      </div>
      <div>
        <h2 className="mb-3 text-body font-medium text-ink">Start with a question</h2>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {STARTER_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={disabled}
              onClick={() => onAsk(q)}
              className="rounded-control border border-line bg-surface px-4 py-2.5 text-left text-body text-ink-2 shadow-panel hover:border-accent/40 hover:bg-accent-soft hover:text-ink disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}

function NetworkOverview({ hubs }: { hubs: Hub[] }) {
  const regions = REGION_ORDER.map((region) => ({
    region,
    hubs: hubs.filter((h) => h.census_region === region),
  })).filter((r) => r.hubs.length > 0)
  // Counts of the registry (not analysis results): "8 active hubs · Midwest 4 · South 3 · West 1".
  const summary = [
    `${hubs.length} active ${hubs.length === 1 ? 'hub' : 'hubs'}`,
    ...regions.map((r) => `${r.region} ${r.hubs.length}`),
  ].join(' · ')
  return (
    <>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
        <h2 className="text-body font-medium text-ink">Your distribution network</h2>
        <p className="text-meta text-muted tabular-nums">{summary}</p>
      </div>
      {hubs.length === 0 ? (
        <p className="mt-2 text-body text-muted">
          No active hubs. Add one in Hubs to start an analysis.
        </p>
      ) : (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Active hubs">
          {regions.flatMap((r) =>
            r.hubs.map((h) => (
              <li
                key={h.hub_id}
                className="rounded-chip bg-subtle px-2.5 py-0.5 text-meta text-ink"
                title={`${h.county_name}, ${h.state} · ${r.region}`}
              >
                {h.name}
              </li>
            )),
          )}
        </ul>
      )}
    </>
  )
}
