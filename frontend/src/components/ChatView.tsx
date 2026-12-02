import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { ArrowDown, ArrowUp, LoaderCircle, Mic } from 'lucide-react'
import { api, ApiError, isNetworkError, type RunView } from '../api/client'
import {
  createDictation,
  listeningStatus,
  mergeTranscript,
  recognizerConstructor,
  SPEECH_DISCLOSURE,
  type Dictation,
} from '../speech'
import { enterSends, hasFinePointer } from '../composer'
import { WelcomeView } from '../views/WelcomeView'
import { AnswerView } from './AnswerView'
import { Icon } from './Icon'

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
  // The live region announces "Analyzing…" once; the ticking counter is visual only (otherwise a screen
  // reader would announce every second).
  return (
    <p className="flex items-center gap-2 text-meta text-muted" role="status" aria-live="polite">
      <span
        aria-hidden="true"
        className="inline-block h-2 w-2 animate-pulse rounded-full bg-accent"
      />
      Analyzing…
      <span aria-hidden="true" className="tabular-nums">
        {' '}
        {seconds} s
      </span>
    </p>
  )
}

/** Within this distance of the page end (px) the reader is back to following the conversation. */
const NEAR_END_PX = 160

/** Round icon buttons inside the composer (a larger hit area on touch screens). */
const ROUND =
  'flex h-9 w-9 shrink-0 items-center justify-center rounded-full disabled:opacity-60 pointer-coarse:h-10 pointer-coarse:w-10'

/** Would this one-line text fit in the question box with the buttons beside it (the collapsed layout)?
 * Measured from the box and the buttons themselves, so the answer is the same in either layout (in the
 * expanded one the buttons' row is stretched to the full width). */
function fitsBesideControls(
  el: HTMLTextAreaElement,
  text: string,
  controls: HTMLElement | null,
): boolean {
  const box = el.parentElement
  const ctx = document.createElement('canvas').getContext('2d')
  if (!box || !ctx) return false
  const style = getComputedStyle(el)
  const boxStyle = getComputedStyle(box)
  ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
  const buttons = [...(controls?.children ?? [])].filter((b) => b.getClientRects().length > 0)
  const buttonsWidth = buttons.length
    ? buttons[buttons.length - 1].getBoundingClientRect().right -
      buttons[0].getBoundingClientRect().left
    : 0
  const room =
    box.clientWidth -
    parseFloat(boxStyle.paddingLeft) -
    parseFloat(boxStyle.paddingRight) -
    buttonsWidth -
    parseFloat(style.paddingLeft) -
    parseFloat(style.paddingRight) -
    12 // the gap beside the buttons, and a safety margin
  return ctx.measureText(text).width < room
}

/** The question box limit (characters); dictated text is capped at it too. */
const MAX_QUESTION = 2000

/** Mouse tooltip of the mic button; the disclosure is also its accessible description and first status. */
const VOICE_TIP = `Dictate your question, review it, then press Ask. ${SPEECH_DISCLOSURE}`

