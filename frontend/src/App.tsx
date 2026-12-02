import { useState } from 'react'
import { ChatView } from './components/ChatView'
import { HubsView } from './views/HubsView'

export default function App() {
  // M7 (temporary): a minimal Chat | Hubs switch so HubsView is reachable. M6's navigation shell
  // replaces this at integration; mount <HubsView /> in its Hubs slot.
  const [view, setView] = useState<'chat' | 'hubs'>('chat')
  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-4xl px-6 py-10">
        <header className="mb-8">
          <h1 className="text-2xl font-semibold tracking-tight">AI Weather Risk Analyst</h1>
          <p className="mt-1 text-slate-600">
            Conversational analysis of weather risk across your distribution network.
          </p>
          <nav className="mt-4 flex gap-1 text-sm" aria-label="Views">
            {(['chat', 'hubs'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setView(v)}
                aria-current={view === v ? 'page' : undefined}
                className={`rounded-md px-3 py-1.5 ${view === v ? 'bg-slate-800 text-white' : 'text-slate-700 hover:bg-slate-200'}`}
              >
                {v === 'chat' ? 'Chat' : 'Hubs'}
              </button>
            ))}
          </nav>
        </header>
        {/* Both stay mounted so switching views keeps the conversation. */}
        <div hidden={view !== 'chat'}>
          <ChatView />
        </div>
        {view === 'hubs' && <HubsView />}
      </div>
    </main>
  )
}
