import { useCallback, useEffect, useState } from 'react'
import { api, isNetworkError } from './api/client'
import { ChatView } from './components/ChatView'
import {
  ConversationSidebar,
  type ConversationList,
  type ViewId,
} from './components/ConversationSidebar'
import { AlertsView } from './views/AlertsView'
import { HubsView } from './views/HubsView'

// Layout (M4b, ui-design.md): a Linear-style navigation column (product, "New analysis", views, conversations)
// beside one workspace. Below `md` the column becomes a drawer opened from a slim top bar.

/** `key` remounts the chat workspace (new analysis or a resumed conversation); a conversation created by the
 * first question only updates `id`, so the pending answer stays on screen. */
type Session = { key: number; id: string | null; resume: string | null }

// The open conversation survives a reload (per-browser convenience; the conversations themselves live on the
// server). Storage can be unavailable (private mode): then a reload starts a new analysis.
const LAST_KEY = 'weather-risk:last-conversation'

function readLast(): string | null {
  try {
    return window.localStorage.getItem(LAST_KEY)
  } catch {
    return null
  }
}

function writeLast(id: string | null) {
  try {
    if (id) window.localStorage.setItem(LAST_KEY, id)
    else window.localStorage.removeItem(LAST_KEY)
  } catch {
    // storage unavailable: nothing to remember
  }
}

function initialSession(): Session {
  const last = readLast()
  return { key: 0, id: last, resume: last }
}

export default function App() {
  const [view, setView] = useState<ViewId>('analyst')
  const [session, setSession] = useState<Session>(initialSession)
  const [list, setList] = useState<ConversationList>({ state: 'loading' })
  const [drawer, setDrawer] = useState(false)

  const refresh = useCallback(() => {
    api
      .listConversations()
      .then((items) => setList({ state: 'ready', items }))
      .catch((err: unknown) =>
        setList({
          state: 'error',
          message: isNetworkError(err)
            ? 'the backend is not reachable'
            : err instanceof Error
              ? err.message
              : String(err),
        }),
      )
  }, [])

  useEffect(refresh, [refresh])
  useEffect(() => writeLast(session.id), [session.id])
  const startNew = useCallback(
    () => setSession((s) => ({ key: s.key + 1, id: null, resume: null })),
    [],
  )

  function open(id: string | null) {
    setSession((s) => ({ key: s.key + 1, id, resume: id }))
    setView('analyst')
    setDrawer(false)
  }

  function show(next: ViewId) {
    setView(next)
    setDrawer(false)
  }

  async function rename(id: string, title: string) {
    await api.renameConversation(id, title)
    refresh()
  }

  async function remove(id: string) {
    await api.deleteConversation(id)
    if (session.id === id) open(null)
    refresh()
  }

  const sidebar = (
    <ConversationSidebar
      view={view}
      onView={show}
      list={list}
      activeId={session.id}
      onSelect={(id) => (id === session.id ? show('analyst') : open(id))}
      onNew={() => open(null)}
      onRename={rename}
      onDelete={remove}
      onRetry={() => {
        setList({ state: 'loading' })
        refresh()
      }}
    />
  )

  return (
    <div className="min-h-screen bg-page text-ink md:flex">
      <aside className="hidden w-64 shrink-0 border-r border-line bg-subtle md:block">
        <div className="sticky top-0 h-screen">{sidebar}</div>
      </aside>
      <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-surface px-4 py-2.5 md:hidden">
        <button
          type="button"
          onClick={() => setDrawer(true)}
          aria-label="Open navigation and conversations"
          aria-expanded={drawer}
          className="rounded-control border border-line-strong px-2 py-1 text-body text-ink-2 hover:bg-subtle"
        >
          Menu
        </button>
        <p className="text-body font-semibold tracking-tight text-ink">AI Weather Risk Analyst</p>
      </header>
      {drawer && (
        <div
          className="fixed inset-0 z-30 md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation"
        >
          <button
            type="button"
            aria-label="Close navigation"
            onClick={() => setDrawer(false)}
            className="absolute inset-0 bg-ink/30"
          />
          <div className="absolute inset-y-0 left-0 w-72 max-w-[85%] border-r border-line bg-subtle shadow-pop">
            {sidebar}
          </div>
        </div>
      )}
      <main className="min-w-0 flex-1">
        <div className="mx-auto max-w-4xl px-4 py-6 md:px-8 md:py-8">
          {/* The analyst view stays mounted so switching to Hubs keeps the conversation. */}
          <div hidden={view !== 'analyst'}>
            <ChatView
              key={session.key}
              initialConversationId={session.resume}
              onConversationCreated={(id) => setSession((s) => ({ ...s, id }))}
              onActivity={refresh}
              onMissing={startNew}
            />
          </div>
          {view === 'hubs' && <HubsView />}
          {view === 'alerts' && <AlertsView />}
        </div>
      </main>
    </div>
  )
}
