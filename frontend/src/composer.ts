// Composer keyboard rule (M12, D74 U8/U14). Enter sends and Shift+Enter adds a line. On a phone or tablet
// keyboard, return adds a line and the send button sends, as in messaging apps.
//
// Pointer media queries are not reliable for this: a Windows desktop Chrome was seen reporting
// `(any-pointer: fine)` false and `(pointer: coarse)` true with no touch screen at all, so Enter only added a
// line there. The device is therefore told apart by what the browser says it is: a mobile user agent (or
// `userAgentData.mobile`), or an iPad that presents itself as a Mac but has touch points. Everything else,
// including touch-screen laptops, is a desktop where Enter sends.

export type EnterKey = { key: string; shiftKey: boolean; isComposing: boolean }

export type DeviceInfo = { userAgent: string; maxTouchPoints: number; uaMobile?: boolean }

/** Is this a phone or tablet, where return adds a line? */
export function isMobileDevice(d: DeviceInfo): boolean {
  if (d.uaMobile === true) return true
  if (/Android|iPhone|iPad|iPod|Mobi/i.test(d.userAgent)) return true
  return /Macintosh/.test(d.userAgent) && d.maxTouchPoints > 1 // iPadOS desktop-mode user agent
}

/** Does this key press send the question? */
export function enterSends(e: EnterKey, mobile: boolean): boolean {
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return false
  return !mobile
}

/** The current browser's device info. */
export function currentDevice(): DeviceInfo {
  const nav = navigator as Navigator & { userAgentData?: { mobile?: boolean } }
  return {
    userAgent: nav.userAgent,
    maxTouchPoints: nav.maxTouchPoints ?? 0,
    uaMobile: nav.userAgentData?.mobile,
  }
}
