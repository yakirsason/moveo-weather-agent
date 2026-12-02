import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, isNetworkError, type RunView } from '../api/client'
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
    <p className="flex items-center gap-2 text-sm text-slate-500" role="status" aria-live="polite">
      <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-sky-500" />
      Analyzing… {seconds} s
    </p>
  )
}

/** The chat workspace of one conversation. Empty conversation = the welcome screen (§9.5). */
export function ChatView() {
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const bottom = useRef<HTMLDivElement>(null)
  const pending = turns.some((t) => !t.run && !t.error)

  // follow the conversation: scroll when a question is added and when its answer or error arrives
  const progress = turns.map((t) => `${t.id}:${t.run ? 'r' : t.error ? 'e' : 'p'}`).join(',')
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [progress])

  async function run(id: string, question: string) {
    try {
      let cid = conversationId
      if (!cid) {
        cid = (await api.createConversation(question.slice(0, 80))).id
        setConversationId(cid)
      }
      const view = await api.sendMessage(cid, question)
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, run: view } : t)))
    } catch (err) {
      const network = isNetworkError(err)
      const message = network
        ? 'Cannot reach the backend. Check that it is running, then retry.'
        : err instanceof Error
          ? err.message
          : String(err)
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, error: { message, network } } : t)))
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

  return (
    <div className="flex flex-col gap-8">
      {turns.length === 0 && <WelcomeView onAsk={send} disabled={pending} />}
      {turns.map((t) => (
        <section key={t.id} className="space-y-3">
          <p className="ml-auto w-fit max-w-[80%] rounded-lg bg-slate-800 px-4 py-2 text-white">
            {t.text}
          </p>
          {t.run && (
            <AnswerView run={t.run} busy={pending} onSuggestion={send} onRetry={() => retry(t)} />
          )}
          {t.error && (
            <div
              role="alert"
              className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
            >
              <p>
                {t.error.network ? 'Network error: ' : 'Request failed: '}
                {t.error.message}
              </p>
              <button
                type="button"
                disabled={pending}
                onClick={() => retry(t)}
                className="mt-2 rounded-md border border-red-300 bg-white px-3 py-1 hover:bg-red-100 disabled:opacity-50"
              >
                Retry
              </button>
            </div>
          )}
          {!t.run && !t.error && <Pending startedAt={t.startedAt} />}
        </section>
      ))}
      <div ref={bottom} />
      <form
        onSubmit={onSubmit}
        className="sticky bottom-0 -mx-2 flex gap-2 bg-slate-50/95 px-2 py-3 backdrop-blur"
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
          className="flex-1 rounded-lg border border-slate-300 bg-white px-4 py-2 shadow-sm outline-none focus:border-slate-500 disabled:bg-slate-100"
        />
        <button
          type="submit"
          disabled={pending || !draft.trim()}
          className="rounded-lg bg-slate-800 px-4 py-2 text-white disabled:opacity-40"
        >
          Ask
        </button>
      </form>
    </div>
  )
}
