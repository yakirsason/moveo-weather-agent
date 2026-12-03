import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode, type Ref } from 'react'
import {
  Bell,
  MessageCircle,
  MessagesSquare,
  PanelLeftClose,
  Pencil,
  Plus,
  Trash2,
  Warehouse,
  type LucideIcon,
} from 'lucide-react'
import type { ConversationSummary } from '../api/client'
import { activityLabel, activityTitle } from '../time'
import { Icon } from './Icon'

export type ConversationList =
  | { state: 'loading' }
  | { state: 'ready'; items: ConversationSummary[] }
  | { state: 'error'; message: string }

export type ViewId = 'analyst' | 'hubs' | 'alerts'

const VIEWS: { id: ViewId; label: string; icon: LucideIcon }[] = [
  { id: 'analyst', label: 'Analyst', icon: MessagesSquare },
  { id: 'hubs', label: 'Hubs', icon: Warehouse },
  { id: 'alerts', label: 'Alerts', icon: Bell },
]

// One selected state for the whole column (M12, D74): the current view and the open conversation share a
// soft filled row and medium-weight ink (owner reference: the Claude app's navigation). The open conversation
// is marked only while the Analyst view is shown: on Hubs or Alerts only that view is current.
const SELECTED = 'bg-line/80 font-medium text-ink'
const UNSELECTED = 'text-ink-2 hover:bg-line/45 hover:text-ink'
const ROW = 'rounded-control'

type Props = {
  view: ViewId
  onView: (view: ViewId) => void
  list: ConversationList
  activeId: string | null
  onSelect: (id: string) => void
  onNew: () => void
  onRename: (id: string, title: string) => Promise<void>
  onDelete: (id: string) => Promise<void>
  onRetry: () => void
  /** Desktop only: collapses the column (the phone drawer has its own close gestures). */
  onCollapse?: () => void
  collapseRef?: Ref<HTMLButtonElement>
}

/** Navigation column (desktop) and push drawer (phones), one component (M12, D74): product name, the views
 * (Analyst, Hubs, Alerts), "Recents" (newest activity first, with resume, rename and delete with
 * confirmation), and "New analysis" as a dark pill pinned at the bottom. */
export function ConversationSidebar(props: Props) {
  const { view, onView, list, activeId, onSelect, onNew, onRetry, onCollapse, collapseRef } = props
  const headingId = useId()
  return (
    <nav
      aria-label="Main"
      className="flex h-full flex-col gap-5 px-3 pt-[max(1rem,env(safe-area-inset-top))] text-body"
    >
      <div className="flex items-start gap-2 pt-1 pl-2.5">
        <div className="min-w-0 flex-1">
          <p className="text-title font-semibold text-ink">AI Weather Risk Analyst</p>
          <p className="text-caption text-muted">Distribution network risk</p>
        </div>
        {onCollapse && (
          <button
            ref={collapseRef}
            type="button"
            onClick={onCollapse}
            aria-label="Close sidebar"
            title="Close sidebar"
            className={`flex h-8 w-8 shrink-0 items-center justify-center ${ROW} ${UNSELECTED}`}
          >
            <Icon icon={PanelLeftClose} />
          </button>
        )}
      </div>
      <ul className="space-y-0.5">
        {VIEWS.map((v) => (
          <li key={v.id}>
            <button
              type="button"
              onClick={() => onView(v.id)}
              aria-current={v.id === view ? 'page' : undefined}
              className={`flex w-full items-center gap-3 ${ROW} px-2.5 py-2 text-left focus-visible:-outline-offset-2 ${
                v.id === view ? SELECTED : UNSELECTED
              }`}
            >
              <Icon icon={v.icon} className={v.id === view ? 'text-ink' : 'text-muted'} />
              {v.label}
            </button>
          </li>
        ))}
      </ul>
      <section aria-labelledby={headingId} className="flex min-h-0 flex-1 flex-col">
        <h2 id={headingId} className="px-2.5 pb-1.5 text-caption font-medium text-muted">
          Recents
        </h2>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.state === 'loading' && <LoadingRows />}
          {list.state === 'error' && (
            <div role="alert" className="px-2.5 py-1 text-caption text-danger">
              <p>Could not load conversations: {list.message}</p>
              <button
                type="button"
                onClick={onRetry}
                className="mt-1.5 rounded-control border border-danger/30 bg-surface px-2 py-0.5 hover:bg-danger-soft"
              >
                Retry
              </button>
            </div>
          )}
          {list.state === 'ready' && list.items.length === 0 && (
            <p className="px-2.5 py-1 text-caption text-muted">
              No conversations yet. Ask a question to start one.
            </p>
          )}
          {list.state === 'ready' && list.items.length > 0 && (
            <ul className="space-y-0.5">
              {list.items.map((c) => (
                <ConversationItem
                  key={c.id}
                  conversation={c}
                  active={view === 'analyst' && c.id === activeId}
                  onSelect={() => onSelect(c.id)}
                  onRename={(title) => props.onRename(c.id, title)}
                  onDelete={() => props.onDelete(c.id)}
                />
              ))}
            </ul>
          )}
        </div>
      </section>
      <div className="flex justify-end border-t border-line/70 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))] md:justify-stretch">
        <button
          type="button"
          onClick={onNew}
          className="flex items-center justify-center gap-2 rounded-full bg-ink px-4 py-2 font-medium text-surface shadow-panel hover:bg-ink-2 md:w-full"
        >
          <Icon icon={Plus} />
          New analysis
        </button>
      </div>
    </nav>
  )
}

