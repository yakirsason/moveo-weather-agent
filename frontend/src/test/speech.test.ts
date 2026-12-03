// Voice input wrapper (M10, D70 V1), driven by a fake recognizer: no browser, no microphone.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  createDictation,
  listeningStatus,
  mergeTranscript,
  recognizerConstructor,
  SPEECH_DISCLOSURE,
  speechErrorMessage,
  speechSupported,
  STARTING_STATUS,
  type DictationEvents,
  type RecognitionResultEvent,
  type Recognizer,
} from '../speech.ts'

class FakeRecognizer implements Recognizer {
  static instances: FakeRecognizer[] = []
  static failStart = false
  lang = ''
  interimResults = false
  continuous = true
  maxAlternatives = 5
  onresult: Recognizer['onresult'] = null
  onerror: Recognizer['onerror'] = null
  onend: Recognizer['onend'] = null
  onaudiostart: Recognizer['onaudiostart'] = null
  calls: string[] = []
  constructor() {
    FakeRecognizer.instances.push(this)
  }
  start() {
    this.calls.push('start')
    if (FakeRecognizer.failStart) throw new Error('InvalidStateError')
  }
  stop() {
    this.calls.push('stop')
  }
  abort() {
    this.calls.push('abort')
  }
  /** Emit a result list: each entry is [transcript, isFinal]. */
  emit(...results: [string, boolean][]) {
    const list = results.map(([transcript, isFinal]) =>
      Object.assign([{ transcript }], { isFinal }),
    )
    this.onresult?.({ resultIndex: 0, results: list } as unknown as RecognitionResultEvent)
  }
  /** The browser began capturing audio (the microphone permission was granted). */
  capture() {
    this.onaudiostart?.()
  }
  fail(error: string) {
    this.onerror?.({ error })
    this.onend?.()
  }
}

function setup() {
  FakeRecognizer.instances = []
  FakeRecognizer.failStart = false
  const log: string[] = []
  const events: DictationEvents = {
    onText: ({ final, interim }) => log.push(`text:${final}|${interim}`),
    onState: (state) => log.push(state),
    onError: ({ code, message }) => log.push(`error:${code}:${message}`),
  }
  const dictation = createDictation(FakeRecognizer, events)
  return { dictation, log, rec: () => FakeRecognizer.instances.at(-1)! }
}

test('availability: standard or webkit-prefixed constructor, else none', () => {
  assert.equal(recognizerConstructor({ SpeechRecognition: FakeRecognizer }), FakeRecognizer)
  assert.equal(recognizerConstructor({ webkitSpeechRecognition: FakeRecognizer }), FakeRecognizer)
  assert.equal(recognizerConstructor({}), null)
  assert.equal(recognizerConstructor({ SpeechRecognition: 'not a constructor' }), null)
  assert.equal(recognizerConstructor(undefined), null)
  assert.equal(speechSupported({}), false)
  assert.equal(speechSupported(globalThis), false) // Node has no speech recognition
})

test('start configures one en-US single-utterance session with interim results', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  dictation.start() // a session is already starting: no second recognizer
  assert.equal(FakeRecognizer.instances.length, 1)
  assert.deepEqual(rec().calls, ['start'])
  assert.equal(rec().lang, 'en-US')
  assert.equal(rec().interimResults, true)
  assert.equal(rec().continuous, false)
  assert.equal(rec().maxAlternatives, 1)
  assert.equal(dictation.state, 'starting') // not listening before the browser captures audio
  assert.deepEqual(log, ['starting'])
})

test('D81 U3: "listening" only once audio capture began (permission granted), never on the click', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  assert.equal(dictation.state, 'starting')
  rec().capture()
  assert.equal(dictation.state, 'listening')
  rec().capture() // repeated event: no duplicate transition
  dictation.start() // already listening: no second recognizer
  assert.equal(FakeRecognizer.instances.length, 1)
  rec().onend?.()
  assert.deepEqual(log, ['starting', 'listening', 'idle'])
})

test('D81 U3: a denied permission goes from starting straight to the error, never to listening', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().fail('not-allowed')
  assert.equal(dictation.state, 'idle')
  assert.deepEqual(log, ['starting', `error:not-allowed:${speechErrorMessage('not-allowed')}`, 'idle'])
})

test('D81 U3: a browser without audiostart switches to listening on its first result', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().emit(['Compare', false])
  assert.equal(dictation.state, 'listening')
  assert.deepEqual(log, ['starting', 'listening', 'text:|Compare'])
})

test('D81 U3: cancelling while starting ends the session and ignores a late audiostart', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  const r = rec()
  dictation.cancel()
  assert.equal(r.onaudiostart, null)
  r.capture()
  assert.equal(dictation.state, 'idle')
  assert.deepEqual(log, ['starting', 'idle'])
})

