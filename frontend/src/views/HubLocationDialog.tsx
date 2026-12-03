// The one location search for Add hub and Relocate (M12e, D77). A modal dialog: a full-height sheet on
// phones (input at the top, results scrolling under it, attribution at the bottom), a compact panel from
// 640 px. Every location still goes through the backend resolver: search -> explicit choice -> the seven
// validation checks -> an explicit Activate / Apply. Nothing is chosen automatically.
//
// Search: popular US cities before typing; place names autocomplete from 3 characters after 350 ms (only the
// latest query's response renders, see hubSearch.ts); street addresses and "lat, lon" are searched with Enter
// or the Search button. A combobox (input) controls a listbox (results): arrows move, Enter chooses, Escape
// leaves the list first and closes the dialog second.
//
// D81 U5: the confirmation (name field, error, Activate / Apply) is a footer outside the scrolling body, so it
// stays on screen in short viewports (1280×600, 390×600, 844×390): only the checks scroll. U1: an empty name
// cannot be saved. U6: a relocation that leaves a "Place, ST" name naming the wrong place proposes the new
// location's name in an editable field, applied with the relocation.
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { ChevronLeft, LoaderCircle, MapPin, Search, X } from 'lucide-react'
import { Icon } from '../components/Icon'
import {
  POPULAR_CITIES,
  candidateText,
  createSearch,
  queryKind,
  visibleSuggestions,
  type SearchState,
} from '../hubSearch'
import {
  errorText,
  hubsApi,
  type Hub,
  type HubCandidate,
  type HubValidation,
  type ResolveHubResponse,
  type SourceRef,
  type ValidationCheck,
} from './HubsViewApi'
import { hubNameError, relocationName } from '../hubNames'
import { BUTTON, ErrorNote, FieldError, ICON_BUTTON, INPUT, INVALID, PRIMARY } from './hubUi'

export type LocatorMode = { kind: 'add' } | { kind: 'relocate'; hub: Hub }
export type LocatorNotice = { text: string; hubId?: string }

const CHECK_LABELS: Record<ValidationCheck['check'], string> = {
  country: 'Country',
  county: 'County (FIPS)',
  region: 'Census region',
  timezone: 'Timezone',
  fema_record: 'FEMA NRI record',
  weather_availability: 'Weather data (Open-Meteo)',
  duplicate: 'Duplicate county',
}

const CHECK_STYLES: Record<ValidationCheck['status'], string> = {
  passed: 'text-ok',
  failed: 'text-danger',
  warning: 'text-warn',
  skipped: 'text-muted',
}

const CHECK_ICONS: Record<ValidationCheck['status'], string> = {
  passed: '✓',
  failed: '✗',
  warning: '!',
  skipped: '–',
}

type Option = { key: string; candidate?: HubCandidate; city?: string }

