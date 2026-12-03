import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Equal, PanelLeftOpen, SquarePen } from 'lucide-react'
import { api, isNetworkError } from './api/client'
import { ChatView } from './components/ChatView'
import { Icon } from './components/Icon'
import {
  ConversationSidebar,
  type ConversationList,
  type ViewId,
} from './components/ConversationSidebar'
import { AlertsView } from './views/AlertsView'
import { HubsView } from './views/HubsView'
import { scrollOnSwitch } from './viewScroll'

// Layout (M4b, ui-design.md; M12 D74): a navigation column (product, views, recents, "New analysis") beside one
// workspace. Below `md` the column becomes a push drawer opened from a floating menu button. On desktop the
// column can be closed (owner request): a floating "Open sidebar" and "New analysis" pair then stays top left.

/** `key` remounts the chat workspace (new analysis or a resumed conversation); a conversation created by the
 * first question only updates `id`, so the pending answer stays on screen. `focus`: "New analysis" puts the
 * cursor in the question box (keyboard users do not have to tab past the conversation list). */
type Session = { key: number; id: string | null; resume: string | null; focus?: boolean }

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

// Whether the desktop column is closed, remembered per browser like the open conversation.
const COLLAPSED_KEY = 'weather-risk:sidebar-collapsed'

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

