import { useEffect, useState } from 'react'

// M0 skeleton: proves the frontend → /api proxy → FastAPI path. The chat workspace arrives in M1.
// Hand-written type for M0 only; from M1 all API types are generated from OpenAPI (frontend rule).
type Health = {
  status: 'ok'
  version: string
  model_id: string
  api_key_configured: boolean
}

type HealthState =
  { kind: 'loading' } | { kind: 'ok'; health: Health } | { kind: 'error'; message: string }

export default function App() {
  const [state, setState] = useState<HealthState>({ kind: 'loading' })

  useEffect(() => {
    fetch('/api/health')
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        setState({ kind: 'ok', health: (await res.json()) as Health })
      })
      .catch((err: unknown) =>
        setState({
          kind: 'error',
          message: err instanceof Error ? err.message : String(err),
        }),
      )
  }, [])

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-2xl px-6 py-16">
        <h1 className="text-3xl font-semibold tracking-tight">AI Weather Risk Analyst</h1>
        <p className="mt-2 text-slate-600">
          Conversational analysis of weather risk across your distribution network.
        </p>
        <section className="mt-10 rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-medium text-slate-500">Backend status</h2>
          {state.kind === 'loading' && <p className="mt-2 text-slate-500">Checking…</p>}
          {state.kind === 'error' && (
            <p className="mt-2 text-red-700">Backend unreachable ({state.message})</p>
          )}
          {state.kind === 'ok' && (
            <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-slate-500">API</dt>
              <dd>
                {state.health.status} · v{state.health.version}
              </dd>
              <dt className="text-slate-500">Model</dt>
              <dd className="font-mono">{state.health.model_id}</dd>
              <dt className="text-slate-500">Gemini key</dt>
              <dd
                className={state.health.api_key_configured ? 'text-emerald-700' : 'text-amber-700'}
              >
                {state.health.api_key_configured ? 'configured' : 'not configured'}
              </dd>
            </dl>
          )}
        </section>
      </div>
    </main>
  )
}
