// Hub management (M7, D26; architecture §9.4): list active and archived hubs, add, rename, relocate,
// archive, restore (M7b, D44). Every location goes through the backend resolver: search -> explicit selection -> validation.
// M6b layout: a header with the primary action, an inline add/relocate flow whose validation opens under
// the selected candidate, then the hub list. Confirmations are in-app (no browser dialogs) and every change
// is acknowledged by a short status line and a highlighted row.
import { Fragment, useEffect, useRef, useState, type FormEvent } from 'react'
import { Archive, ArchiveRestore, CircleCheck, MapPin, Pencil, Plus } from 'lucide-react'
import { Icon } from '../components/Icon'
import { formatNumber } from '../format'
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

type Mode = { kind: 'add' } | { kind: 'relocate'; hub: Hub }
type Notice = { text: string; hubId?: string }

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

// Small buttons get a taller hit area on touch screens.
const BUTTON =
  'inline-flex items-center gap-1 rounded-full border border-line-strong bg-surface px-2 py-0.5 text-caption text-ink-2 hover:bg-subtle hover:text-ink disabled:opacity-40 pointer-coarse:py-1.5'
const PRIMARY =
  'inline-flex items-center gap-1.5 rounded-full bg-accent px-3 py-1.5 text-body font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40'
const CONFIRM =
  'rounded-full bg-accent px-2.5 py-0.5 text-caption font-medium text-on-accent hover:bg-accent-strong disabled:opacity-40'
const DANGER =
  'rounded-full bg-danger px-2.5 py-0.5 text-caption font-medium text-white hover:opacity-90 disabled:opacity-40'
const INPUT =
  'text-field rounded-control border border-line-strong bg-surface px-3 py-1.5 text-ink outline-none placeholder:text-faint focus:border-accent focus:ring-2 focus:ring-accent/15'
// Columns and cells shown only when the hub table's panel is wide (container query, see the table).
const WIDE_COL = 'hidden @min-[50rem]:table-column'
const WIDE_CELL = 'hidden @min-[50rem]:table-cell'

const coords = (lat: number, lon: number) =>
  `${formatNumber(lat, { decimals: 4 })}, ${formatNumber(lon, { decimals: 4 })}`

function ErrorNote({ text }: { text: string }) {
  return (
    <p
      role="alert"
      className="rounded-control border border-danger/20 bg-danger-soft px-3 py-2 text-body text-danger"
    >
      {text}
    </p>
  )
}

