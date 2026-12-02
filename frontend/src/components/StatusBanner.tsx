import type { ReactNode } from 'react'
import { CircleX, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { RunView } from '../api/client'
import { Icon } from './Icon'

type Props = {
  run: RunView
  onRetry?: () => void
  busy?: boolean
}

type Tone = 'warn' | 'danger'

const TONE: Record<Tone, { box: string; title: string; button: string }> = {
  warn: {
    box: 'border-warn/25 bg-warn-soft',
    title: 'text-warn',
    button: 'border-warn/30 text-warn hover:bg-warn-soft',
  },
  danger: {
    box: 'border-danger/25 bg-danger-soft',
    title: 'text-danger',
    button: 'border-danger/30 text-danger hover:bg-danger-soft',
  },
}

/** What happened to a run that did not fully succeed, in words a user can act on (M5b). Partial and failed
 * runs say what stopped them (the backend's readable `error.message`, never raw exception text: that is in
 * the Analysis trace) and offer a retry when it can help. Source failures for some hubs (QA-17) are a
 * separate warning: those values are marked unavailable in the components and asking again may fill them.
 * Each block has a title word and an icon, so colour is never the only signal. */
export function StatusBanner({ run, onRetry, busy }: Props) {
  const issues = run.source_issues ?? []
  const hasData = (run.components ?? []).length > 0
  const retry = run.error?.retryable && onRetry ? onRetry : undefined
  return (
    <>
      {run.status === 'partial' && (
        <Banner tone="warn" role="status" icon={TriangleAlert} title="Partial result">
          <p>
            {run.error?.message ?? 'The analysis stopped early.'}{' '}
            {hasData
              ? 'The data retrieved before it stopped is shown below, without a written explanation.'
              : 'No data was retrieved before it stopped.'}
          </p>
          {retry && <RetryButton tone="warn" onRetry={retry} busy={busy} />}
        </Banner>
      )}
      {run.status === 'failed' && (
        <Banner
          tone="danger"
          role="alert"
          icon={CircleX}
          title="The analysis could not be completed."
        >
          {run.error && <p>{run.error.message}</p>}
          {retry && <RetryButton tone="danger" onRetry={retry} busy={busy} />}
        </Banner>
      )}
      {issues.length > 0 && (
        <Banner
          tone="warn"
          role="status"
          icon={TriangleAlert}
          title="Some source data is unavailable"
        >
          <ul className="space-y-0.5">
            {issues.map((issue) => (
              <li key={`${issue.source}-${issue.code}`}>{issue.message}</li>
            ))}
          </ul>
          {issues.some((i) => i.retryable) && onRetry && run.status === 'complete' && (
            <RetryButton tone="warn" onRetry={onRetry} busy={busy} label="Ask again" />
          )}
        </Banner>
      )}
    </>
  )
}

function Banner({
  tone,
  role,
  icon,
  title,
  children,
}: {
  tone: Tone
  role: 'status' | 'alert'
  icon: LucideIcon
  title: string
  children: ReactNode
}) {
  const t = TONE[tone]
  return (
    <div
      role={role}
      className={`flex gap-3 rounded-control border px-4 py-3 text-body text-ink-2 ${t.box}`}
    >
      <Icon icon={icon} className={`mt-[3px] ${t.title}`} />
      <div className="min-w-0 space-y-1">
        <p className={`font-medium ${t.title}`}>{title}</p>
        {children}
      </div>
    </div>
  )
}

function RetryButton({
  tone,
  onRetry,
  busy,
  label = 'Retry',
}: {
  tone: Tone
  onRetry: () => void
  busy?: boolean
  label?: string
}) {
  return (
    <button
      type="button"
      disabled={busy}
      onClick={onRetry}
      className={`mt-2 rounded-full border bg-surface px-3 py-1 text-meta disabled:opacity-50 ${TONE[tone].button}`}
    >
      {label}
    </button>
  )
}
