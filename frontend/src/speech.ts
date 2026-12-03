// Voice input (M10, D70 V1): a small wrapper over the browser's Web Speech API (`SpeechRecognition`, or
// `webkitSpeechRecognition` in Chrome/Edge). Dictation only: the transcript goes into the question box and the
// user presses Ask, so a misrecognition never sends a question by itself. The browser's speech service
// (Google in Chrome, Microsoft in Edge) processes the audio; this app never receives or stores audio.
//
// No React here, so the Node unit tests can drive it with a fake recognizer (src/test/speech.test.ts).

/** The DOM lib declares the event types but not the constructor, so the shape we use is declared locally. */
type Alternative = { readonly transcript: string }
type RecognitionResult = {
  readonly isFinal: boolean
  readonly length: number
  readonly [i: number]: Alternative
}
type RecognitionResultList = { readonly length: number; readonly [i: number]: RecognitionResult }

export type RecognitionResultEvent = {
  readonly resultIndex: number
  readonly results: RecognitionResultList
}
export type RecognitionErrorEvent = { readonly error: string; readonly message?: string }

export type Recognizer = {
  lang: string
  interimResults: boolean
  continuous: boolean
  maxAlternatives: number
  onresult: ((event: RecognitionResultEvent) => void) | null
  onerror: ((event: RecognitionErrorEvent) => void) | null
  onend: (() => void) | null
  /** Audio capture began: the microphone permission was granted and the browser is listening (D81 U3). */
  onaudiostart: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

export type RecognizerConstructor = new () => Recognizer

/** The recognizer constructor this browser offers, or null (Firefox, insecure origins, tests). */
export function recognizerConstructor(scope: unknown = globalThis): RecognizerConstructor | null {
  if (!scope || typeof scope !== 'object') return null
  const s = scope as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }
  const ctor = s.SpeechRecognition ?? s.webkitSpeechRecognition
  return typeof ctor === 'function' ? (ctor as RecognizerConstructor) : null
}

export function speechSupported(scope: unknown = globalThis): boolean {
  return recognizerConstructor(scope) !== null
}

/** Privacy disclosure (D70): the mic button's accessible description and tooltip, and the first status line. */
export const SPEECH_DISCLOSURE =
  "Audio is processed by your browser's speech service (e.g. Google/Microsoft); this app never receives audio."

/** The visible status while listening. The first session of a page also shows the disclosure, so keyboard
 * and touch users see it (a tooltip alone is mouse-only); later sessions show the shorter review hint. */
export function listeningStatus(firstSession: boolean): string {
  return firstSession
    ? `Listening… Esc stops. ${SPEECH_DISCLOSURE}`
    : 'Listening… Review the text, then press Ask. Esc stops.'
}

/** The visible status between the click and the start of audio capture (D81 U3): neutral, never "Listening". */
export const STARTING_STATUS = 'Starting the microphone… Allow access if the browser asks.'

/** The user-facing message for a recognition error code (SpeechRecognitionErrorEvent.error). */
export function speechErrorMessage(code: string): string {
  switch (code) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'Microphone permission was denied. Allow the microphone for this site in the browser, or type your question.'
    case 'no-speech':
      return 'No speech was heard. Press the microphone and try again, or type your question.'
    case 'network':
      return 'Speech recognition needs an internet connection in this browser. Check the connection, or type your question.'
    case 'aborted':
      return 'Dictation was interrupted. Press the microphone to try again.'
    case 'audio-capture':
      return 'No microphone was found. Connect one and try again, or type your question.'
    default:
      return 'Dictation is not available right now. Type your question instead.'
  }
}

/**
 * The question box text during dictation: the draft from before dictation started, then the dictated text,
 * joined by one space and capped at `maxLength` (the input's limit). Interim text is passed in again on every
 * result, so it is replaced rather than accumulated.
 */
