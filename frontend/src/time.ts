// Last-activity labels for the conversation sidebar: the time for today, "Yesterday", the weekday within a week,
// otherwise the date. Local time; `now` is injectable for tests.

const DAY_MS = 24 * 60 * 60 * 1000

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

export function activityLabel(iso: string, now: Date = new Date(), locale?: string): string {
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return ''
  const days = Math.round((startOfDay(now) - startOfDay(when)) / DAY_MS)
  if (days <= 0) return when.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })
  if (days === 1) return 'Yesterday'
  if (days < 7) return when.toLocaleDateString(locale, { weekday: 'short' })
  const sameYear = when.getFullYear() === now.getFullYear()
  return when.toLocaleDateString(locale, {
    month: 'short',
    day: 'numeric',
    ...(sameYear ? {} : { year: 'numeric' }),
  })
}

/** The full timestamp, for the tooltip. */
export function activityTitle(iso: string, locale?: string): string {
  const when = new Date(iso)
  return Number.isNaN(when.getTime())
    ? ''
    : when.toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
}
