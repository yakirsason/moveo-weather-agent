// Hub management (M7, D26; architecture §9.4): list active and archived hubs, add, rename, relocate,
// archive, restore (M7b, D44). Every location goes through the backend resolver: search -> explicit choice ->
// validation -> explicit confirmation (HubLocationDialog, shared by Add and Relocate).
//
// M12e (D77) layout: a two-line header (title + Add hub; count + Show archived), then one compact row per hub:
// Location (name, and "County, ST" muted), Region, and a "⋯" action menu (Rename, Relocate, Archive; Restore
// for archived hubs). Coordinates, county FIPS, timezone and revision open in a details row under the hub.
// The table follows its panel width (container query): below 32rem the Region column folds into the muted
// line ("County, ST · Region"), so a phone row is two short lines with the menu on the right and nothing
// scrolls sideways. Confirmations stay in-app (no browser dialogs); every change is acknowledged by a short
// status line and a highlighted row.
import { Fragment, useEffect, useState, type FormEvent } from 'react'
import {
  Archive,
  ArchiveRestore,
  ChevronRight,
  CircleCheck,
  MapPin,
  Pencil,
  Plus,
} from 'lucide-react'
import { Icon } from '../components/Icon'
import { formatNumber } from '../format'
import { HubLocationDialog, type LocatorMode, type LocatorNotice } from './HubLocationDialog'
import { RowMenu } from './RowMenu'
import { errorText, hubsApi, type Hub } from './HubsViewApi'
import { hubNameError } from '../hubNames'
import { BUTTON, CONFIRM, DANGER, ErrorNote, FieldError, INPUT, INVALID, PRIMARY } from './hubUi'

// The Region column shows only when the table's panel is at least 32rem wide (container query on the panel).
// Below that it collapses to zero width instead of `display: none`, so every row keeps three columns and the
// full-width details and confirmation rows (colSpan 3) line up with the header.
const REGION_COL = 'w-0 @min-[32rem]:w-40'
const REGION_CELL = 'overflow-hidden p-0 @min-[32rem]:px-3'
const REGION_TEXT = 'hidden @min-[32rem]:inline'

const coords = (lat: number, lon: number) =>
  `${formatNumber(lat, { decimals: 4 })}, ${formatNumber(lon, { decimals: 4 })}`