export function mergeTranscript(base: string, dictated: string, maxLength: number): string {
  const spoken = dictated.replace(/\s+/g, ' ').trim()
  if (!spoken) return base.slice(0, maxLength)
  const sep = base && !/\s$/.test(base) ? ' ' : ''
  return (base + sep + spoken).slice(0, maxLength)
}

/** Final and interim text of one recognition session, from the full results list. */
export function transcriptOf(results: RecognitionResultList): { final: string; interim: string } {
  const final: string[] = []
  const interim: string[] = []
  for (let i = 0; i < results.length; i++) {
    const result = results[i]
    const text = result.length > 0 ? result[0].transcript.trim() : ''
    if (text) (result.isFinal ? final : interim).push(text)
  }
  return { final: final.join(' '), interim: interim.join(' ') }
}

/**
 * The dictation session (D81 U3): `starting` from the click until the browser reports that audio capture
 * began (the microphone permission was granted), then `listening`, and `idle` when the session ends for any
 * reason (finished, stopped, cancelled, denied). Only `listening` may say "Listening" to the user.
 */
export type DictationState = 'idle' | 'starting' | 'listening'

export type DictationEvents = {
  /** Called on every result: the session's final text so far and the current (replaceable) interim text. */
  onText(text: { final: string; interim: string }): void
  /** The session state changed (see DictationState). */
  onState(state: DictationState): void
  /** A recognition error, with its code and user message. Followed by onState('idle'). */
  onError(error: { code: string; message: string }): void
}

export type Dictation = {
  readonly state: DictationState
  /** Start a session (a no-op while one is starting or listening). The browser asks for the microphone on
   * first use; the state is `starting` until audio capture begins. */
  start(): void
  /** Stop listening; the browser still delivers the final result for what was heard. */
  stop(): void
  /** Stop at once and drop any pending result and event (unmount, the user typed, or the question was sent). */
  cancel(): void
}

/** A dictation controller: one recognizer per session, `en-US`, interim results on, single utterance. */
export function createDictation(
  Ctor: RecognizerConstructor,
  events: DictationEvents,
  lang = 'en-US',
): Dictation {
  let active: Recognizer | null = null
  let state: DictationState = 'idle'
  let userStopped = false

  function set(next: DictationState) {
    if (state === next) return
    state = next
    events.onState(next)
  }

  function detach(rec: Recognizer) {
    rec.onresult = null
    rec.onerror = null
    rec.onend = null
    rec.onaudiostart = null
  }

  function finish(rec: Recognizer) {
    if (active !== rec) return
    detach(rec)
    active = null
    set('idle')
  }

  return {
    get state() {
      return state
    },
    start() {
      if (active) return
      let rec: Recognizer
      try {
        rec = new Ctor()
      } catch {
        events.onError({ code: 'unavailable', message: speechErrorMessage('unavailable') })
        return
      }
      rec.lang = lang
      rec.interimResults = true
      rec.continuous = false
      rec.maxAlternatives = 1
      // Listening is reported when audio capture begins, i.e. after the permission prompt was accepted. A
      // browser that never fires audiostart still switches on its first result.
      rec.onaudiostart = () => {
        if (active === rec) set('listening')
      }
      rec.onresult = (event) => {
        if (active !== rec) return
        set('listening')
        events.onText(transcriptOf(event.results))
      }
      rec.onerror = (event) => {
        if (active !== rec) return
        // A stop the user asked for can surface as "aborted" in some browsers: not an error to report.
        if (event.error === 'aborted' && userStopped) return
        events.onError({ code: event.error, message: speechErrorMessage(event.error) })
      }
      rec.onend = () => finish(rec)
      active = rec
      userStopped = false
      set('starting')
      try {
        rec.start()
      } catch {
        // InvalidStateError (already started elsewhere) or a blocked context.
        finish(rec)
        events.onError({ code: 'unavailable', message: speechErrorMessage('unavailable') })
      }
    },
    stop() {
      if (!active) return
      userStopped = true
      active.stop()
    },
    cancel() {
      const rec = active
      if (!rec) return
      finish(rec)
      rec.abort()
    },
  }
}
