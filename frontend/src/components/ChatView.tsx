import { useState, type FormEvent } from 'react'
import { api, type RunView } from '../api/client'
import { AnswerView } from './AnswerView'

const STARTER_QUESTIONS = ['Which distribution hubs are most at risk?']

type Turn = { id: string; text: string; run?: RunView; error?: string }

export function ChatView() {
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const pending = turns.some((t) => !t.run && !t.error)

  async function send(text: string) {
    const question = text.trim()
    if (!question || pending) return
    const id = crypto.randomUUID()
    setTurns((prev) => [...prev, { id, text: question }])
    setDraft('')
    try {
      let cid = conversationId
      if (!cid) {
        cid = (await api.createConversation(question.slice(0, 80))).id
        setConversationId(cid)
      }
      const run = await api.sendMessage(cid, question)
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, run } : t)))
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err)
      setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, error: message } : t)))
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    void send(draft)
  }

  return (
    <div className="flex flex-col gap-6">
      {turns.length === 0 && (
        <div className="flex flex-wrap gap-2">
          {STARTER_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => void send(q)}
              className="rounded-full border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:border-slate-400"
            >
              {q}
            </button>
          ))}
        </div>
      )}
      {turns.map((t) => (
        <section key={t.id} className="space-y-3">
          <p className="ml-auto w-fit max-w-[80%] rounded-lg bg-slate-800 px-4 py-2 text-white">
            {t.text}
          </p>
          {t.run && <AnswerView run={t.run} />}
          {t.error && (
            <p className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              Request failed: {t.error}
            </p>
          )}
          {!t.run && !t.error && <p className="text-sm text-slate-500">Analyzing…</p>}
        </section>
      ))}
      <form onSubmit={onSubmit} className="sticky bottom-4 flex gap-2">
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={2000}
          placeholder="Ask about weather risk across your hubs…"
          aria-label="Question"
          className="flex-1 rounded-lg border border-slate-300 bg-white px-4 py-2 shadow-sm outline-none focus:border-slate-500"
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
