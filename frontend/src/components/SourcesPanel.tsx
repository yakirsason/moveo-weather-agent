import type { ReactNode } from 'react'
import type { LimitationView, SourceRef } from '../api/client'

/** A quiet disclosure row: chevron, title and a muted count, opening to an indented panel. Shared by
 * Sources, Limitations and the Analysis trace. */
export function Section({
  title,
  meta,
  children,
}: {
  title: string
  meta?: string
  children: ReactNode
}) {
  return (
    <details className="group text-body text-ink-2">
      <summary className="flex w-fit cursor-pointer select-none items-center gap-1.5 rounded-control py-1 pr-2 text-meta text-muted hover:text-ink">
        <svg
          viewBox="0 0 16 16"
          aria-hidden="true"
          className="h-3.5 w-3.5 transition-transform group-open:rotate-90"
        >
          <path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
        <span className="text-ink-2 group-hover:text-ink">{title}</span>
        {meta && <span className="tabular-nums">{meta}</span>}
      </summary>
      <div className="mt-1 mb-2 ml-[0.4375rem] border-l border-line pl-4">{children}</div>
    </details>
  )
}

/** Sources and periods: citation/attribution statements, dataset versions, access times, freshness. */
export function SourcesPanel({ sources }: { sources: SourceRef[] }) {
  if (sources.length === 0) return null
  return (
    <Section title="Sources" meta={String(sources.length)}>
      <ul className="space-y-3 py-1">
        {sources.map((s) => (
          <li key={`${s.name}-${s.dataset_version ?? ''}`}>
            <p className="flex flex-wrap items-baseline gap-x-2">
              <a
                className="font-medium text-accent underline-offset-2 hover:underline"
                href={s.url}
                target="_blank"
                rel="noreferrer"
              >
                {s.name}
              </a>
              {s.dataset_version && (
                <span className="text-meta text-muted">version {s.dataset_version}</span>
              )}
              {s.accessed_at && (
                <span className="text-meta text-muted">
                  retrieved {new Date(s.accessed_at).toLocaleString()}
                </span>
              )}
              {s.stale && (
                <span className="rounded-chip bg-warn-soft px-1.5 text-caption text-warn">
                  cached copy (source unavailable)
                </span>
              )}
            </p>
            <p className="mt-0.5 max-w-[72ch] text-meta text-muted">{s.attribution_text}</p>
          </li>
        ))}
      </ul>
    </Section>
  )
}

/** Canonical place for methodological limitations (QA-05). */
export function LimitationsPanel({ limitations }: { limitations: LimitationView[] }) {
  if (limitations.length === 0) return null
  return (
    <Section title="Limitations" meta={String(limitations.length)}>
      <ul className="max-w-[72ch] list-disc space-y-1.5 py-1 pl-4 marker:text-faint">
        {limitations.map((l) => (
          <li key={l.code}>{l.text}</li>
        ))}
      </ul>
    </Section>
  )
}
