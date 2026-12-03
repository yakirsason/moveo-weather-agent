// Shared pieces of the Hubs view and its location dialog (M12e). Kept local to the hub track: shared design
// tokens stay in index.css.

// Small buttons get a taller hit area on touch screens.
export const BUTTON =
  'inline-flex items-center gap-1 rounded-full border border-line-strong bg-surface px-2.5 py-0.5 text-caption text-ink-2 hover:bg-subtle hover:text-ink disabled:opacity-40 pointer-coarse:py-1.5'
export const PRIMARY =
  'inline-flex items-center gap-1.5 rounded-full bg-accent px-3 py-1.5 text-body font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40'
export const CONFIRM =
  'rounded-full bg-accent px-2.5 py-0.5 text-caption font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40 pointer-coarse:py-1.5'
export const DANGER =
  'rounded-full bg-danger px-2.5 py-0.5 text-caption font-medium text-white hover:opacity-90 disabled:opacity-40 pointer-coarse:py-1.5'
export const INPUT =
  'text-field rounded-control border border-line-strong bg-surface px-3 py-1.5 text-ink outline-none placeholder:text-faint focus:border-accent focus:ring-2 focus:ring-accent/15'
/** An input whose value cannot be saved (with aria-invalid and a FieldError, D81 U1). */
export const INVALID = 'border-danger/60 focus:border-danger focus:ring-danger/15'
/** A round icon-only button (the row menu trigger, the dialog's close button). */
export const ICON_BUTTON =
  'inline-flex size-8 shrink-0 items-center justify-center rounded-full text-muted hover:bg-subtle hover:text-ink aria-expanded:bg-subtle aria-expanded:text-ink pointer-coarse:size-10'

export function ErrorNote({ text }: { text: string }) {
  return (
    <p
      role="alert"
      className="rounded-control border border-danger/20 bg-danger-soft px-3 py-2 text-body text-danger"
    >
      {text}
    </p>
  )
}

/** The inline message under a field that cannot be saved (D81 U1); the field points to it with
 * aria-describedby and sets aria-invalid. */
export function FieldError({ id, text }: { id: string; text: string }) {
  return (
    <p id={id} className="w-full text-caption text-danger">
      {text}
    </p>
  )
}