export function HubLocationDialog({
  mode,
  onClose,
  onDone,
}: {
  mode: LocatorMode
  onClose: () => void
  onDone: (notice: LocatorNotice) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const ids = useId()
  const listId = `${ids}-list`
  const relocating = mode.kind === 'relocate' ? mode.hub : null

  const [query, setQuery] = useState('')
  const [state, setState] = useState<SearchState<ResolveHubResponse>>({ status: 'idle' })
  const [expanded, setExpanded] = useState(false)
  const [active, setActive] = useState(-1)
  const [selected, setSelected] = useState<HubCandidate | null>(null)
  const [validation, setValidation] = useState<HubValidation | null>(null)
  const [validating, setValidating] = useState(false)
  const [validateError, setValidateError] = useState<string | null>(null)
  const [name, setName] = useState('')
  // Whether the confirmation shows the name field: always for Add; for Relocate only with a proposal (U6).
  const [nameField, setNameField] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const validationSeq = useRef(0)

  const [search] = useState(() =>
    createSearch<ResolveHubResponse>({
      run: (q, signal) => hubsApi.resolve(q, signal),
      onChange: (s) => {
        setState(s)
        if (s.status !== 'loading') {
          setActive(-1)
          setExpanded(false)
        }
      },
    }),
  )

  useEffect(() => {
    const d = dialog.current
    if (d && !d.open) d.showModal()
    input.current?.focus()
    return () => search.cancel()
  }, [search])

  const close = () => dialog.current?.close() // the native "close" event calls onClose

  // --- what the list shows
  const kind = queryKind(query)
  const result =
    state.status === 'done' ? state.result : state.status === 'loading' ? state.previous : null
  const loading = state.status === 'loading'
  const candidates = result?.candidates ?? []
  const { shown, more } = visibleSuggestions(candidates, expanded)
  const showPopular = kind === 'empty'
  const options: Option[] = showPopular
    ? POPULAR_CITIES.map((city) => ({ key: `city-${city}`, city }))
    : (kind === 'place' || kind === 'explicit') && result
      ? shown.map((c, i) => ({ key: `${c.source_id ?? i}-${c.lat}-${c.lon}`, candidate: c }))
      : []
  const listOpen = !selected && options.length > 0
  const optionId = (i: number) => `${ids}-opt-${i}`

  // Keep the keyboard-active option in view inside the scrolling list.
  useEffect(() => {
    if (active >= 0)
      document.getElementById(`${ids}-opt-${active}`)?.scrollIntoView?.({ block: 'nearest' })
  }, [active, ids])

  function onType(text: string) {
    setQuery(text)
    setActive(-1)
    search.type(text)
  }

  function runNow(text: string) {
    if (text.trim().length < 2) return
    void search.now(text)
  }

  function pickCity(city: string) {
    setQuery(city)
    runNow(city)
    input.current?.focus()
  }

  async function choose(candidate: HubCandidate) {
    if (!candidate.eligible) return
    search.cancel()
    const mine = ++validationSeq.current
    setActive(-1)
    setSelected(candidate)
    setValidation(null)
    setValidateError(null)
    setSaveError(null)
    setValidating(true)
    try {
      const v = await hubsApi.validate(candidate, relocating?.hub_id)
      if (mine !== validationSeq.current) return
      setValidation(v)
      const proposal =
        relocating && v.proposed
          ? relocationName(relocating.name, v.proposed, candidate.kind)
          : null
      setNameField(!relocating || proposal !== null)
      setName(relocating ? (proposal ?? relocating.name) : (v.proposed?.name ?? candidate.name))
    } catch (err) {
      if (mine === validationSeq.current) setValidateError(errorText(err))
    } finally {
      if (mine === validationSeq.current) setValidating(false)
    }
  }

  function backToResults() {
    validationSeq.current += 1
    setSelected(null)
    setValidation(null)
    setValidating(false)
    setValidateError(null)
    setSaveError(null)
    window.setTimeout(() => input.current?.focus(), 0)
  }

  function chooseOption(o: Option) {
    if (o.city) pickCity(o.city)
    else if (o.candidate) void choose(o.candidate)
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!listOpen) return
      e.preventDefault()
      const n = options.length
      setActive((i) => (e.key === 'ArrowDown' ? (i + 1 >= n ? 0 : i + 1) : i <= 0 ? n - 1 : i - 1))
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      if (listOpen && active >= 0 && active < options.length) chooseOption(options[active])
      else runNow(query)
      return
    }
    if (e.key === 'Escape' && active >= 0) {
      e.preventDefault() // leave the list first; a second Escape closes the dialog
      setActive(-1)
    }
  }

  const nameError = nameField ? hubNameError(name) : null

  async function save() {
    if (!selected || !validation?.ok || nameError) return
    setSaving(true)
    setSaveError(null)
    try {
      if (relocating) {
        const hub = await hubsApi.relocate(
          relocating.hub_id,
          selected,
          nameField ? name.trim() : undefined,
        )
        onDone({
          text:
            hub.name === relocating.name
              ? `Moved ${hub.name} to the new location.`
              : `Moved ${relocating.name} to the new location and renamed it ${hub.name}.`,
          hubId: hub.hub_id,
        })
      } else {
        const hub = await hubsApi.create(selected, name.trim())
        onDone({
          text: `Added ${hub.name}. It is available to the analyst now.`,
          hubId: hub.hub_id,
        })
      }
      close()
    } catch (err) {
      setSaveError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  // --- the polite status line for assistive technology
  const status = selected
    ? validating
      ? 'Validating location…'
      : ''
    : loading
      ? 'Searching…'
      : state.status === 'done' && kind !== 'empty'
        ? candidates.length === 0
          ? `No US locations match ${state.query}.`
          : `${candidates.length} ${candidates.length === 1 ? 'location' : 'locations'}${more ? `, ${shown.length} shown` : ''}.`
        : ''

  const title = relocating ? `Relocate ${relocating.name}` : 'Add a hub'
  const listLabel = showPopular ? 'Popular US cities' : 'Matching locations'

  return (
    <dialog
      ref={dialog}
      aria-labelledby={`${ids}-title`}
      onClose={onClose}
      onKeyDown={(e) => {
        // Escape closes the dialog unless the search box used it to leave the list. Handled here rather than
        // left to the browser, whose close-request rules can ignore a second Escape without a click between.
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault()
          close()
        }
      }}
      onClick={(e) => {
        if (e.target === dialog.current) close() // a click on the backdrop
      }}
      className="m-0 h-dvh max-h-none w-screen max-w-none overflow-hidden bg-surface p-0 text-ink backdrop:bg-ink/30 sm:m-auto sm:mt-[8vh] sm:h-fit sm:max-h-[84dvh] sm:w-[min(34rem,calc(100vw-2rem))] sm:rounded-panel sm:shadow-pop"
    >
      <div className="flex h-full flex-col sm:max-h-[84dvh]">
        <header className="flex items-center justify-between gap-3 px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-2">
          <h2 id={`${ids}-title`} className="min-w-0 truncate text-body font-semibold text-ink">
            {title}
          </h2>
          <button type="button" className={ICON_BUTTON} onClick={close} aria-label="Close">
            <Icon icon={X} />
          </button>
        </header>

        {selected ? (
          <div className="flex items-start gap-2 border-b border-line px-4 pb-3">
            <button
              type="button"
              className={`${BUTTON} mt-0.5`}
              onClick={backToResults}
              disabled={saving}
            >
              <Icon icon={ChevronLeft} size={14} />
              Change
            </button>
            <SelectedLocation candidate={selected} />
          </div>
        ) : (
          <div className="border-b border-line px-4 pb-3">
            <div className="flex gap-2">
              <div className="relative min-w-0 flex-1">
                <Icon
                  icon={Search}
                  className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint"
                />
                <input
                  ref={input}
                  value={query}
                  onChange={(e) => onType(e.target.value)}
                  onKeyDown={onKeyDown}
                  maxLength={200}
                  role="combobox"
                  aria-label="Location search"
                  aria-autocomplete="list"
                  aria-expanded={listOpen}
                  aria-controls={listId}
                  aria-activedescendant={listOpen && active >= 0 ? optionId(active) : undefined}
                  aria-describedby={`${ids}-hint`}
                  autoComplete="off"
                  spellCheck={false}
                  enterKeyHint="search"
                  placeholder="City, street address or lat, lon"
                  className={`${INPUT} w-full py-2 pr-9 pl-9`}
                />
                {loading && (
                  <Icon
                    icon={LoaderCircle}
                    className="absolute top-1/2 right-3 -translate-y-1/2 text-muted motion-safe:animate-spin"
                  />
                )}
              </div>
              {kind === 'explicit' && (
                <button
                  type="button"
                  className={PRIMARY}
                  onClick={() => runNow(query)}
                  disabled={loading || query.trim().length < 2}
                >
                  Search
                </button>
              )}
            </div>
            <p id={`${ids}-hint`} className="mt-1.5 text-caption text-muted">
              {kind === 'explicit'
                ? 'Press Enter to search this address or coordinates.'
                : kind === 'short'
                  ? 'Type at least 3 letters.'
                  : 'US locations only. Nothing is added until you confirm.'}
            </p>
          </div>
        )}

        <p role="status" aria-live="polite" className="sr-only">
          {status}
        </p>

        {/* The one scrolling region: results or checks, then the source attribution at its end (U5: in a
            short viewport only this part gives up height; the confirmation footer below never does). */}
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain">
          <div className="px-2 py-2">
            {selected ? (
              <div className="space-y-3 px-2 py-1">
                {validating && (
                  <p className="flex items-center gap-2 text-meta text-muted">
                    <Icon icon={LoaderCircle} size={14} className="motion-safe:animate-spin" />
                    Validating location…
                  </p>
                )}
                {validateError && <ErrorNote text={`Validation failed: ${validateError}`} />}
                {validation && <Checks validation={validation} />}
              </div>
            ) : (
              <>
                {state.status === 'error' && (
                  <div className="space-y-2 px-2 py-1">
                    <ErrorNote text={errorText(state.error)} />
                    <button type="button" className={BUTTON} onClick={() => runNow(state.query)}>
                      Try again
                    </button>
                  </div>
                )}
                {loading && !result && (
                  <div className="space-y-1 px-2 py-1" aria-hidden="true">
                    {[0, 1, 2].map((i) => (
                      <div key={i} className="h-11 rounded-control bg-subtle" />
                    ))}
                  </div>
                )}
                {state.status === 'done' && kind !== 'empty' && candidates.length === 0 && (
                  <div className="px-2 py-3 text-body">
                    <p className="font-medium text-ink">No US locations match “{state.query}”.</p>
                    <p className="mt-1 text-meta text-muted">
                      Check the spelling, add the state (“Springfield, IL”), or search a street
                      address or “lat, lon”.
                    </p>
                  </div>
                )}
                {options.length > 0 && (
                  <>
                    <p id={`${ids}-list-label`} className="px-2 pt-1 pb-1 text-caption text-muted">
                      {listLabel}
                    </p>
                    <ul
                      id={listId}
                      role="listbox"
                      aria-labelledby={`${ids}-list-label`}
                      className={loading ? 'opacity-60 transition-opacity' : undefined}
                    >
                      {options.map((o, i) => (
                        <li
                          key={o.key}
                          id={optionId(i)}
                          role="option"
                          aria-selected={i === active}
                          aria-disabled={o.candidate && !o.candidate.eligible ? true : undefined}
                          onPointerDown={(e) => e.preventDefault()} // keep focus in the input
                          onClick={() => chooseOption(o)}
                          onMouseMove={() => active !== i && setActive(i)}
                          className={`flex cursor-pointer items-start gap-2.5 rounded-control px-2 py-2 pointer-coarse:py-2.5 ${
                            i === active ? 'bg-accent-soft' : 'hover:bg-subtle'
                          } ${o.candidate && !o.candidate.eligible ? 'cursor-not-allowed text-muted' : ''}`}
                        >
                          <Icon icon={MapPin} className="mt-[3px] text-faint" />
                          {o.city ? (
                            <span className="text-body text-ink">{o.city}</span>
                          ) : (
                            <CandidateLine candidate={o.candidate!} />
                          )}
                        </li>
                      ))}
                    </ul>
                    {more > 0 && (
                      <button
                        type="button"
                        className="mx-2 mt-1 rounded-full px-2 py-1 text-meta font-medium text-accent hover:bg-accent-soft pointer-coarse:py-2"
                        onClick={() => {
                          setExpanded(true)
                          input.current?.focus()
                        }}
                      >
                        Show {more} more
                      </button>
                    )}
                  </>
                )}
              </>
            )}
          </div>
          <Attribution
            sources={[...(result?.attribution ?? []), ...(validation?.attribution ?? [])]}
            last={!(selected && validation?.ok)}
          />
        </div>

        {selected && validation?.ok && (
          <Confirm
            ids={ids}
            relocating={relocating}
            nameField={nameField}
            name={name}
            onName={setName}
            nameError={nameError}
            saveError={saveError}
            saving={saving}
            onSave={() => void save()}
          />
        )}
      </div>
    </dialog>
  )
}