test('interim results are replaced; final results are kept', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().capture()
  rec().emit(['Compare', false])
  rec().emit(['Compare Miami', false])
  rec().emit(['Compare Miami and Houston', true])
  rec().onend?.()
  assert.deepEqual(log, [
    'starting',
    'listening',
    'text:|Compare',
    'text:|Compare Miami',
    'text:Compare Miami and Houston|',
    'idle',
  ])
  assert.equal(dictation.state, 'idle')
})

test('final and interim parts of one session are reported separately', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().emit(['Compare Miami', true], [' and Houston ', false])
  assert.equal(log.at(-1), 'text:Compare Miami|and Houston')
})

test('stop asks the browser to finish; its final result still arrives', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().capture()
  dictation.stop()
  assert.deepEqual(rec().calls, ['start', 'stop'])
  rec().emit(['Houston', true])
  rec().onend?.()
  assert.deepEqual(log, ['starting', 'listening', 'text:Houston|', 'idle'])
})

test('an "aborted" error after a user stop is not reported', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  rec().capture()
  dictation.stop()
  rec().fail('aborted')
  assert.deepEqual(log, ['starting', 'listening', 'idle'])
})

test('cancel aborts at once and drops later events', () => {
  const { dictation, log, rec } = setup()
  dictation.start()
  const r = rec()
  dictation.cancel()
  assert.deepEqual(r.calls, ['start', 'abort'])
  assert.equal(r.onresult, null)
  assert.equal(dictation.state, 'idle')
  dictation.cancel() // idle: no-op
  assert.deepEqual(log, ['starting', 'idle'])
})

test('each error code is reported with its own message, then listening ends', () => {
  for (const code of ['not-allowed', 'no-speech', 'network', 'aborted', 'audio-capture']) {
    const { dictation, log, rec } = setup()
    dictation.start()
    rec().capture()
    rec().fail(code)
    assert.deepEqual(log, [
      'starting',
      'listening',
      `error:${code}:${speechErrorMessage(code)}`,
      'idle',
    ])
  }
})

test('error messages are distinct and tell the user what to do', () => {
  const codes = ['not-allowed', 'no-speech', 'network', 'aborted', 'audio-capture', 'other']
  const messages = codes.map(speechErrorMessage)
  assert.equal(new Set(messages).size, codes.length)
  assert.match(speechErrorMessage('not-allowed'), /^Microphone permission was denied/)
  assert.equal(speechErrorMessage('service-not-allowed'), speechErrorMessage('not-allowed'))
  assert.match(speechErrorMessage('network'), /internet connection/)
  assert.match(speechErrorMessage('audio-capture'), /No microphone/)
})

test('a start the browser refuses ends listening with an error', () => {
  const { dictation, log } = setup()
  FakeRecognizer.failStart = true
  dictation.start()
  assert.equal(dictation.state, 'idle')
  assert.deepEqual(log, ['starting', 'idle', `error:unavailable:${speechErrorMessage('x')}`])
})

test('a new session starts after the previous one ended', () => {
  const { dictation, rec } = setup()
  dictation.start()
  rec().onend?.()
  dictation.start()
  assert.equal(FakeRecognizer.instances.length, 2)
  assert.equal(dictation.state, 'starting')
})

test('mergeTranscript appends to the draft with one space and respects maxLength', () => {
  assert.equal(mergeTranscript('', 'Compare Miami', 2000), 'Compare Miami')
  assert.equal(mergeTranscript('Hubs:', 'Compare  Miami ', 2000), 'Hubs: Compare Miami')
  assert.equal(mergeTranscript('Hubs: ', 'Miami', 2000), 'Hubs: Miami')
  assert.equal(mergeTranscript('Draft', '   ', 2000), 'Draft')
  assert.equal(mergeTranscript('abc', 'defgh', 6), 'abc de')
  assert.equal(mergeTranscript('x'.repeat(10), 'more', 8), 'x'.repeat(8))
})

test('interim text is replaceable: merging is always from the pre-dictation draft', () => {
  const base = 'Question:'
  assert.equal(mergeTranscript(base, 'Compare Mia', 2000), 'Question: Compare Mia')
  assert.equal(
    mergeTranscript(base, 'Compare Miami and Houston', 2000),
    'Question: Compare Miami and Houston',
  )
})

test('the first listening status discloses who processes the audio; later ones are short', () => {
  assert.match(
    SPEECH_DISCLOSURE,
    /browser's speech service .*Google\/Microsoft.*this app never receives audio/,
  )
  assert.equal(listeningStatus(true), `Listening… Esc stops. ${SPEECH_DISCLOSURE}`)
  assert.equal(listeningStatus(false), 'Listening… Review the text, then press Ask. Esc stops.')
  assert.ok(!listeningStatus(false).includes('speech service'))
})

test('D81 U3: the starting status is neutral: it never claims to be listening', () => {
  assert.ok(!/listening/i.test(STARTING_STATUS))
  assert.match(STARTING_STATUS, /^Starting the microphone/)
})
