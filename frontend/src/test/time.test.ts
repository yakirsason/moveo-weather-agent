// Sidebar last-activity labels (M4b).
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { activityLabel, activityTitle } from '../time.ts'

const NOW = new Date(2026, 11, 2, 15, 30) // local time, 2 Dec 2026 (a Wednesday)

function local(y: number, m: number, d: number, h = 9, min = 5): string {
  return new Date(y, m, d, h, min).toISOString()
}

test('today shows the time', () => {
  assert.equal(activityLabel(local(2026, 11, 2, 9, 5), NOW, 'en-GB'), '09:05')
})

test('yesterday and the last week', () => {
  assert.equal(activityLabel(local(2026, 11, 1), NOW, 'en-GB'), 'Yesterday')
  assert.equal(activityLabel(local(2026, 10, 28), NOW, 'en-GB'), 'Sat')
})

test('older dates show the day, and the year only when it differs', () => {
  assert.equal(activityLabel(local(2026, 10, 2), NOW, 'en-GB'), '2 Nov')
  assert.equal(activityLabel(local(2025, 10, 2), NOW, 'en-GB'), '2 Nov 2025')
})

test('invalid timestamps give an empty label', () => {
  assert.equal(activityLabel('not a date', NOW), '')
  assert.equal(activityTitle('not a date'), '')
})