/** "Memphis, TN · Shelby County": city, state and county only. */
function CandidateLine({ candidate }: { candidate: HubCandidate }) {
  const { title, county } = candidateText(candidate)
  return (
    <span className="min-w-0 text-body">
      <span className="font-medium break-words text-ink">{title}</span>
      {county && <span className="text-muted"> · {county}</span>}
      {!candidate.eligible && candidate.ineligible_reason && (
        <span className="block text-caption text-danger">{candidate.ineligible_reason}</span>
      )}
    </span>
  )
}

function SelectedLocation({ candidate }: { candidate: HubCandidate }) {
  return (
    <p className="min-w-0 pt-1 text-body">
      <span className="sr-only">Selected location: </span>
      <CandidateLine candidate={candidate} />
    </p>
  )
}

/** The seven validation checks; a failed validation says why nothing can be saved. */
function Checks({ validation }: { validation: HubValidation }) {
  return (
    <div className="space-y-3">
      <ul aria-label="Validation checks" className="space-y-1 text-meta">
        {validation.checks.map((c) => (
          <li key={c.check} className="flex min-w-0 gap-2">
            <span
              aria-hidden="true"
              className={`w-3 shrink-0 font-semibold ${CHECK_STYLES[c.status]}`}
            >
              {CHECK_ICONS[c.status]}
            </span>
            <span className="w-32 shrink-0 text-ink-2 sm:w-40">{CHECK_LABELS[c.check]}</span>
            <span
              className={`min-w-0 break-words ${c.status === 'passed' ? 'text-ink' : CHECK_STYLES[c.status]}`}
            >
              <span className="sr-only">{c.status}: </span>
              {c.detail}
            </span>
          </li>
        ))}
      </ul>
      {!validation.ok && (
        <p className="text-meta text-danger">
          This location cannot be used as a hub. Choose another location or search again.
        </p>
      )}
    </div>
  )
}