type Mode = 'idle' | 'rename' | 'confirm-delete'

function ConversationItem({
  conversation,
  active,
  onSelect,
  onRename,
  onDelete,
}: {
  conversation: ConversationSummary
  active: boolean
  onSelect: () => void
  onRename: (title: string) => Promise<void>
  onDelete: () => Promise<void>
}) {
  const [mode, setMode] = useState<Mode>('idle')
  const [draft, setDraft] = useState(conversation.title)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (mode === 'rename') input.current?.select()
  }, [mode])

  async function act(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
      setMode('idle')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  function submitRename(e: FormEvent) {
    e.preventDefault()
    const title = draft.trim()
    if (!title || title === conversation.title) {
      setMode('idle')
      return
    }
    void act(() => onRename(title))
  }

  const base = `${ROW} px-2.5 py-1.5`
  if (mode === 'rename') {
    return (
      <li className={`${base} bg-surface ring-1 ring-accent/30`}>
        <form onSubmit={submitRename} className="flex items-center gap-1.5">
          <input
            ref={input}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Escape') return
              e.stopPropagation() // cancels the rename only; the mobile drawer stays open
              setMode('idle')
            }}
            maxLength={200}
            disabled={busy}
            aria-label="Conversation name"
            className="text-field min-w-0 flex-1 rounded-chip border border-line-strong px-1.5 py-0.5 text-ink outline-none focus:border-accent"
          />
          <button type="submit" disabled={busy} className="text-caption font-medium text-accent">
            Save
          </button>
        </form>
        {error && <p className="mt-1 text-caption text-danger">{error}</p>}
      </li>
    )
  }
  if (mode === 'confirm-delete') {
    return (
      <li className={`${base} bg-danger-soft ring-1 ring-danger/20`}>
        <p className="text-caption text-danger">
          Delete “{conversation.title}” and its answers? This cannot be undone.
        </p>
        <div className="mt-1.5 flex gap-2 text-caption">
          <button
            type="button"
            disabled={busy}
            onClick={() => void act(onDelete)}
            className="rounded-chip border border-danger/30 bg-surface px-2 py-0.5 font-medium text-danger hover:bg-danger-soft disabled:opacity-50"
          >
            {busy ? 'Deleting…' : 'Delete'}
          </button>
          <button
            type="button"
            disabled={busy}
            autoFocus
            onClick={() => setMode('idle')}
            className="px-1 text-ink-2 hover:text-ink"
          >
            Cancel
          </button>
        </div>
        {error && <p className="mt-1 text-caption text-danger">{error}</p>}
      </li>
    )
  }
  return (
    <li className={`group relative flex items-center ${ROW} ${active ? SELECTED : UNSELECTED}`}>
      <button
        type="button"
        onClick={onSelect}
        aria-current={active ? 'true' : undefined}
        title={conversation.last_question ?? conversation.title}
        className={`flex min-w-0 flex-1 items-center gap-3 ${ROW} px-2.5 py-2 text-left focus-visible:-outline-offset-2`}
      >
        <Icon icon={MessageCircle} className={active ? 'text-ink' : 'text-muted'} />
        <span dir="auto" className="min-w-0 flex-1 truncate text-start">
          {conversation.title}
        </span>
        <time
          dateTime={conversation.last_activity_at}
          title={activityTitle(conversation.last_activity_at)}
          className={`shrink-0 text-caption font-normal tabular-nums text-muted group-focus-within:invisible group-hover:invisible ${
            active ? 'pointer-coarse:hidden' : ''
          }`}
        >
          {activityLabel(conversation.last_activity_at)}
        </time>
      </button>
      {/* Rename and delete appear on hover or focus. Touch screens have no hover: there they show on the open
          conversation's row (in place of its time); the other rows keep their time. */}
      <div
        className={`absolute right-1 hidden items-center group-focus-within:flex group-hover:flex ${
          active ? 'pointer-coarse:static pointer-coarse:flex pointer-coarse:pr-1' : ''
        }`}
      >
        <IconButton
          label={`Rename “${conversation.title}”`}
          onClick={() => {
            setDraft(conversation.title)
            setMode('rename')
          }}
        >
          <Icon icon={Pencil} size={14} />
        </IconButton>
        <IconButton
          label={`Delete “${conversation.title}”`}
          onClick={() => setMode('confirm-delete')}
        >
          <Icon icon={Trash2} size={14} />
        </IconButton>
      </div>
    </li>
  )
}

function IconButton({
  label,
  onClick,
  children,
}: {
  label: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="rounded-chip p-1 text-muted hover:bg-line hover:text-ink focus-visible:-outline-offset-2 pointer-coarse:p-2"
    >
      {children}
    </button>
  )
}

function LoadingRows() {
  return (
    <ul aria-busy="true" aria-label="Loading conversations" className="space-y-2 px-2.5 py-1">
      {[0, 1, 2].map((i) => (
        <li key={i} className="h-4 animate-pulse rounded-chip bg-line/70" />
      ))}
    </ul>
  )
}
