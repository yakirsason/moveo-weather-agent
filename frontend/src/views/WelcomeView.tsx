import { useEffect, useState } from 'react'
import { api, isNetworkError, type HealthResponse, type Hub } from '../api/client'

// Starter questions are ordinary prompts (P2): clicking one sends it like typed text.
const STARTER_QUESTIONS = [
  'Which distribution hubs are most at risk?',
  'Analyze winter disruption across the Midwest',
  'Compare Miami and Houston',
  'Where should we prioritize resilience investments?',
]

// The two analysis lenses and their configured sources. They stay separate dimensions (never one score);
// per-answer citations, versions and access times come from the evidence (SourcesPanel).
const LENSES = [
  {
    lens: 'Physical asset risk',
    source: 'FEMA National Risk Index',
    detail: 'v1.20 (December 2025), county level',
  },
  {
    lens: 'Disruption exposure',
    source: 'Open-Meteo Historical Weather (ERA5)',
    detail: '1940 to present, daily, CC BY 4.0',
  },
]

const REGION_ORDER = ['Northeast', 'Midwest', 'South', 'West'] as const
// Region columns follow the number of regions so no cell is left empty (literal classes for Tailwind).
// Three columns only from `lg`: at 768–1023 px the sidebar leaves too little room and hub names would truncate.
const REGION_GRID = ['', '', 'sm:grid-cols-2', 'lg:grid-cols-3', 'sm:grid-cols-2 lg:grid-cols-4']
const REGION_CELL = [
  '',
  '',
  'sm:border-b-0 sm:border-r sm:last:border-r-0',
  'lg:border-b-0 lg:border-r lg:last:border-r-0',
  'sm:border-r sm:[&:nth-child(2n)]:border-r-0 sm:[&:nth-child(n+3)]:border-b-0 lg:border-b-0 lg:[&:nth-child(2n)]:border-r lg:last:border-r-0',
]

type Overview =
  | { state: 'loading' }
  | { state: 'ready'; hubs: Hub[]; health: HealthResponse | null }
  | { state: 'error'; message: string }

/** Welcome screen: network overview from the registry (`/api/hubs`, `/api/health`) and starter prompts.
 * It makes no model request on load (P2). Layout: one panel for the network (regions as columns, then the
 * two analysis lenses), then the starter questions. */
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
      <div className="overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
        {overview.state === 'ready' ? (
          <NetworkOverview hubs={overview.hubs} />
        ) : (
          <div className="px-5 pt-4 pb-5">
            <h2 className="text-body font-medium text-ink">Your distribution network</h2>
            {overview.state === 'loading' && (
              <div className="mt-4 grid grid-cols-2 gap-4 lg:grid-cols-4" aria-busy="true">
                <span className="sr-only">Loading hubs…</span>
                {[0, 1, 2, 3].map((i) => (
                  <div key={i} className="space-y-2">
                    <div className="h-3 w-20 rounded-chip bg-subtle" />
                    <div className="h-3 w-28 rounded-chip bg-subtle" />
                    <div className="h-3 w-24 rounded-chip bg-subtle" />
                  </div>
                ))}
              </div>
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
          </div>
        )}
        <dl className="grid grid-cols-1 border-t border-line bg-page/60 sm:grid-cols-2">
          {LENSES.map((l, i) => (
            <div
              key={l.lens}
              className={`px-5 py-3 ${i > 0 ? 'border-t border-line sm:border-t-0 sm:border-l' : ''}`}
            >
              <dt className="text-caption text-muted">{l.lens}</dt>
              <dd className="text-meta text-ink-2">
                <span className="text-ink">{l.source}</span>
                <span className="block text-muted">{l.detail}</span>
              </dd>
            </div>
          ))}
        </dl>
        {overview.state === 'ready' && overview.health && (
          <p className="border-t border-line px-5 py-2 text-caption text-muted">
            Analyst model {overview.health.model_id}
            {!overview.health.api_key_configured &&
              overview.health.model_id.startsWith('google:') && (
                <span className="ml-2 rounded-chip bg-warn-soft px-1.5 text-warn">
                  API key not configured
                </span>
              )}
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
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 pt-4 pb-3">
        <h2 className="text-body font-medium text-ink">Your distribution network</h2>
        <p className="text-meta text-muted tabular-nums">
          {hubs.length} active {hubs.length === 1 ? 'hub' : 'hubs'} in {regions.length} Census{' '}
          {regions.length === 1 ? 'region' : 'regions'}
        </p>
      </div>
      {hubs.length === 0 ? (
        <p className="border-t border-line px-5 py-4 text-body text-muted">
          No active hubs. Add one in Hubs to start an analysis.
        </p>
      ) : (
        <dl className={`grid grid-cols-1 border-t border-line ${REGION_GRID[regions.length]}`}>
          {regions.map((r) => (
            <div
              key={r.region}
              className={`border-b border-line px-5 py-3 last:border-b-0 ${REGION_CELL[regions.length]}`}
            >
              <dt className="flex items-baseline justify-between text-caption text-muted">
                <span>{r.region}</span>
                <span className="tabular-nums">{r.hubs.length}</span>
              </dt>
              {r.hubs.map((h) => (
                <dd
                  key={h.hub_id}
                  className="mt-1 flex items-baseline justify-between gap-3 text-body text-ink"
                  title={`${h.county_name}, ${h.state}`}
                >
                  {/* The hub name never gives way; the county (also in the tooltip) truncates instead. */}
                  <span className="max-w-full shrink-0 break-words">{h.name}</span>
                  <span className="min-w-0 truncate text-caption text-muted">{h.county_name}</span>
                </dd>
              ))}
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}
