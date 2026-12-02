// D74 U14: the composer's Enter rule. A touch-capable desktop reports a coarse primary pointer but also has a
// fine one (mouse or trackpad): Enter must send there. Only a device without any fine pointer (a phone)
// keeps return for a new line.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { enterSends } from '../composer.ts'

const enter = { key: 'Enter', shiftKey: false, isComposing: false }

test('Enter sends wherever a fine pointer exists, even with a coarse primary pointer', () => {
  assert.equal(enterSends(enter, true), true)
})

test('on a device without any fine pointer (a phone), return adds a line', () => {
  assert.equal(enterSends(enter, false), false)
})

test('Shift+Enter, IME composition and other keys never send', () => {
  assert.equal(enterSends({ ...enter, shiftKey: true }, true), false)
  assert.equal(enterSends({ ...enter, isComposing: true }, true), false)
  assert.equal(enterSends({ ...enter, key: 'a' }, true), false)
})
