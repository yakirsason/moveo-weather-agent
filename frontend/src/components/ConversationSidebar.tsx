import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import type { ConversationSummary } from '../api/client'
import { activityLabel, activityTitle } from '../time'

export type ConversationList =
  | { state: 'loading' }
  | { state: 'ready'; items: ConversationSummary[] }
  | { state: 'error'; message: string }

export type ViewId = 'analyst' | 'hubs'

const VIEWS: { id: ViewId; label: string }[] = [
  { id: 'analyst', label: 'Analyst' },
  { id: 'hubs', label: 'Hubs' },
]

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
}

/** Linear-style navigation column: product name, "New analysis", the two views, then the conversation list
 * (newest activity first) with resume, rename and delete (with confirmation). */
export function ConversationSidebar(props: Props) {
  const { view, onView, list, activeId, onSelect, onNew, onRetry } = props
  return (
    <nav aria-label="Main" className="flex h-full flex-col gap-5 px-3 py-4 text-sm">
      <div className="px-2">
        <p className="font-semibold tracking-tight text-slate-900">AI Weather Risk Analyst</p>
        <p className="text-xs text-slate-500">Distribution network risk</p>
      </div>
      <button
        type="button"
        onClick={onNew}
        className="flex items-center gap-2 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-slate-800 shadow-xs hover:border-slate-400 focus-visible:outline-2 focus-visible:outline-sky-600"
      >
        <PlusIcon />
        New analysis
      </button>
      <ul className="space-y-0.5">
        {VIEWS.map((v) => (
          <li key={v.id}>
            <button
              type="button"
              onClick={() => onView(v.id)}
              aria-current={v.id === view ? 'page' : undefined}
              className={`w-full rounded-md px-2.5 py-1.5 text-left focus-visible:outline-2 focus-visible:outline-sky-600 ${
                v.id === view
                  ? 'bg-slate-200/70 font-medium text-slate-900'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              {v.label}
            </button>
          </li>
        ))}
      </ul>
      <section aria-labelledby="conversations-heading" className="flex min-h-0 flex-1 flex-col">
        <h2 id="conversations-heading" className="px-2.5 pb-1.5 text-xs font-medium text-slate-500">
          Conversations
        </h2>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.state === 'loading' && <LoadingRows />}
          {list.state === 'error' && (
            <div role="alert" className="px-2.5 py-1 text-xs text-red-800">
              <p>Could not load conversations: {list.message}</p>
              <button
                type="button"
                onClick={onRetry}
                className="mt-1.5 rounded-md border border-red-300 bg-white px-2 py-0.5 hover:bg-red-50"
              >
                Retry
              </button>
            </div>
          )}
          {list.state === 'ready' && list.items.length === 0 && (
            <p className="px-2.5 py-1 text-xs text-slate-500">
              No conversations yet. Ask a question to start one.
            </p>
          )}
          {list.state === 'ready' && list.items.length > 0 && (
            <ul className="space-y-0.5">
              {list.items.map((c) => (
                <ConversationItem
                  key={c.id}
                  conversation={c}
                  active={c.id === activeId}
                  onSelect={() => onSelect(c.id)}
                  onRename={(title) => props.onRename(c.id, title)}
                  onDelete={() => props.onDelete(c.id)}
                />
              ))}
            </ul>
          )}
        </div>
      </section>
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

  const base = 'rounded-md px-2.5 py-1.5'
  if (mode === 'rename') {
    return (
      <li className={`${base} bg-white ring-1 ring-sky-300`}>
        <form onSubmit={submitRename} className="flex items-center gap-1.5">
          <input
            ref={input}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === 'Escape' && setMode('idle')}
            maxLength={200}
            disabled={busy}
            aria-label="Conversation name"
            className="min-w-0 flex-1 rounded border border-slate-300 px-1.5 py-0.5 text-sm outline-none focus:border-sky-500"
          />
          <button type="submit" disabled={busy} className="text-xs font-medium text-sky-700">
            Save
          </button>
        </form>
        {error && <p className="mt-1 text-xs text-red-700">{error}</p>}
      </li>
    )
  }
  if (mode === 'confirm-delete') {
    return (
      <li className={`${base} bg-red-50 ring-1 ring-red-200`}>
        <p className="text-xs text-red-900">
          Delete “{conversation.title}” and its answers? This cannot be undone.
        </p>
        <div className="mt-1.5 flex gap-2 text-xs">
          <button
            type="button"
            disabled={busy}
            onClick={() => void act(onDelete)}
            className="rounded border border-red-300 bg-white px-2 py-0.5 font-medium text-red-800 hover:bg-red-100 disabled:opacity-50"
          >
            {busy ? 'Deleting…' : 'Delete'}
          </button>
          <button
            type="button"
            disabled={busy}
            autoFocus
            onClick={() => setMode('idle')}
            className="px-1 text-slate-600 hover:text-slate-900"
          >
            Cancel
          </button>
        </div>
        {error && <p className="mt-1 text-xs text-red-700">{error}</p>}
      </li>
    )
  }
  return (
    <li
      className={`group relative flex items-center rounded-md ${
        active ? 'bg-sky-50 ring-1 ring-sky-200' : 'hover:bg-slate-100'
      }`}
    >
      <button
        type="button"
        onClick={onSelect}
        aria-current={active ? 'true' : undefined}
        title={conversation.last_question ?? conversation.title}
        className="flex min-w-0 flex-1 items-baseline gap-2 rounded-md px-2.5 py-1.5 text-left focus-visible:outline-2 focus-visible:outline-sky-600"
      >
        <span className={`truncate ${active ? 'font-medium text-slate-900' : 'text-slate-700'}`}>
          {conversation.title}
        </span>
        <time
          dateTime={conversation.last_activity_at}
          title={activityTitle(conversation.last_activity_at)}
          className="ml-auto shrink-0 text-xs tabular-nums text-slate-400 group-focus-within:invisible group-hover:invisible"
        >
          {activityLabel(conversation.last_activity_at)}
        </time>
      </button>
      <div className="absolute right-1 hidden items-center group-focus-within:flex group-hover:flex">
        <IconButton
          label={`Rename “${conversation.title}”`}
          onClick={() => {
            setDraft(conversation.title)
            setMode('rename')
          }}
        >
          <PencilIcon />
        </IconButton>
        <IconButton
          label={`Delete “${conversation.title}”`}
          onClick={() => setMode('confirm-delete')}
        >
          <TrashIcon />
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
      className="rounded p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-sky-600"
    >
      {children}
    </button>
  )
}

function LoadingRows() {
  return (
    <ul aria-busy="true" aria-label="Loading conversations" className="space-y-2 px-2.5 py-1">
      {[0, 1, 2].map((i) => (
        <li key={i} className="h-4 animate-pulse rounded bg-slate-200/70" />
      ))}
    </ul>
  )
}

const iconProps = {
  width: 14,
  height: 14,
  viewBox: '0 0 16 16',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.5,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
}

function PlusIcon() {
  return (
    <svg {...iconProps}>
      <path d="M8 3v10M3 8h10" />
    </svg>
  )
}

function PencilIcon() {
  return (
    <svg {...iconProps}>
      <path d="M10.5 2.5l3 3L6 13H3v-3z" />
    </svg>
  )
}

function TrashIcon() {
  return (
    <svg {...iconProps}>
      <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.5 8.5h6l.5-8.5" />
    </svg>
  )
}