export function HubsView() {
  const [hubs, setHubs] = useState<Hub[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [showArchived, setShowArchived] = useState(false)
  const [mode, setMode] = useState<Mode | null>(null)
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null)
  const [confirmArchive, setConfirmArchive] = useState<string | null>(null)
  // Restore (D44): an inline confirmation like Archive; a refusal (409 county taken, 422 re-validation
  // failed) is shown inside that confirmation, next to the hub it concerns.
  const [confirmRestore, setConfirmRestore] = useState<string | null>(null)
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [busy, setBusy] = useState(false)

  const [reloadKey, setReloadKey] = useState(0)
  const reload = () => setReloadKey((k) => k + 1)

  useEffect(() => {
    let cancelled = false
    hubsApi.list(showArchived).then(
      (list) => {
        if (cancelled) return
        setHubs(list)
        setLoadError(null)
      },
      (err: unknown) => {
        if (!cancelled) setLoadError(errorText(err))
      },
    )
    return () => {
      cancelled = true
    }
  }, [showArchived, reloadKey])

  // The confirmation line and row highlight fade after a few seconds.
  useEffect(() => {
    if (!notice) return
    const t = window.setTimeout(() => setNotice(null), 6000)
    return () => window.clearTimeout(t)
  }, [notice])

  async function act(fn: () => Promise<Notice>) {
    setBusy(true)
    setActionError(null)
    setNotice(null)
    try {
      setNotice(await fn())
      reload()
    } catch (err) {
      setActionError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  async function saveRename(e: FormEvent) {
    e.preventDefault()
    if (!renaming || !renaming.name.trim()) return
    const { id, name } = renaming
    await act(async () => {
      const hub = await hubsApi.rename(id, name.trim())
      setRenaming(null)
      return { text: `Renamed to ${hub.name}.`, hubId: hub.hub_id }
    })
  }

  async function archive(hub: Hub) {
    await act(async () => {
      await hubsApi.archive(hub.hub_id)
      setConfirmArchive(null)
      return { text: `Archived ${hub.name}. Earlier answers keep its data.`, hubId: hub.hub_id }
    })
  }

  async function restore(hub: Hub) {
    setBusy(true)
    setActionError(null)
    setRestoreError(null)
    setNotice(null)
    try {
      const restored = await hubsApi.restore(hub.hub_id)
      setConfirmRestore(null)
      setNotice({
        text: `Restored ${restored.name} as revision ${restored.revision}. It is available to the analyst again.`,
        hubId: restored.hub_id,
      })
      reload()
    } catch (err) {
      setRestoreError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  function openRestore(hub: Hub) {
    setRenaming(null)
    setConfirmArchive(null)
    setRestoreError(null)
    setNotice(null)
    setConfirmRestore(hub.hub_id)
  }

  const activeCount = hubs?.filter((h) => h.status === 'active').length ?? 0

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-title font-semibold text-ink">Distribution hubs</h2>
          <p className="mt-0.5 text-meta text-muted">
            {hubs ? `${activeCount} active` : 'Hubs available to the analyst'}
          </p>
        </div>
        <div className="flex items-center gap-4">
          <label className="flex cursor-pointer items-center gap-2 text-meta text-ink-2">
            <input
              type="checkbox"
              className="text-field h-3.5 w-3.5 accent-accent"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
            />
            Show archived
          </label>
          <button
            type="button"
            className={PRIMARY}
            onClick={() => {
              setNotice(null)
              setMode({ kind: 'add' })
            }}
            disabled={mode !== null}
          >
            <Icon icon={Plus} />
            Add hub
          </button>
        </div>
      </div>

      {notice && (
        <p
          role="status"
          className="flex items-center gap-2 rounded-control border border-ok/20 bg-ok-soft px-3 py-2 text-body text-ok"
        >
          <Icon icon={CircleCheck} />
          {notice.text}
        </p>
      )}

      {mode && (
        <HubLocator
          mode={mode}
          onCancel={() => setMode(null)}
          onDone={(next) => {
            setMode(null)
            setNotice(next)
            reload()
          }}
        />
      )}

      {actionError && <ErrorNote text={actionError} />}
      {loadError && (
        <div className="space-y-2">
          <ErrorNote text={`Hubs could not be loaded: ${loadError}`} />
          <button type="button" className={BUTTON} onClick={reload}>
            Retry
          </button>
        </div>
      )}
      {!hubs && !loadError && (
        <div className="space-y-2" aria-busy="true">
          <span className="sr-only">Loading hubs…</span>
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-10 rounded-control bg-subtle" />
          ))}
        </div>
      )}
      {hubs && hubs.length === 0 && (
        <p className="rounded-panel border border-dashed border-line-strong px-4 py-6 text-center text-body text-muted">
          No hubs yet. Add the first one to start analysing its weather risk.
        </p>
      )}

      {hubs && hubs.length > 0 && (
        // M12: the layout follows the panel's own width (container query), not the window: with the sidebar
        // the panel is narrow up to about 1120 px. Wide (>= 50rem): five fixed columns, so opening an inline
        // rename or confirmation never shifts them. Compact: one column; county, region, timezone and revision
        // go under the hub name and the actions wrap below them, so every action stays on screen and nothing
        // scrolls sideways. Hub names wrap; they are never truncated.
        <div className="@container overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
          <table className="w-full table-fixed text-body">
            <colgroup>
              <col />
              <col className={`${WIDE_COL} w-44`} />
              <col className={`${WIDE_COL} w-36`} />
              <col className={`${WIDE_COL} w-16`} />
              <col className={`${WIDE_COL} w-72`} />
            </colgroup>
            <thead className="border-b border-line text-left text-caption text-muted">
              <tr>
                <th className="py-2 pr-3 pl-4 font-medium">Hub</th>
                <th className={`${WIDE_CELL} px-3 py-2 font-medium`}>County (FIPS)</th>
                <th className={`${WIDE_CELL} px-3 py-2 font-medium`}>Region, timezone</th>
                <th className={`${WIDE_CELL} px-3 py-2 text-right font-medium`}>Revision</th>
                <th className={`${WIDE_CELL} py-2 pr-4 pl-3 font-medium`}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {hubs.map((hub) => {
                const archived = hub.status === 'archived'
                const changed = notice?.hubId === hub.hub_id
                const confirming = confirmArchive === hub.hub_id
                const restoring = archived && confirmRestore === hub.hub_id
                // Rendered in the actions column (wide) or under the hub name (compact); CSS shows one.
                const actions = (
                  <>
                    {!archived && !confirming && (
                      <>
                        <button
                          type="button"
                          className={BUTTON}
                          disabled={busy}
                          onClick={() => {
                            setConfirmArchive(null)
                            setRenaming({ id: hub.hub_id, name: hub.name })
                          }}
                        >
                          <Icon icon={Pencil} size={14} />
                          Rename
                        </button>
                        <button
                          type="button"
                          className={BUTTON}
                          disabled={busy || mode !== null}
                          onClick={() => {
                            setNotice(null)
                            setMode({ kind: 'relocate', hub })
                          }}
                        >
                          <Icon icon={MapPin} size={14} />
                          Relocate
                        </button>
                        <button
                          type="button"
                          className={BUTTON}
                          disabled={busy || activeCount <= 1}
                          title={
                            activeCount <= 1 ? 'The last active hub cannot be archived' : undefined
                          }
                          onClick={() => {
                            setRenaming(null)
                            setConfirmArchive(hub.hub_id)
                          }}
                        >
                          <Icon icon={Archive} size={14} />
                          Archive
                        </button>
                      </>
                    )}
                    {archived && !restoring && (
                      <button
                        type="button"
                        className={BUTTON}
                        disabled={busy}
                        onClick={() => openRestore(hub)}
                      >
                        <Icon icon={ArchiveRestore} size={14} />
                        Restore
                      </button>
                    )}
                  </>
                )
                const renamingThis = renaming?.id === hub.hub_id
                return (
                  <Fragment key={hub.hub_id}>
                    <tr
                      className={`border-t border-line/70 align-top first:border-t-0 ${
                        changed
                          ? 'bg-accent-soft'
                          : confirming
                            ? 'bg-danger-soft/60'
                            : restoring
                              ? 'bg-accent-soft/50'
                              : ''
                      } ${archived ? 'text-muted' : 'text-ink'}`}
                    >
                      <td className="py-2 pr-3 pl-4">
                        {renamingThis ? (
                          <form
                            onSubmit={(e) => void saveRename(e)}
                            className="flex flex-wrap items-center gap-1.5"
                          >
                            <input
                              value={renaming.name}
                              onChange={(e) =>
                                setRenaming({ id: hub.hub_id, name: e.target.value })
                              }
                              maxLength={80}
                              aria-label="New hub name"
                              className={`${INPUT} min-w-0 flex-1 basis-40 py-1`}
                              autoFocus
                            />
                            <div className="flex gap-1.5">
                              <button type="submit" className={BUTTON} disabled={busy}>
                                Save
                              </button>
                              <button
                                type="button"
                                className={BUTTON}
                                onClick={() => setRenaming(null)}
                              >
                                Cancel
                              </button>
                            </div>
                          </form>
                        ) : (
                          <>
                            <span className="font-medium break-words">{hub.name}</span>
                            {archived && (
                              <span className="ml-2 rounded-chip bg-subtle px-1.5 py-px text-caption text-ink-2">
                                Archived
                              </span>
                            )}
                            <span className="block text-caption text-muted tabular-nums">
                              {coords(hub.lat, hub.lon)}
                            </span>
                          </>
                        )}
                        <div className="mt-1 space-y-0.5 text-caption text-muted @min-[50rem]:hidden">
                          <p>
                            {hub.county_name}, {hub.state}
                            <span className="tabular-nums"> · FIPS {hub.county_fips}</span>
                          </p>
                          <p>
                            {hub.census_region} · {hub.timezone}
                            <span className="tabular-nums"> · Revision {hub.revision}</span>
                          </p>
                          {!renamingThis && (
                            <div className="flex flex-wrap gap-1.5 pt-1.5">{actions}</div>
                          )}
                        </div>
                      </td>
                      <td
                        className={`${WIDE_CELL} truncate px-3 py-2`}
                        title={`${hub.county_name}, ${hub.state}`}
                      >
                        {hub.county_name}, {hub.state}
                        <span className="block text-caption text-muted tabular-nums">
                          FIPS {hub.county_fips}
                        </span>
                      </td>
                      <td
                        className={`${WIDE_CELL} truncate px-3 py-2`}
                        title={`${hub.census_region}, ${hub.timezone}`}
                      >
                        {hub.census_region}
                        <span className="block text-caption text-muted">{hub.timezone}</span>
                      </td>
                      <td className={`${WIDE_CELL} px-3 py-2 text-right tabular-nums text-ink-2`}>
                        {hub.revision}
                      </td>
                      <td className={`${WIDE_CELL} py-2 pr-4 pl-3`}>
                        <div className="flex justify-end gap-1.5">{actions}</div>
                      </td>
                    </tr>
                    {confirming && (
                      <tr className="bg-danger-soft/60">
                        <td colSpan={5} className="px-4 pt-0 pb-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-3 rounded-control border border-danger/20 bg-surface px-3 py-2">
                            <p className="text-meta text-ink-2">
                              Archive <span className="font-medium text-ink">{hub.name}</span>? It
                              leaves the analysis catalog; earlier answers keep their data.
                            </p>
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                className={BUTTON}
                                onClick={() => setConfirmArchive(null)}
                              >
                                Keep hub
                              </button>
                              <button
                                type="button"
                                className={DANGER}
                                disabled={busy}
                                onClick={() => void archive(hub)}
                                autoFocus
                              >
                                Archive {hub.name}
                              </button>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                    {restoring && (
                      <tr className="bg-accent-soft/50">
                        <td colSpan={5} className="px-4 pt-0 pb-2.5">
                          <div className="space-y-2 rounded-control border border-accent/20 bg-surface px-3 py-2">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <p className="text-meta text-ink-2">
                                Restore <span className="font-medium text-ink">{hub.name}</span>?
                                Its FEMA record and weather data are checked again, then it returns
                                to the analysis catalog as a new revision. Earlier answers keep
                                their data.
                              </p>
                              <div className="flex gap-1.5">
                                <button
                                  type="button"
                                  className={BUTTON}
                                  onClick={() => {
                                    setConfirmRestore(null)
                                    setRestoreError(null)
                                  }}
                                >
                                  Keep archived
                                </button>
                                <button
                                  type="button"
                                  className={CONFIRM}
                                  disabled={busy}
                                  onClick={() => void restore(hub)}
                                  autoFocus
                                >
                                  {busy ? 'Checking…' : `Restore ${hub.name}`}
                                </button>
                              </div>
                            </div>
                            {restoreError && (
                              <p role="alert" className="text-meta text-danger">
                                Not restored: {restoreError}
                              </p>
                            )}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function HubLocator({
  mode,
  onCancel,
  onDone,
}: {
  mode: Mode
  onCancel: () => void
  onDone: (notice: Notice) => void
}) {
  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const [result, setResult] = useState<ResolveHubResponse | null>(null)
  const [selected, setSelected] = useState<HubCandidate | null>(null)
  const [validation, setValidation] = useState<HubValidation | null>(null)
  const [validating, setValidating] = useState(false)
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const relocating = mode.kind === 'relocate' ? mode.hub : null
  const decision = useRef<HTMLDivElement>(null)

  // Validation opens under the selected candidate; bring it (and the Activate button) into view.
  useEffect(() => {
    if (validation || validating) {
      decision.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' })
    }
  }, [validation, validating])

  async function search(e: FormEvent) {
    e.preventDefault()
    if (query.trim().length < 2) return
    setSearching(true)
    setError(null)
    setResult(null)
    setSelected(null)
    setValidation(null)
    try {
      setResult(await hubsApi.resolve(query.trim()))
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSearching(false)
    }
  }

  async function select(candidate: HubCandidate) {
    setSelected(candidate)
    setValidation(null)
    setValidating(true)
    setError(null)
    try {
      const v = await hubsApi.validate(candidate, relocating?.hub_id)
      setValidation(v)
      setName(v.proposed?.name ?? candidate.name)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setValidating(false)
    }
  }

  async function save() {
    if (!selected || !validation?.ok) return
    setSaving(true)
    setError(null)
    try {
      if (relocating) {
        const hub = await hubsApi.relocate(relocating.hub_id, selected)
        onDone({ text: `Moved ${hub.name} to the new location.`, hubId: hub.hub_id })
      } else {
        const hub = await hubsApi.create(selected, name.trim() || undefined)
        onDone({
          text: `Added ${hub.name}. It is available to the analyst now.`,
          hubId: hub.hub_id,
        })
      }
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  const candidates = result?.candidates ?? []

  return (
    <section className="space-y-4 rounded-panel border border-line bg-surface p-4 shadow-panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-body font-semibold text-ink">
            {relocating ? `Relocate ${relocating.name}` : 'Add a hub'}
          </h3>
          <p className="text-meta text-muted">
            Search a US place, a street address, or coordinates as “lat, lon”. Nothing is selected
            automatically.
          </p>
        </div>
        <button type="button" className={BUTTON} onClick={onCancel}>
          Cancel
        </button>
      </div>

      <form onSubmit={(e) => void search(e)} className="flex gap-2">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          maxLength={200}
          placeholder="e.g. Memphis · 125 N Main St, Memphis, TN 38103 · 35.1495, -90.0490"
          aria-label="Location search"
          className={`${INPUT} flex-1`}
          autoFocus
        />
        <button type="submit" className={PRIMARY} disabled={searching || query.trim().length < 2}>
          {searching ? 'Searching…' : 'Search'}
        </button>
      </form>

      {error && <ErrorNote text={error} />}

      {result && candidates.length === 0 && (
        <p className="text-body text-muted">No locations found for “{result.query}”.</p>
      )}

      {candidates.length > 0 && (
        <fieldset className="space-y-1.5">
          <legend className="mb-1.5 text-meta text-ink-2">
            {result?.selection_required
              ? `${candidates.filter((c) => c.eligible).length} matches: choose the right one.`
              : 'Confirm the location.'}
          </legend>
          {candidates.map((c, i) => {
            const isSelected = selected === c
            return (
              <div
                key={`${c.source_id ?? i}-${c.lat}-${c.lon}`}
                className={`rounded-control border ${
                  isSelected ? 'border-accent/30 bg-accent-soft/60' : 'border-line'
                }`}
              >
                <label
                  className={`flex items-start gap-2.5 px-3 py-2 text-body ${
                    c.eligible
                      ? 'cursor-pointer hover:bg-subtle/60'
                      : 'cursor-not-allowed text-muted'
                  }`}
                >
                  <input
                    type="radio"
                    name="candidate"
                    className="text-field mt-1 accent-accent"
                    disabled={!c.eligible || validating || saving}
                    checked={isSelected}
                    onChange={() => void select(c)}
                  />
                  <span className="min-w-0">
                    <span className="font-medium text-ink">{c.label}</span>
                    <span className="block text-caption text-muted tabular-nums">
                      {[
                        c.admin2 && `County: ${c.admin2}`,
                        c.timezone,
                        c.population != null &&
                          `Population ${formatNumber(c.population, { decimals: 0 })}`,
                        coords(c.lat, c.lon),
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                    {!c.eligible && c.ineligible_reason && (
                      <span className="block text-caption text-danger">{c.ineligible_reason}</span>
                    )}
                  </span>
                </label>
                {isSelected && (
                  <div ref={decision} className="border-t border-accent/20 px-3 pt-2 pb-3">
                    {validating && <p className="text-meta text-muted">Validating location…</p>}
                    {validation && (
                      <Decision
                        validation={validation}
                        relocating={relocating != null}
                        name={name}
                        onName={setName}
                        saving={saving}
                        onSave={() => void save()}
                      />
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </fieldset>
      )}

      <Attribution sources={[...(result?.attribution ?? []), ...(validation?.attribution ?? [])]} />
    </section>
  )
}

/** Validation results and the final action, shown directly under the selected candidate. */
function Decision({
  validation,
  relocating,
  name,
  onName,
  saving,
  onSave,
}: {
  validation: HubValidation
  relocating: boolean
  name: string
  onName: (name: string) => void
  saving: boolean
  onSave: () => void
}) {
  return (
    <div className="space-y-3">
      <ul className="grid grid-cols-1 gap-x-6 gap-y-1 text-meta sm:grid-cols-2">
        {validation.checks.map((c) => (
          <li key={c.check} className="flex min-w-0 gap-2">
            <span
              aria-hidden="true"
              className={`w-3 shrink-0 font-semibold ${CHECK_STYLES[c.status]}`}
            >
              {CHECK_ICONS[c.status]}
            </span>
            <span className="shrink-0 text-ink-2">{CHECK_LABELS[c.check]}</span>
            <span
              className={`min-w-0 ${c.status === 'passed' ? 'text-ink' : CHECK_STYLES[c.status]}`}
            >
              <span className="sr-only">{c.status}: </span>
              {c.detail}
            </span>
          </li>
        ))}
      </ul>
      {validation.ok ? (
        <div className="flex flex-wrap items-center gap-2">
          {!relocating && (
            <label className="flex w-full items-center gap-2 text-meta text-ink-2 sm:w-auto">
              Display name
              <input
                value={name}
                onChange={(e) => onName(e.target.value)}
                maxLength={80}
                className={`${INPUT} min-w-0 flex-1 py-1 sm:w-56 sm:flex-none`}
              />
            </label>
          )}
          <button
            type="button"
            className={PRIMARY}
            disabled={saving || (!relocating && !name.trim())}
            onClick={onSave}
          >
            {saving ? 'Saving…' : relocating ? 'Apply new location' : 'Activate hub'}
          </button>
        </div>
      ) : (
        <p className="text-meta text-danger">
          This location cannot be used as a hub. Choose another candidate or search again.
        </p>
      )}
    </div>
  )
}

function Attribution({ sources }: { sources: SourceRef[] }) {
  const unique = sources.filter((s, i) => sources.findIndex((t) => t.name === s.name) === i)
  if (unique.length === 0) return null
  return (
    <footer className="space-y-0.5 border-t border-line pt-2 text-caption text-muted">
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
