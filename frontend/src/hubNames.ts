// Hub display names in the Hubs view (D81): kept free of React so the Node unit tests can drive them
// (src/test/hubNames.test.ts). The backend checks names again (hubs.check_hub_name); these rules only spare
// the user a refused request and say what to fix.

/** The inline message under an empty name field (U1). */
export const HUB_NAME_REQUIRED = 'Enter a hub name. It cannot be empty.'

/** U1: the problem with a hub name the user typed, or null when it can be saved. Whitespace-only is empty
 * (the backend strips names). */
export function hubNameError(name: string): string | null {
  return name.trim() ? null : HUB_NAME_REQUIRED
}

/** "Memphis, TN": the place-and-state form the Add flow proposes (D73 H1). */
const PLACE_STATE = /^(.*\S)\s*,\s*([A-Za-z]{2})$/

/**
 * U6: the name a relocation proposes, or null to keep the current name (no name field, as before).
 * Only a name in the proposed "Place, ST" form is replaced, since it names a location: when the new location
 * is in another state, or (for a place search) another place, the proposal is the validated location's
 * Census-state name. A custom name ("Gulf Coast DC") is the user's own and is kept.
 */
export function relocationName(
  current: string,
  proposed: { name: string; state: string },
  kind: 'place' | 'address' | 'coordinates',
): string | null {
  const now = PLACE_STATE.exec(current.trim())
  if (!now) return null
  const next = proposed.name.trim()
  if (next.toLowerCase() === current.trim().toLowerCase()) return null
  const otherState = now[2].toUpperCase() !== proposed.state.toUpperCase()
  const nextPlace = PLACE_STATE.exec(next)?.[1] ?? next
  const otherPlace = kind === 'place' && now[1].toLowerCase() !== nextPlace.toLowerCase()
  return otherState || otherPlace ? next : null
}
