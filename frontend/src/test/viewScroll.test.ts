// Page scroll between the sections (D81 U2): a new section starts at the top; the Analyst gets back the
// position its reader left it at.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { scrollOnSwitch } from '../viewScroll.ts'

test('D81 U2: Hubs and Alerts open at the top', () => {
  assert.equal(scrollOnSwitch('analyst', 'hubs', 1800), 0)
  assert.equal(scrollOnSwitch('analyst', 'alerts', 1800), 0)
  assert.equal(scrollOnSwitch('hubs', 'alerts', 0), 0)
  assert.equal(scrollOnSwitch('alerts', 'hubs', 0), 0)
})

test('D81 U2: back on the Analyst the remembered chat position returns', () => {
  assert.equal(scrollOnSwitch('hubs', 'analyst', 1800), 1800)
  assert.equal(scrollOnSwitch('alerts', 'analyst', 0), 0)
})

test('D81 U2: staying on the same section never moves the page', () => {
  for (const v of ['analyst', 'hubs', 'alerts'] as const) assert.equal(scrollOnSwitch(v, v, 500), null)
})