/** The confirmation footer (D81 U5): outside the scrolling body, so it is always on screen. The name field
 * (Add; Relocate with a proposed name, U6) cannot be saved empty (U1). */
function Confirm({
  ids,
  relocating,
  nameField,
  name,
  onName,
  nameError,
  saveError,
  saving,
  onSave,
}: {
  ids: string
  relocating: Hub | null
  nameField: boolean
  name: string
  onName: (name: string) => void
  nameError: string | null
  saveError: string | null
  saving: boolean
  onSave: () => void
}) {
  const errorId = `${ids}-name-error`
  const hintId = `${ids}-name-hint`
  const described = [nameError && errorId, relocating && hintId].filter(Boolean).join(' ')
  return (
    <div
      data-testid="hub-confirm"
      className="space-y-2 border-t border-line bg-surface px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
    >
      {saveError && <ErrorNote text={saveError} />}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        {nameField && (
          <label className="flex min-w-0 basis-full items-center gap-2 text-meta text-ink-2 sm:flex-1 sm:basis-auto">
            {relocating ? 'New name' : 'Display name'}
            <input
              value={name}
              onChange={(e) => onName(e.target.value)}
              maxLength={80}
              aria-invalid={nameError ? true : undefined}
              aria-describedby={described || undefined}
              className={`${INPUT} min-w-0 flex-1 py-1 ${nameError ? INVALID : ''}`}
            />
          </label>
        )}
        <button
          type="button"
          className={PRIMARY}
          disabled={saving || nameError !== null}
          onClick={onSave}
        >
          {saving ? 'Saving…' : relocating ? 'Apply new location' : 'Activate hub'}
        </button>
        {nameError && <FieldError id={errorId} text={nameError} />}
        {nameField && relocating && (
          <p id={hintId} className="w-full text-caption text-muted">
            The current name, {relocating.name}, names another place.
          </p>
        )}
      </div>
    </div>
  )
}

function Attribution({ sources, last }: { sources: SourceRef[]; last: boolean }) {
  const unique = sources.filter((s, i) => sources.findIndex((t) => t.name === s.name) === i)
  if (unique.length === 0) return null
  return (
    <footer
      className={`mt-auto space-y-0.5 border-t border-line px-4 pt-2 text-[0.6875rem] leading-4 text-muted ${
        last ? 'pb-[max(0.5rem,env(safe-area-inset-bottom))]' : 'pb-2'
      }`}
    >
      {unique.map((s) => (
        <p key={s.name}>
          <a href={s.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
            {s.name}
          </a>
          : {s.attribution_text}
        </p>
      ))}
    </footer>
  )
}