function writeCollapsed(collapsed: boolean) {
  try {
    if (collapsed) window.localStorage.setItem(COLLAPSED_KEY, '1')
    else window.localStorage.removeItem(COLLAPSED_KEY)
  } catch {
    // storage unavailable: the column opens again on reload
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
  const drawerRef = useRef<HTMLDivElement>(null)
  const menuButton = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const collapseButton = useRef<HTMLButtonElement>(null)
  const expandButton = useRef<HTMLButtonElement>(null)
  const toggled = useRef(false)

  // Desktop column: remember the choice; after a toggle, focus moves to the control that undoes it.
  useEffect(() => {
    writeCollapsed(collapsed)
    if (!toggled.current) return
    ;(collapsed ? expandButton : collapseButton).current?.focus()
  }, [collapsed])

  function toggleSidebar(next: boolean) {
    toggled.current = true
    setCollapsed(next)
  }

  // While the drawer is open: the page behind does not scroll, Escape closes it, focus moves into it and
  // returns to the menu button when it closes.
  useEffect(() => {
    if (!drawer) {
      if (wasOpen.current) menuButton.current?.focus()
      wasOpen.current = false
      return
    }
    wasOpen.current = true
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    drawerRef.current?.querySelector<HTMLElement>('button')?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDrawer(false)
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = overflow
      document.removeEventListener('keydown', onKey)
    }
  }, [drawer])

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

  // D81 U2: the window is the scroller, so each section change sets the page position: Hubs and Alerts open
  // at the top; the Analyst (kept mounted) gets back the position its reader left it at. The position is
  // read before the switch hides the conversation, and applied after the next section is laid out.
  const analystY = useRef(0)
  const shownView = useRef(view)

  function leave(next: ViewId) {
    if (view === 'analyst' && next !== 'analyst') analystY.current = window.scrollY
  }

  useLayoutEffect(() => {
    const top = scrollOnSwitch(shownView.current, view, analystY.current)
    shownView.current = view
    if (top !== null) window.scrollTo({ top, behavior: 'instant' })
  }, [view])

  function open(id: string | null, focus = false) {
    leave('analyst')
    analystY.current = 0 // another conversation: it opens at its top and scrolls to its own last turn
    setSession((s) => ({ key: s.key + 1, id, resume: id, focus }))
    setView('analyst')
    setDrawer(false)
  }

  function show(next: ViewId) {
    leave(next)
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

  const sidebar = (desktop: boolean) => (
    <ConversationSidebar
      onCollapse={desktop ? () => toggleSidebar(true) : undefined}
      collapseRef={desktop ? collapseButton : undefined}
      view={view}
      onView={show}
      list={list}
      activeId={session.id}
      onSelect={(id) => (id === session.id ? show('analyst') : open(id))}
      onNew={() => open(null, true)}
      onRename={rename}
      onDelete={remove}
      onRetry={() => {
        setList({ state: 'loading' })
        refresh()
      }}
    />
  )

  // Floating header subtitle (phones): the open conversation's title, else what the view shows.
  const current = list.state === 'ready' ? list.items.find((c) => c.id === session.id) : undefined
  const subtitle =
    view === 'hubs'
      ? 'Distribution hubs'
      : view === 'alerts'
        ? 'Alerts'
        : (current?.title ?? 'Distribution network risk')
  // Phones: the push drawer moves the workspace (and its floating header) right by the drawer's width.
  const pushed = drawer ? 'max-md:translate-x-[min(82vw,20rem)]' : ''

  return (
    // Full-height column (dynamic viewport height, so the iOS address bar never hides the bottom), so the
    // Analyst composer can sit at the bottom even when the conversation is short (M12, D74). Side insets keep
    // content clear of the notch in landscape.
    <div className="flex min-h-dvh flex-col overflow-x-clip bg-subtle pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)] text-ink md:flex-row md:bg-page">
      <aside
        inert={collapsed}
        aria-hidden={collapsed ? true : undefined}
        className={`hidden shrink-0 overflow-hidden bg-subtle transition-[width] duration-200 ease-out motion-reduce:transition-none md:block ${
          collapsed ? 'w-0' : 'w-64 border-r border-line'
        }`}
      >
        <div className="sticky top-0 h-dvh w-64">{sidebar(true)}</div>
      </aside>

      {/* Desktop, column closed: open it again, or start a new analysis, from the top left. */}
      {collapsed && (
        <div className="fixed top-4 left-4 z-30 hidden gap-1 rounded-full border border-line bg-surface/95 p-1 shadow-panel backdrop-blur-md md:flex">
          <button
            ref={expandButton}
            type="button"
            onClick={() => toggleSidebar(false)}
            aria-label="Open sidebar"
            title="Open sidebar"
            className="flex h-9 w-9 items-center justify-center rounded-full text-ink-2 hover:bg-line/45 hover:text-ink"
          >
            <Icon icon={PanelLeftOpen} />
          </button>
          <button
            type="button"
            onClick={() => open(null, true)}
            aria-label="New analysis"
            title="New analysis"
            className="flex h-9 w-9 items-center justify-center rounded-full text-ink-2 hover:bg-line/45 hover:text-ink"
          >
            <Icon icon={SquarePen} />
          </button>
        </div>
      )}

      {/* Phones (M12, D74): a push drawer. It lies under the workspace, which slides right as a rounded card
          that stays partly visible; tapping that edge (or Escape) closes it. Closed, it is inert and hidden
          from assistive technology. Transform-only animation; instant with reduced motion. */}
      <div
        ref={drawerRef}
        role={drawer ? 'dialog' : undefined}
        aria-modal={drawer ? true : undefined}
        aria-label="Navigation"
        aria-hidden={drawer ? undefined : true}
        inert={!drawer}
        className={`fixed inset-y-0 left-0 z-0 w-[min(82vw,20rem)] bg-subtle transition-[visibility] duration-300 md:hidden ${
          drawer ? 'visible' : 'invisible'
        }`}
      >
        {sidebar(false)}
      </div>

      <div
        data-testid="workspace"
        className={`relative z-10 flex min-h-dvh min-w-0 flex-1 flex-col bg-page transition-[transform,border-radius] duration-300 ease-out md:min-h-0 ${pushed} ${
          drawer ? 'max-md:rounded-[1.75rem] max-md:shadow-pop' : ''
        }`}
      >
        {/* Phones: the floating header lives inside the workspace, in a zero-height sticky strip, so it
              moves with the workspace as one layer when the drawer opens (separately animated fixed layers
              lagged behind it on iOS) and stays pinned while the page scrolls.
              D74 U20: a fade band under it, so scrolled content never reads through the menu button and title
              pill; it never takes taps. D74 U22: a round menu button pinned left and a title pill centred on
              the screen. The row has equal side margins, so its centre is the viewport's; the pill keeps a
              button's width plus a gap clear on both sides, so it never overlaps the button, and long titles
              truncate. */}
        <div className="sticky top-0 z-30 h-0 shrink-0 md:hidden">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-0 right-0 left-0 h-[calc(max(0.75rem,env(safe-area-inset-top))+3.75rem)] rounded-t-[1.75rem] bg-linear-to-b from-page from-75% to-page/0"
          />
          <div className="absolute top-[max(0.75rem,env(safe-area-inset-top))] right-3 left-3 flex min-h-11 items-center justify-center">
            <button
              ref={menuButton}
              type="button"
              onClick={() => setDrawer(true)}
              aria-label="Open navigation"
              aria-expanded={drawer}
              className={`absolute top-1/2 left-0 flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full ${FLOAT} text-ink-2`}
            >
              <Icon icon={Equal} />
            </button>
            <div
              data-testid="title-pill"
              className={`max-w-[calc(100%-6.5rem)] min-w-0 rounded-full px-4 py-1.5 text-center ${FLOAT}`}
            >
              <p className="truncate text-body leading-tight font-semibold text-ink">
                AI Weather Risk Analyst
              </p>
              <p dir="auto" className="truncate text-caption leading-tight text-muted">
                {subtitle}
              </p>
            </div>
          </div>
        </div>
        <main
          className={`mx-auto flex w-full max-w-4xl flex-1 flex-col px-4 pt-[calc(max(0.75rem,env(safe-area-inset-top))+4rem)] md:px-8 ${
            collapsed ? 'md:pt-20 xl:pt-8' : 'md:pt-8'
          }`}
        >
          {/* The analyst view stays mounted so switching to Hubs keeps the conversation. Its composer adds
              its own bottom space; Hubs and Alerts get bottom padding here. */}
          <div hidden={view !== 'analyst'} className="flex flex-1 flex-col">
            <ChatView
              key={session.key}
              initialConversationId={session.resume}
              focusComposer={session.focus}
              onConversationCreated={(id) => setSession((s) => ({ ...s, id }))}
              onActivity={refresh}
              onMissing={startNew}
            />
          </div>
          {view === 'hubs' && (
            <div className="pb-8">
              <HubsView />
            </div>
          )}
          {view === 'alerts' && (
            <div className="pb-8">
              <AlertsView />
            </div>
          )}
        </main>
      </div>
      {drawer && (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={() => setDrawer(false)}
          className="fixed inset-y-0 right-0 left-[min(82vw,20rem)] z-40 rounded-l-[1.75rem] md:hidden"
        />
      )}
    </div>
  )
}

/** Floating controls over the content (phones): nearly opaque (D74 U20) with blur, a soft border and shadow. */
const FLOAT = 'border border-line bg-surface/95 shadow-panel backdrop-blur-md'
