import { useEffect, useState } from 'react'
import { api, isNetworkError, type HealthResponse, type Hub } from '../api/client'

// Starter questions are ordinary prompts (P2): clicking one sends it like typed text.
const STARTER_QUESTIONS = [
  'Which distribution hubs are most at risk?',
  'Analyze winter disruption across the Midwest',
  'Compare Miami and Houston',
  'Where should we prioritize resilience investments?',
]

// Static descriptions of the configured data sources; per-answer citations, versions and access times come
// from the evidence (SourcesPanel).
const DATA_SOURCES = [
  {
    name: 'FEMA National Risk Index',
    detail: 'v1.20 (December 2025), county level: physical asset risk',
  },
  {
    name: 'Open-Meteo Historical Weather (ERA5)',
    detail: '1940 to present, daily, CC BY 4.0: disruption exposure',
  },
]

const REGION_ORDER = ['Northeast', 'Midwest', 'South', 'West'] as const

type Overview =
  | { state: 'loading' }
  | { state: 'ready'; hubs: Hub[]; health: HealthResponse | null }
  | { state: 'error'; message: string }

/** Welcome screen: network overview from the registry (`/api/hubs`, `/api/health`) and starter prompts.
 * It makes no model request on load (P2). */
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
    <section className="space-y-6">
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-medium text-slate-800">Your distribution network</h2>
        {overview.state === 'loading' && (
          <p className="mt-2 text-sm text-slate-500" aria-busy="true">
            Loading hubs…
          </p>
        )}
        {overview.state === 'error' && (
          <div className="mt-2 text-sm text-red-800">
            <p>Could not load the hub registry: {overview.message}</p>
            <button
              type="button"
              onClick={() => {
                setOverview({ state: 'loading' })
                setAttempt((a) => a + 1)
              }}
              className="mt-2 rounded-md border border-red-300 bg-white px-3 py-1 hover:bg-red-50"
            >
              Retry
            </button>
          </div>
        )}
        {overview.state === 'ready' && <NetworkOverview hubs={overview.hubs} />}
        <div className="mt-4 border-t border-slate-100 pt-3">
          <h3 className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Data sources
          </h3>
          <ul className="mt-1 space-y-0.5 text-sm text-slate-600">
            {DATA_SOURCES.map((s) => (
              <li key={s.name}>
                <span className="text-slate-800">{s.name}</span> · {s.detail}
              </li>
            ))}
          </ul>
          {overview.state === 'ready' && overview.health && (
            <p className="mt-2 text-xs text-slate-400">
              Analyst model: {overview.health.model_id}
              {!overview.health.api_key_configured &&
                overview.health.model_id.startsWith('google:') &&
                ' (API key not configured)'}
            </p>
          )}
        </div>
      </div>
      <div>
        <h2 className="mb-2 text-sm font-medium text-slate-800">Start with a question</h2>
        <div className="flex flex-wrap gap-2">
          {STARTER_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              disabled={disabled}
              onClick={() => onAsk(q)}
              className="rounded-full border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:border-slate-400 disabled:opacity-50"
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
    <div className="mt-2">
      <p className="text-sm text-slate-600">
        {hubs.length} active {hubs.length === 1 ? 'hub' : 'hubs'} across {regions.length} Census{' '}
        {regions.length === 1 ? 'region' : 'regions'}
      </p>
      <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {regions.map((r) => (
          <div key={r.region}>
            <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
              {r.region} ({r.hubs.length})
            </dt>
            <dd className="text-sm text-slate-800">
              {r.hubs.map((h) => (
                <span
                  key={h.hub_id}
                  className="mr-3 inline-block"
                  title={`${h.county_name}, ${h.state}`}
                >
                  {h.name}
                </span>
              ))}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
