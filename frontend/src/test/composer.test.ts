// D74 U14: the composer's Enter rule. Enter sends on every desktop, including one whose browser reports a coarse
// pointer and no fine one (seen on a Windows desktop Chrome); only a phone or tablet keeps return for a new line.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { enterSends, isMobileDevice } from '../composer.ts'

const enter = { key: 'Enter', shiftKey: false, isComposing: false }
const WINDOWS_CHROME =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36'
const MAC_SAFARI =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Safari/605.1.15'
const IPHONE =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1'
const ANDROID =
  'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0 Mobile Safari/537.36'

test('desktops are not mobile, including a Windows touch laptop and a Mac', () => {
  assert.equal(isMobileDevice({ userAgent: WINDOWS_CHROME, maxTouchPoints: 0 }), false)
  assert.equal(isMobileDevice({ userAgent: WINDOWS_CHROME, maxTouchPoints: 10 }), false)
  assert.equal(isMobileDevice({ userAgent: MAC_SAFARI, maxTouchPoints: 0 }), false)
})

test('phones and tablets are mobile, including an iPad in desktop mode', () => {
  assert.equal(isMobileDevice({ userAgent: IPHONE, maxTouchPoints: 5 }), true)
  assert.equal(isMobileDevice({ userAgent: ANDROID, maxTouchPoints: 5 }), true)
  assert.equal(isMobileDevice({ userAgent: MAC_SAFARI, maxTouchPoints: 5 }), true)
  assert.equal(
    isMobileDevice({ userAgent: WINDOWS_CHROME, maxTouchPoints: 0, uaMobile: true }),
    true,
  )
})

test('Enter sends on a desktop; on a phone or tablet return adds a line', () => {
  assert.equal(enterSends(enter, false), true)
  assert.equal(enterSends(enter, true), false)
})

test('Shift+Enter, IME composition and other keys never send', () => {
  assert.equal(enterSends({ ...enter, shiftKey: true }, false), false)
  assert.equal(enterSends({ ...enter, isComposing: true }, false), false)
  assert.equal(enterSends({ ...enter, key: 'a' }, false), false)
})