export function HubsView() {
  const [hubs, setHubs] = useState<Hub[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [showArchived, setShowArchived] = useState(false)
  const [mode, setMode] = useState<LocatorMode | null>(null)
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null)
  const [confirmArchive, setConfirmArchive] = useState<string | null>(null)
  // Restore (D44): an inline confirmation like Archive; a refusal (409 county taken, 422 re-validation
  // failed) is shown inside that confirmation, next to the hub it concerns.
  const [confirmRestore, setConfirmRestore] = useState<string | null>(null)
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<LocatorNotice | null>(null)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set())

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

  function toggleDetails(hubId: string) {
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(hubId)) next.delete(hubId)
      else next.add(hubId)
      return next
    })
  }

  function clearInline() {
    setRenaming(null)
    setConfirmArchive(null)
    setConfirmRestore(null)
    setRestoreError(null)
  }

  async function act(fn: () => Promise<LocatorNotice>) {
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
    if (!renaming || hubNameError(renaming.name)) return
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

  // D81 U1: an empty (or whitespace-only) name cannot be saved; the field says so.
  const renameError = renaming ? hubNameError(renaming.name) : null
  const renameErrorId = 'hub-rename-error'

  const activeCount = hubs?.filter((h) => h.status === 'active').length ?? 0

  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-title font-semibold text-ink">Distribution hubs</h2>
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
        <div className="flex items-center justify-between gap-3">
          <p className="text-meta text-muted">
            {hubs ? `${activeCount} active` : 'Hubs available to the analyst'}
          </p>
          <label className="flex cursor-pointer items-center gap-2 text-meta text-ink-2">
            <input
              type="checkbox"
              className="text-field h-3.5 w-3.5 accent-accent"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
            />
            Show archived
          </label>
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
        <HubLocationDialog
          mode={mode}
          onClose={() => setMode(null)}
          onDone={(next) => {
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
            <div key={i} className="h-12 rounded-control bg-subtle" />
          ))}
        </div>
      )}
      {hubs && hubs.length === 0 && (
        <p className="rounded-panel border border-dashed border-line-strong px-4 py-6 text-center text-body text-muted">
          No hubs yet. Add the first one to start analysing its weather risk.
        </p>
      )}

      {hubs && hubs.length > 0 && (
        <div className="@container overflow-hidden rounded-panel border border-line bg-surface shadow-panel">
          <table className="w-full table-fixed text-body">
            <colgroup>
              <col />
              <col className={REGION_COL} />
              <col className="w-14" />
            </colgroup>
            <thead className="border-b border-line text-left text-caption text-muted">
              <tr>
                <th className="py-2 pr-3 pl-4 font-medium">Location</th>
                <th className={`${REGION_CELL} font-medium @min-[32rem]:py-2`}>
                  <span className={REGION_TEXT}>Region</span>
                </th>
                <th className="py-2 pr-3 pl-1 font-medium">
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
                const renamingThis = renaming?.id === hub.hub_id
                const detailsOpen = open.has(hub.hub_id)
                const detailsId = `hub-details-${hub.hub_id}`
                const lastActive = !archived && activeCount <= 1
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
                      <td className="py-1.5 pr-1 pl-2">
                        {renamingThis ? (
                          <form
                            onSubmit={(e) => void saveRename(e)}
                            className="flex flex-wrap items-center gap-1.5 py-0.5 pl-2"
                          >
                            <input
                              value={renaming.name}
                              onChange={(e) =>
                                setRenaming({ id: hub.hub_id, name: e.target.value })
                              }
                              onKeyDown={(e) => e.key === 'Escape' && setRenaming(null)}
                              maxLength={80}
                              aria-label="New hub name"
                              aria-invalid={renameError ? true : undefined}
                              aria-describedby={renameError ? renameErrorId : undefined}
                              className={`${INPUT} min-w-0 flex-1 basis-40 py-1 ${renameError ? INVALID : ''}`}
                              autoFocus
                            />
                            <div className="flex gap-1.5">
                              <button
                                type="submit"
                                className={CONFIRM}
                                disabled={busy || renameError !== null}
                              >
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
                            {renameError && (
                              <FieldError id={renameErrorId} text={renameError} />
                            )}
                          </form>
                        ) : (
                          <button
                            type="button"
                            aria-expanded={detailsOpen}
                            aria-controls={detailsId}
                            onClick={() => toggleDetails(hub.hub_id)}
                            className="group flex w-full min-w-0 items-start gap-1.5 rounded-control px-2 py-1 text-left hover:bg-subtle/70"
                          >
                            <Icon
                              icon={ChevronRight}
                              size={14}
                              className={`mt-[4px] text-faint transition-transform motion-reduce:transition-none ${
                                detailsOpen ? 'rotate-90' : ''
                              }`}
                            />
                            <span className="min-w-0">
                              <span className="font-medium break-words">{hub.name}</span>
                              {archived && (
                                <span className="ml-2 rounded-chip bg-subtle px-1.5 py-px text-caption text-ink-2">
                                  Archived
                                </span>
                              )}
                              <span className="block text-caption text-muted">
                                {hub.county_name}, {hub.state}
                                <span className="@min-[32rem]:hidden"> · {hub.census_region}</span>
                              </span>
                              <span className="sr-only">, location details</span>
                            </span>
                          </button>
                        )}
                      </td>
                      <td className={`${REGION_CELL} text-ink-2 @min-[32rem]:py-2.5`}>
                        <span className={REGION_TEXT}>{hub.census_region}</span>
                      </td>
                      <td className="py-1.5 pr-3 pl-1 text-right">
                        <RowMenu
                          label={`Actions for ${hub.name}`}
                          disabled={busy}
                          items={
                            archived
                              ? [
                                  {
                                    label: 'Restore',
                                    icon: ArchiveRestore,
                                    onSelect: () => {
                                      clearInline()
                                      setNotice(null)
                                      setConfirmRestore(hub.hub_id)
                                    },
                                  },
                                ]
                              : [
                                  {
                                    label: 'Rename',
                                    icon: Pencil,
                                    onSelect: () => {
                                      clearInline()
                                      setRenaming({ id: hub.hub_id, name: hub.name })
                                    },
                                  },
                                  {
                                    label: 'Relocate',
                                    icon: MapPin,
                                    disabled: mode !== null,
                                    onSelect: () => {
                                      clearInline()
                                      setNotice(null)
                                      setMode({ kind: 'relocate', hub })
                                    },
                                  },
                                  {
                                    label: 'Archive',
                                    icon: Archive,
                                    danger: true,
                                    disabled: lastActive,
                                    note: lastActive
                                      ? 'The last active hub cannot be archived'
                                      : undefined,
                                    onSelect: () => {
                                      clearInline()
                                      setConfirmArchive(hub.hub_id)
                                    },
                                  },
                                ]
                          }
                        />
                      </td>
                    </tr>
                    {detailsOpen && (
                      <tr
                        id={detailsId}
                        className={changed ? 'bg-accent-soft' : archived ? 'text-muted' : ''}
                      >
                        <td colSpan={3} className="px-4 pt-0 pb-3">
                          <dl
                            aria-label={`Location details for ${hub.name}`}
                            className="ml-5 grid grid-cols-2 gap-x-4 gap-y-2 rounded-control bg-subtle/70 px-3 py-2.5 @min-[32rem]:grid-cols-4"
                          >
                            <Detail label="Coordinates" value={coords(hub.lat, hub.lon)} />
                            <Detail label="County FIPS" value={hub.county_fips} />
                            <Detail label="Timezone" value={hub.timezone} />
                            <Detail label="Revision" value={String(hub.revision)} />
                          </dl>
                        </td>
                      </tr>
                    )}
                    {confirming && (
                      <tr className="bg-danger-soft/60">
                        <td colSpan={3} className="px-4 pt-0 pb-2.5">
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
                        <td colSpan={3} className="px-4 pt-0 pb-2.5">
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

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-caption text-muted">{label}</dt>
      <dd className="text-meta break-words text-ink-2 tabular-nums">{value}</dd>
    </div>
  )
}