type Props = {
  /** Resume this conversation (its RunViews are loaded once on mount); null starts a new one. */
  initialConversationId?: string | null
  /** The first question created the conversation. */
  onConversationCreated?: (id: string) => void
  /** A question was answered (or failed): the sidebar refreshes its order and previews. */
  onActivity?: () => void
  /** The conversation to resume no longer exists (deleted elsewhere): start a new analysis instead. */
  onMissing?: () => void
  /** Put the cursor in the question box on mount ("New analysis"). */
  focusComposer?: boolean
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
  focusComposer = false,
}: Props) {
  const [conversationId, setConversationId] = useState<string | null>(initialConversationId)
  const [turns, setTurns] = useState<Turn[]>([])
  const [loading, setLoading] = useState<Loading>(
    initialConversationId ? { state: 'loading' } : { state: 'idle' },
  )
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState('')
  const composer = useRef<HTMLTextAreaElement>(null)
  const composerBox = useRef<HTMLDivElement>(null)
  const composerControls = useRef<HTMLDivElement>(null)
  const [expanded, setExpanded] = useState(false)
  const pending = turns.some((t) => !t.run && !t.error)

  // Voice input (M10, D70 V1): dictation into the question box, never an automatic send. The mic button is
  // rendered only when the browser offers speech recognition.
  const [speechCtor] = useState(() => recognizerConstructor(window))
  const [listening, setListening] = useState(false)
  const [voiceError, setVoiceError] = useState<string | null>(null)
  const dictation = useRef<Dictation | null>(null)
  const dictationBase = useRef('') // the draft when dictation started; dictated text is merged after it
  // The first listening session shows the privacy disclosure in the visible status line (keyboard and
  // touch users never see the tooltip); the button's accessible description always carries it.
  const [firstSession, setFirstSession] = useState(true)
  const startedOnce = useRef(false)
  const voiceHintId = useId()

  function toggleDictation() {
    if (!speechCtor) return
    dictation.current ??= createDictation(speechCtor, {
      onText: ({ final, interim }) =>
        setDraft(mergeTranscript(dictationBase.current, `${final} ${interim}`, MAX_QUESTION)),
      onListening: setListening,
      onError: ({ message }) => setVoiceError(message),
    })
    const d = dictation.current
    if (d.listening) {
      d.stop()
      return
    }
    setVoiceError(null)
    setFirstSession(!startedOnce.current)
    startedOnce.current = true
    dictationBase.current = draft
    d.start()
  }

  // The microphone is released when the view goes away and while an analysis is pending.
  useEffect(() => () => dictation.current?.cancel(), [])
  useEffect(() => {
    if (pending) dictation.current?.cancel()
  }, [pending])
  // Escape stops listening (the browser still delivers what it heard).
  useEffect(() => {
    if (!listening) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dictation.current?.stop()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [listening])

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

  useEffect(() => {
    if (focusComposer) composer.current?.focus()
  }, [focusComposer])

  // The question box grows with its text (up to its CSS max-height, then it scrolls) and shrinks after
  // sending. It switches to the expanded layout (text on top, buttons below) once the text needs a second
  // line, and back when the text fits one line beside the buttons again. Collapsed, the box is one line and
  // is not measured (right after a layout switch the row can report a zero-width text area for one frame,
  // which once left an empty box at its maximum height); expanded, the text area takes its text's height.
  useLayoutEffect(() => {
    const el = composer.current
    if (!el) return
    const next =
      draft !== '' &&
      (draft.includes('\n') || !fitsBesideControls(el, draft, composerControls.current))
    if (next !== expanded) {
      setExpanded(next)
      return
    }
    if (!expanded) {
      el.style.height = ''
      return
    }
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [draft, expanded])

  // Follow the conversation (M12). When a question is added (or a conversation is resumed), bring the new
  // turn's start into view, so the question and the "Analyzing" indicator are never hidden behind the sticky
  // input. When the answer arrives, the view follows it only if the reader is still following: nothing moved
  // the page up since the question was sent, or the reader is back near the end. A reader who scrolled up to
  // read earlier answers is not moved; a "New answer" pill offers the jump instead. Scrolling is instant when
  // the reader prefers reduced motion. (Direction, not only distance: the smooth scroll to a new question
  // runs downwards and must not count as "scrolled away" if the answer arrives while it is still moving.)
  const lastId = turns.length ? turns[turns.length - 1].id : null
  const following = useRef(true)
  const lastY = useRef(0)
  const answering = useRef<string | null>(null) // the turn waiting for its answer
  const [unseen, setUnseen] = useState<string | null>(null) // an answer that arrived out of view

  const reveal = useCallback((id: string) => {
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    document
      .querySelector(`[data-turn="${CSS.escape(id)}"]`)
      ?.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  }, [])

  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY
      const doc = document.documentElement
      if (doc.scrollHeight - (y + window.innerHeight) < NEAR_END_PX) {
        following.current = true
        setUnseen(null)
      } else if (y < lastY.current - 2) {
        following.current = false
      }
      lastY.current = y
    }
    lastY.current = window.scrollY
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
    }
  }, [])

  useEffect(() => {
    if (!lastId) return
    following.current = true
    reveal(lastId)
  }, [lastId, reveal])

  const waiting = turns.find((t) => !t.run && !t.error)?.id ?? null
  useEffect(() => {
    if (waiting) {
      answering.current = waiting
      return
    }
    const done = answering.current
    answering.current = null
    if (!done) return
    if (following.current) reveal(done)
    else setUnseen(done)
  }, [waiting, reveal])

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
    dictation.current?.cancel() // a late result must not refill the box after sending
    setVoiceError(null)
    setUnseen(null)
    setTurns((prev) => [...prev, { id, text: question, startedAt: Date.now() }])
    setDraft('')
    void run(id, question)
  }

  function retry(turn: Turn) {
    if (pending) return
    setUnseen(null)
    following.current = true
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
          className="mt-2 rounded-full border border-danger/30 bg-surface px-3 py-1 text-meta hover:bg-danger-soft"
        >
          Retry
        </button>
      </div>
    )
  }

  return (
    <div className="flex flex-1 flex-col gap-8">
      {turns.length === 0 && <WelcomeView onAsk={send} disabled={pending} />}
      {turns.map((t, i) => (
        // Each question after the first starts a new block under a hairline.
        <section
          key={t.id}
          data-turn={t.id}
          className={`scroll-mt-20 space-y-3 md:scroll-mt-6 ${i > 0 ? 'border-t border-line pt-8' : ''}`}
        >
          {/* The question stands out from the answers (M12, D74): a solid accent bubble with white, medium-weight
              text (6.6:1), one less-rounded corner, on the right. The text keeps its own direction (Hebrew right
              to left); the bubble stays on the right (physical margin and corner, not logical ones, which would follow
              the text's direction). Answers stay plain prose on the page. */}
          <p
            dir="auto"
            className="ml-auto w-fit max-w-[85%] rounded-panel rounded-br-md bg-accent px-4 py-2.5 text-start text-prose font-medium break-words whitespace-pre-wrap text-on-accent shadow-panel md:max-w-[75%]"
          >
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
                className="mt-2 rounded-full border border-danger/30 bg-surface px-3 py-1 text-meta hover:bg-danger-soft disabled:opacity-50"
              >
                Retry
              </button>
            </div>
          )}
          {!t.run && !t.error && <Pending startedAt={t.startedAt} />}
        </section>
      ))}
      {/* The composer (M12, D74): pinned to the bottom of the viewport (mt-auto in a full-height column,
          then sticky while the conversation scrolls above it), clear of the iOS home indicator. One rounded
          container holds an auto-growing question box and round mic and send buttons: on one line they sit
          to the right of the text; once the text wraps, it spans the full width and the buttons move to a
          row below. */}
      <form
        onSubmit={onSubmit}
        className="sticky bottom-0 mt-auto -mx-2 space-y-2 bg-page/95 px-2 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur"
      >
        {/* Announced once when it appears; the answer itself is not moved into view (see above). */}
        <div
          aria-live="polite"
          className="pointer-events-none absolute inset-x-0 -top-11 flex justify-center"
        >
          {unseen && (
            <button
              type="button"
              onClick={() => {
                reveal(unseen)
                setUnseen(null)
              }}
              className="pointer-events-auto flex items-center gap-1.5 rounded-full border border-line-strong bg-surface px-3 py-1.5 text-meta font-medium text-ink-2 shadow-pop hover:text-ink"
            >
              New answer
              <Icon icon={ArrowDown} size={14} />
            </button>
          )}
        </div>
        <div
          ref={composerBox}
          data-expanded={expanded ? 'true' : undefined}
          className={`flex rounded-composer border border-line-strong shadow-panel focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/15 ${
            expanded ? 'flex-col gap-1 p-2' : 'items-center gap-1 p-1.5'
          } ${pending ? 'bg-subtle' : 'bg-surface'}`}
        >
          <textarea
            ref={composer}
            rows={1}
            value={draft}
            onChange={(e) => {
              // Typing takes over from dictation: no later result overwrites the edit.
              dictation.current?.cancel()
              setVoiceError(null)
              setDraft(e.target.value)
            }}
            onKeyDown={(e) => {
              // Enter sends and Shift+Enter starts a new line. Only on a device without any fine pointer
              // (a phone keyboard) return adds a new line and the send button sends (composer.ts, D74 U14).
              const key = {
                key: e.key,
                shiftKey: e.shiftKey,
                isComposing: e.nativeEvent.isComposing,
              }
              if (!enterSends(key, hasFinePointer())) return
              e.preventDefault()
              send(draft)
            }}
            maxLength={MAX_QUESTION}
            disabled={pending}
            placeholder={
              pending
                ? 'Waiting for the analysis…'
                : listening
                  ? 'Listening…'
                  : 'Ask about weather risk…'
            }
            aria-label="Question"
            dir="auto"
            className={`text-field block max-h-[min(40dvh,10rem)] min-w-0 resize-none overflow-y-auto bg-transparent px-3 py-2 text-ink outline-none placeholder:text-faint disabled:text-muted ${
              expanded ? 'w-full' : 'flex-1'
            }`}
          />
          <div
            ref={composerControls}
            className={`flex shrink-0 items-center gap-1.5 ${expanded ? 'justify-end' : ''}`}
          >
            {speechCtor && (
              <button
                type="button"
                onClick={toggleDictation}
                disabled={pending}
                aria-pressed={listening}
                aria-label="Dictate question"
                aria-describedby={voiceHintId}
                title={VOICE_TIP}
                className={`${ROUND} relative ${
                  listening
                    ? 'bg-accent-soft text-accent ring-2 ring-accent/25'
                    : 'bg-subtle text-ink-2 enabled:hover:bg-line enabled:hover:text-ink'
                }`}
              >
                <Icon icon={Mic} />
                {listening && (
                  <span
                    aria-hidden
                    className="absolute top-1.5 right-1.5 h-1.5 w-1.5 animate-pulse rounded-full bg-accent"
                  />
                )}
                <span id={voiceHintId} hidden>
                  {SPEECH_DISCLOSURE}
                </span>
              </button>
            )}
            {/* No cancel API: while an analysis runs the button shows a spinner and stays disabled. */}
            <button
              type="submit"
              disabled={pending || !draft.trim()}
              aria-label="Ask"
              title={pending ? 'Analyzing…' : 'Ask (Enter)'}
              className={`${ROUND} bg-accent text-on-accent enabled:hover:bg-accent-strong disabled:bg-line disabled:text-muted`}
            >
              <Icon
                icon={pending ? LoaderCircle : ArrowUp}
                className={pending ? 'animate-spin' : ''}
              />
            </button>
          </div>
        </div>
        {speechCtor && (
          <p
            aria-live="polite"
            className={listening ? 'flex items-start gap-2 px-1 text-meta text-muted' : 'sr-only'}
          >
            {listening && (
              <>
                <span
                  aria-hidden
                  className="mt-[5px] inline-block h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent"
                />
                <span>{listeningStatus(firstSession)}</span>
              </>
            )}
          </p>
        )}
        {voiceError && (
          <p
            role="alert"
            className="rounded-control border border-danger/25 bg-danger-soft px-3 py-2 text-meta text-danger"
          >
            {voiceError}
          </p>
        )}
      </form>
    </div>
  )
}
