// Composer keyboard rule (M12, D74 U8/U14). Enter sends and Shift+Enter adds a line. On a device with no fine
// pointer at all (a phone or tablet keyboard), return adds a line and the send button sends, as in messaging
// apps. A touch-capable laptop or desktop can report a coarse *primary* pointer while a mouse or trackpad is
// attached, so the check is "is there any fine pointer" (`any-pointer: fine`), not "is the primary pointer
// coarse": Enter then sends there.

export type EnterKey = { key: string; shiftKey: boolean; isComposing: boolean }

/** Does this key press send the question? `anyFinePointer`: `matchMedia('(any-pointer: fine)').matches`. */
export function enterSends(e: EnterKey, anyFinePointer: boolean): boolean {
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return false
  return anyFinePointer
}

/** Whether the device has any fine pointer (mouse, trackpad, pen). Without `matchMedia` assume it does. */
export function hasFinePointer(): boolean {
  return window.matchMedia?.('(any-pointer: fine)').matches ?? true
}
