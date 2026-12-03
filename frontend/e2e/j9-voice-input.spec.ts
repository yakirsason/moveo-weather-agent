// J9 Voice input (M10, D70 V1): dictation into the question box with a fake SpeechRecognition injected before
// the app loads (no microphone, no speech service). The transcript only fills the box; nothing is sent until
// the user presses Ask. Unsupported browsers get no mic button; a denied permission shows its message.
import { expect, test, type Page } from '@playwright/test'
import { openAnalyst, toolCalls, type Run } from './support.ts'

const QUESTION = 'Compare Miami and Houston in terms of hurricane and flood exposure.'
const DISCLOSURE =
  /^Audio is processed by your browser's speech service \(e\.g\. Google\/Microsoft\); this app never receives audio\.$/

type FakeMode = 'transcript' | 'not-allowed' | 'prompt'

/** Install a fake `SpeechRecognition` / `webkitSpeechRecognition`. "transcript": start() begins audio capture
 * (`audiostart`, as a browser does once the microphone is allowed), emits an interim result and waits;
 * `window.__speech.finish(text)` (or stop()) emits the final result and ends. "not-allowed": start() fails like
 * a denied microphone permission (no audiostart). "prompt" (D81 U3): start() waits, like a browser showing its
 * permission prompt, until `window.__speech.grant()`. Calls are recorded in `window.__speech.calls`. */
async function installFakeSpeech(page: Page, mode: FakeMode): Promise<void> {
  await page.addInitScript((mode: FakeMode) => {
    type Handler = ((e: unknown) => void) | null
    const state = {
      calls: [] as string[],
      finish: (_text?: string) => {},
      grant: () => {},
      config: {} as object,
    }
    const results = (text: string, isFinal: boolean) => [
      Object.assign([{ transcript: text }], { isFinal }),
    ]
    class FakeRecognition {
      lang = ''
      interimResults = false
      continuous = true
      maxAlternatives = 0
      onresult: Handler = null
      onerror: Handler = null
      onend: Handler = null
      onaudiostart: Handler = null
      private heard = ''
      start() {
        state.calls.push('start')
        state.config = {
          lang: this.lang,
          interimResults: this.interimResults,
          continuous: this.continuous,
        }
        const capture = () => {
          this.onaudiostart?.(undefined)
          this.heard = 'Compare Miami'
          this.onresult?.({ resultIndex: 0, results: results(this.heard, false) })
        }
        if (mode === 'prompt') state.grant = capture
        else
          setTimeout(() => {
            if (mode === 'not-allowed') {
              this.onerror?.({ error: 'not-allowed' })
              this.onend?.(undefined)
              return
            }
            capture()
          }, 50)
        state.finish = (text = this.heard) => {
          this.onresult?.({ resultIndex: 0, results: results(text, true) })
          this.onend?.(undefined)
        }
      }
      stop() {
        state.calls.push('stop')
        setTimeout(() => state.finish(), 0)
      }
      abort() {
        state.calls.push('abort')
        this.onend?.(undefined)
      }
    }
    // Recent Chrome has both names: replace both, so the real (microphone) recognizer is never used.
    Object.assign(window, {
      SpeechRecognition: FakeRecognition,
      webkitSpeechRecognition: FakeRecognition,
      __speech: state,
    })
  }, mode)
}

type SpeechState = { calls: string[]; config: Record<string, unknown> }
const speechState = (page: Page) =>
  page.evaluate(() => (window as unknown as { __speech: SpeechState }).__speech)

/** POSTs that would start an analysis (create conversation or send a message). */
function recordPosts(page: Page): string[] {
  const posts: string[] = []
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname
    if (r.method() === 'POST' && path.startsWith('/api/conversations')) posts.push(path)
  })
  return posts
}

test('J9: dictation fills the question box; nothing is sent before Ask', async ({ page }) => {
  await installFakeSpeech(page, 'transcript')
  const posts = recordPosts(page)
  await openAnalyst(page)
  const box = page.getByRole('textbox', { name: 'Question' })
  const mic = page.getByRole('button', { name: 'Dictate question' })
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  // The privacy disclosure is the button's accessible description (keyboard/screen reader) and its tooltip.
  await expect(mic).toHaveAccessibleDescription(DISCLOSURE)
  await expect(mic).toHaveAttribute('title', /this app never receives audio\.$/)

  await box.fill('Hubs:')
  await mic.click()
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  // The first session shows the disclosure in the visible status line (touch and keyboard users).
  await expect(page.getByText(/^Listening…/)).toHaveText(
    "Listening… Esc stops. Audio is processed by your browser's speech service (e.g. Google/Microsoft); this app never receives audio.",
  )
  await expect(box).toHaveValue('Hubs: Compare Miami') // interim text, after the existing draft
  expect((await speechState(page)).config).toEqual({
    lang: 'en-US',
    interimResults: true,
    continuous: false,
  })

  // The final result replaces the interim text; listening ends on its own.
  await page.evaluate(
    (q) => (window as unknown as { __speech: { finish(t: string): void } }).__speech.finish(q),
    QUESTION,
  )
  await expect(box).toHaveValue(`Hubs: ${QUESTION}`)
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText(/^Listening…/)).toHaveCount(0)
  // Never auto-send: the question waits in the box for the user.
  await page.waitForTimeout(500)
  expect(posts).toEqual([])
  await expect(page.getByRole('heading', { name: 'Your distribution network' })).toBeVisible()

  // The user reviews, edits and presses Ask: the ordinary POST path answers it.
  await box.fill(QUESTION)
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === 'POST' && /\/api\/conversations\/[^/]+\/messages$/.test(r.url()),
  )
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  const run = (await (await response).json()) as Run
  expect(run.status).toBe('complete')
  expect(run.user_text).toBe(QUESTION)
  expect(toolCalls(run)).toEqual(['compare_hubs'])
  await expect(page.locator('article').first()).toBeVisible()
  await expect(box).toHaveValue('')
})

