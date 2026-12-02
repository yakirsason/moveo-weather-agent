import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, isNetworkError, type RunView } from '../api/client'
import { WelcomeView } from '../views/WelcomeView'
import { AnswerView } from './AnswerView'

type Turn = {
  id: string
  text: string
  startedAt: number
  run?: RunView
  error?: { message: string; network: boolean }
}

function Pending({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <p className="flex items-center gap-2 text-meta text-muted" role="status" aria-live="polite">
      <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-accent" />
      Analyzing… {seconds} s
    </p>
  )
}

type Props = {
  /** Resume this conversation (its RunViews are loaded once on mount); null starts a new one. */
  initialConversationId?: string | null
  /** The first question created the conversation. */
  onConversationCreated?: (id: string) => void
  /** A question was answered (or failed): the sidebar refreshes its order and previews. */
  onActivity?: () => void
  /** The conversation to resume no longer exists (deleted elsewhere): start a new analysis instead. */
  onMissing?: () => void
}

type Loading = { state: 'idle' } | { state: 'loading' } | { state: 'error'; message: string }

function turnsFrom(runs: RunView[]): Turn[] {
  return runs.map((run) => ({ id: run.run_id, text: run.user_text, startedAt: 0, run }))
}

function errorMessage(err: unknown, fallback: string): string {
  if (isNetworkError(err)) return fallback
  return err instanceof Error ? err.message : String(err)
}

/** The chat workspace of one conversation. Empty conversation = the welcome screen (§9.5). Resuming loads
 * the stored RunViews (M4b), so follow-ups continue with the restored history on the server. */
export function ChatView({
  initialConversationId = null,
  onConversationCreated,
  onActivity,
  onMissing,
}: Props) {
  const [conversationId, setConversationId] = useState<string | null>(initialConversationId)
  const [turns, setTurns] = useState<Turn[]>([])
  const [loading, setLoading] = useState<Loading>(
    initialConversationId ? { state: 'loading' } : { state: 'idle' },
  )
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState('')
  const latest = useRef<HTMLElement>(null)
  const pending = turns.some((t) => !t.run && !t.error)

  useEffect(() => {
    if (!initialConversationId) return
    let cancelled = false
    api
      .getConversation(initialConversationId)
      .then((detail) => {
        if (cancelled) return
        setTurns(turnsFrom(detail.runs ?? []))
        setLoading({ state: 'idle' })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof ApiError && err.status === 404 && onMissing) {
          onMissing()
          return
        }
        setLoading({
          state: 'error',
          message: errorMessage(
            err,
            'Cannot reach the backend. Check that it is running, then retry.',
          ),
        })
      })
    return () => {
      cancelled = true
    }
  }, [initialConversationId, attempt, onMissing])

  // Follow the conversation: when a question is added (or a conversation is resumed), bring the latest turn's
  // start into view, so the question and the "Analyzing" indicator are never hidden behind the sticky input.
  // The answer then grows below the question; no jump to the end when it arrives.
  const lastId = turns.length ? turns[turns.length - 1].id : null
  useEffect(() => {
    if (!lastId) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    latest.current?.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  }, [lastId])

  async function run(id: string, question: string) {
    try {
      let cid = conversationId
      if (!cid) {
        cid = (await api.createConversation(question.slice(0, 80))).id
        setConversationId(cid)
        onConversationCreated?.(cid)
      }
      const view = await api.sendMessage(cid, question)
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, run: view } : t)))
    } catch (err) {
      const network = isNetworkError(err)
      const message = errorMessage(
        err,
        'Cannot reach the backend. Check that it is running, then retry.',
      )
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, error: { message, network } } : t)))
    } finally {
      onActivity?.()
    }
  }

  function send(text: string) {
    const question = text.trim()
    if (!question || pending) return
    const id = crypto.randomUUID()
    setTurns((prev) => [...prev, { id, text: question, startedAt: Date.now() }])
    setDraft('')
    void run(id, question)
  }

  function retry(turn: Turn) {
    if (pending) return
    setTurns((prev) =>
      prev.map((t) =>
        t.id === turn.id ? { ...t, run: undefined, error: undefined, startedAt: Date.now() } : t,
      ),
    )
    void run(turn.id, turn.text)
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(draft)
  }

  if (loading.state !== 'idle') {
    return loading.state === 'loading' ? (
      <p className="text-body text-muted" role="status" aria-busy="true">
        Loading conversation…
      </p>
    ) : (
      <div
        role="alert"
        className="rounded-control border border-danger/25 bg-danger-soft px-4 py-3 text-body text-danger"
      >
        <p>Could not open this conversation: {loading.message}</p>
        <button
          type="button"
          onClick={() => {
            setLoading({ state: 'loading' })
            setAttempt((a) => a + 1)
          }}
          className="mt-2 rounded-control border border-danger/30 bg-surface px-3 py-1 text-meta hover:bg-danger-soft"
        >
          Retry
        </button>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-8">
      {turns.length === 0 && <WelcomeView onAsk={send} disabled={pending} />}
      {turns.map((t) => (
        <section
          key={t.id}
          ref={t.id === lastId ? latest : undefined}
          className="scroll-mt-16 space-y-3 md:scroll-mt-6"
        >
          <p className="ml-auto w-fit max-w-[80%] rounded-panel bg-subtle px-4 py-2 text-prose text-ink">
            {t.text}
          </p>
          {t.run && t.run.status === 'running' && (
            <p className="text-meta text-muted" role="status">
              This question was still running when the conversation was opened. Reopen it later to
              see the answer.
            </p>
          )}
          {t.run && t.run.status !== 'running' && (
            <AnswerView run={t.run} busy={pending} onSuggestion={send} onRetry={() => retry(t)} />
          )}
          {t.error && (
            <div
              role="alert"
              className="rounded-control border border-danger/25 bg-danger-soft px-4 py-3 text-body text-danger"
            >
              <p>
                {t.error.network ? 'Network error: ' : 'Request failed: '}
                {t.error.message}
              </p>
              <button
                type="button"
                disabled={pending}
                onClick={() => retry(t)}
                className="mt-2 rounded-control border border-danger/30 bg-surface px-3 py-1 text-meta hover:bg-danger-soft disabled:opacity-50"
              >
                Retry
              </button>
            </div>
          )}
          {!t.run && !t.error && <Pending startedAt={t.startedAt} />}
        </section>
      ))}
      <form
        onSubmit={onSubmit}
        className="sticky bottom-0 -mx-2 flex gap-2 bg-page/95 px-2 py-3 backdrop-blur"
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={2000}
          disabled={pending}
          placeholder={
            pending ? 'Waiting for the analysis…' : 'Ask about weather risk across your hubs…'
          }
          aria-label="Question"
          className="min-w-0 flex-1 rounded-control border border-line-strong bg-surface px-4 py-2 text-body text-ink shadow-panel outline-none placeholder:text-faint focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:bg-subtle"
        />
        <button
          type="submit"
          disabled={pending || !draft.trim()}
          className="rounded-control bg-accent px-4 py-2 text-body font-medium text-on-accent enabled:hover:bg-accent-strong disabled:opacity-40"
        >
          Ask
        </button>
      </form>
    </div>
  )
}
