import { useState, type ReactNode } from 'react'
import { ChatView } from './components/ChatView'

type ViewId = 'analyst'

// Navigation shell. M7 adds the hub management view here, e.g.
//   { id: 'hubs', label: 'Hubs', render: () => <HubsView /> }   (from './views/HubsView')
// and widens ViewId to 'analyst' | 'hubs'.
const VIEWS: { id: ViewId; label: string; render: (key: number) => ReactNode }[] = [
  { id: 'analyst', label: 'Analyst', render: (key) => <ChatView key={key} /> },
]

export default function App() {
  const [view, setView] = useState<ViewId>('analyst')
  const [session, setSession] = useState(0) // bumping it starts a new conversation
  const current = VIEWS.find((v) => v.id === view) ?? VIEWS[0]

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-3">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">AI Weather Risk Analyst</h1>
            <p className="text-xs text-slate-500">
              Weather and hazard risk across your distribution network
            </p>
          </div>
          <nav className="flex items-center gap-1 text-sm" aria-label="Main">
            {VIEWS.map((v) => (
              <button
                key={v.id}
                type="button"
                onClick={() => setView(v.id)}
                aria-current={v.id === view ? 'page' : undefined}
                className={`rounded-md px-3 py-1.5 ${
                  v.id === view
                    ? 'bg-slate-100 text-slate-900'
                    : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                {v.label}
              </button>
            ))}
            {view === 'analyst' && (
              <button
                type="button"
                onClick={() => setSession((s) => s + 1)}
                className="ml-2 rounded-md border border-slate-300 px-3 py-1.5 text-slate-700 hover:border-slate-400"
              >
                New analysis
              </button>
            )}
          </nav>
        </div>
      </header>
      <div className="mx-auto max-w-5xl px-6 py-8">{current.render(session)}</div>
    </main>
  )
}
