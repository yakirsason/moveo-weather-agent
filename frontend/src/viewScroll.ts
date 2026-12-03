// Page scroll between the sections (D81 U2). The window scrolls (not an inner panel), so without this a
// section opened at the previous section's scroll offset. Kept free of React for the Node unit tests.

export type Section = 'analyst' | 'hubs' | 'alerts'

/** Where the page scrolls when the section changes: Hubs and Alerts start at the top; the Analyst (kept
 * mounted) returns to `analystY`, the position its reader left it at. Null: same section, do not move. */
export function scrollOnSwitch(from: Section, to: Section, analystY: number): number | null {
  if (from === to) return null
  return to === 'analyst' ? analystY : 0
}