test('J9: Escape stops listening and keeps what was heard', async ({ page }) => {
  await installFakeSpeech(page, 'transcript')
  const posts = recordPosts(page)
  await openAnalyst(page)
  const box = page.getByRole('textbox', { name: 'Question' })
  const mic = page.getByRole('button', { name: 'Dictate question' })
  await mic.click()
  await expect(box).toHaveValue('Compare Miami')
  await page.keyboard.press('Escape')
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  await expect(box).toHaveValue('Compare Miami')
  expect((await speechState(page)).calls).toEqual(['start', 'stop'])

  // A later session shows the shorter review hint; the disclosure stays the button's description.
  await mic.click()
  await expect(page.getByText(/^Listening…/)).toHaveText(
    'Listening… Review the text, then press Ask. Esc stops.',
  )
  await expect(mic).toHaveAccessibleDescription(DISCLOSURE)
  // Wait for the fake recognizer's result before stopping (as in the first session), so Escape never races it.
  await expect(box).toHaveValue('Compare Miami Compare Miami') // appended after the existing draft
  await page.keyboard.press('Escape')
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  await expect(box).toHaveValue('Compare Miami Compare Miami') // kept after stopping
  expect(posts).toEqual([])
})

test('J9: no mic button when the browser has no speech recognition', async ({ page }) => {
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, unknown>
    delete w.SpeechRecognition
    delete w.webkitSpeechRecognition
  })
  await openAnalyst(page)
  await expect(page.getByRole('textbox', { name: 'Question' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ask', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Dictate question' })).toHaveCount(0)
})

test('J9: a denied microphone permission shows its message', async ({ page }) => {
  await installFakeSpeech(page, 'not-allowed')
  const posts = recordPosts(page)
  await openAnalyst(page)
  const mic = page.getByRole('button', { name: 'Dictate question' })
  await mic.click()
  await expect(page.getByRole('alert')).toContainText('Microphone permission was denied')
  await expect(page.getByText(/^Listening…/)).toHaveCount(0) // never claimed to listen
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByRole('textbox', { name: 'Question' })).toHaveValue('')
  // Typing clears the message; the user can still ask by text.
  await page.getByRole('textbox', { name: 'Question' }).fill('Compare Miami and Houston')
  await expect(page.getByText(/Microphone permission was denied/)).toHaveCount(0)
  expect(posts).toEqual([])
})

test('J9 (D81 U3): "Listening" only after the microphone is allowed and capture starts', async ({
  page,
}) => {
  await installFakeSpeech(page, 'prompt')
  await openAnalyst(page)
  const box = page.getByRole('textbox', { name: 'Question' })
  const mic = page.getByRole('button', { name: 'Dictate question' })
  await mic.click()
  // The browser is still asking for the microphone: a neutral line, no "Listening".
  await expect(page.getByText(/^Starting the microphone…/)).toBeVisible()
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  await page.waitForTimeout(300)
  await expect(page.getByText(/^Listening…/)).toHaveCount(0)
  await expect(box).toHaveAttribute('placeholder', 'Ask about weather risk…')

  // Allowed: audio capture starts, and only now the status says "Listening".
  await page.evaluate(() => (window as unknown as { __speech: { grant(): void } }).__speech.grant())
  await expect(page.getByText(/^Listening…/)).toBeVisible()
  await expect(page.getByText(/^Starting the microphone…/)).toHaveCount(0)
  await expect(box).toHaveValue('Compare Miami')
  await page.keyboard.press('Escape')
  await expect(mic).toHaveAttribute('aria-pressed', 'false')

  // A second click (or Escape) while the browser still asks withdraws the request; nothing listens.
  await mic.click()
  await expect(page.getByText(/^Starting the microphone…/)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(mic).toHaveAttribute('aria-pressed', 'false')
  await expect(page.getByText(/^Starting the microphone…/)).toHaveCount(0)
  expect((await speechState(page)).calls).toEqual(['start', 'stop', 'start', 'abort'])
})
