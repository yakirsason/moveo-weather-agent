// Hub display names in the Hubs view (D81 U1, U6): empty-name validation and the name a relocation proposes.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { HUB_NAME_REQUIRED, hubNameError, relocationName } from '../hubNames.ts'

test('D81 U1: an empty or whitespace-only hub name is invalid; anything else is accepted', () => {
  for (const blank of ['', ' ', '   ', '\t', '\n  ']) assert.equal(hubNameError(blank), HUB_NAME_REQUIRED)
  assert.equal(hubNameError('Memphis, TN'), null)
  assert.equal(hubNameError('  Gulf DC  '), null)
  assert.match(HUB_NAME_REQUIRED, /^Enter a hub name/)
})

const loc = (name: string, state: string) => ({ name, state })

test('D81 U6: a relocation to another state proposes the Census-state name', () => {
  // The owner's case: "Memphis, MI" moved to Memphis, Tennessee.
  assert.equal(relocationName('Memphis, MI', loc('Memphis, TN', 'TN'), 'place'), 'Memphis, TN')
  assert.equal(
    relocationName('Detroit, MI', loc('Davidson County, TN', 'TN'), 'coordinates'),
    'Davidson County, TN',
  )
  assert.equal(
    relocationName('Memphis, TN', loc('125 N MAIN ST, MS', 'MS'), 'address'),
    '125 N MAIN ST, MS',
  )
})

test('D81 U6: a relocation to another place (same state) proposes the new place name', () => {
  assert.equal(relocationName('Houston, TX', loc('Dallas, TX', 'TX'), 'place'), 'Dallas, TX')
})

test('D81 U6: no proposal when the name would not change or names no other place', () => {
  // Same name (any case or spacing): the current behaviour, no name field.
  assert.equal(relocationName('Memphis, TN', loc('Memphis, TN', 'TN'), 'place'), null)
  assert.equal(relocationName(' memphis, tn ', loc('Memphis, TN', 'TN'), 'place'), null)
  // Same state by address or coordinates: the "Place, ST" name still holds; no street or county name.
  assert.equal(relocationName('Memphis, TN', loc('125 N MAIN ST, TN', 'TN'), 'address'), null)
  assert.equal(relocationName('Memphis, TN', loc('Shelby County, TN', 'TN'), 'coordinates'), null)
  // A custom name (not "Place, ST") is the user's own: it is kept.
  assert.equal(relocationName('Gulf Coast DC', loc('Memphis, TN', 'TN'), 'place'), null)
  assert.equal(relocationName('Memphis DC #2', loc('Nashville, TN', 'TN'), 'place'), null)
})
