// Hub management (M7, D26; architecture §9.4): list active and archived hubs, add, rename, relocate,
// archive. Every location goes through the backend resolver: search -> explicit selection -> validation.
import { useEffect, useState, type FormEvent } from 'react'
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
  passed: 'text-emerald-700',
  failed: 'text-red-700',
  warning: 'text-amber-700',
  skipped: 'text-slate-400',
}

const CHECK_ICONS: Record<ValidationCheck['status'], string> = {
  passed: '✓',
  failed: '✗',
  warning: '!',
  skipped: '–',
}

const BUTTON =
  'rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs text-slate-700 hover:border-slate-400 disabled:opacity-40'
const PRIMARY = 'rounded-md bg-slate-800 px-3 py-1.5 text-sm text-white disabled:opacity-40'

function ErrorNote({ text }: { text: string }) {
  return (
    <p className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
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
  const [actionError, setActionError] = useState<string | null>(null)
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

  async function act(fn: () => Promise<unknown>) {
    setBusy(true)
    setActionError(null)
    try {
      await fn()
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
      await hubsApi.rename(id, name.trim())
      setRenaming(null)
    })
  }

  function archive(hub: Hub) {
    const ok = window.confirm(
      `Archive ${hub.name}? It leaves the analysis catalog; earlier answers keep their data.`,
    )
    if (ok) void act(() => hubsApi.archive(hub.hub_id))
  }

  const activeCount = hubs?.filter((h) => h.status === 'active').length ?? 0

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Distribution hubs</h2>
          <p className="text-sm text-slate-600">
            Active hubs are available to the analyst immediately. Archived hubs keep their history.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
            />
            Show archived
          </label>
          <button
            type="button"
            className={PRIMARY}
            onClick={() => setMode({ kind: 'add' })}
            disabled={mode !== null}
          >
            Add hub
          </button>
        </div>
      </div>

      {mode && (
        <HubLocator
          mode={mode}
          onCancel={() => setMode(null)}
          onDone={() => {
            setMode(null)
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
      {!hubs && !loadError && <p className="text-sm text-slate-500">Loading hubs…</p>}
      {hubs && hubs.length === 0 && <p className="text-sm text-slate-500">No hubs yet.</p>}

      {hubs && hubs.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="min-w-full text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                <th className="px-3 py-2 font-medium">Hub</th>
                <th className="px-3 py-2 font-medium">County (FIPS)</th>
                <th className="px-3 py-2 font-medium">Region · timezone</th>
                <th className="px-3 py-2 font-medium">Rev.</th>
                <th className="px-3 py-2 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {hubs.map((hub) => {
                const archived = hub.status === 'archived'
                return (
                  <tr
                    key={hub.hub_id}
                    className={`border-t border-slate-100 ${archived ? 'text-slate-400' : ''}`}
                  >
                    <td className="px-3 py-2">
                      {renaming?.id === hub.hub_id ? (
                        <form onSubmit={(e) => void saveRename(e)} className="flex gap-1.5">
                          <input
                            value={renaming.name}
                            onChange={(e) => setRenaming({ id: hub.hub_id, name: e.target.value })}
                            maxLength={80}
                            aria-label="New hub name"
                            className="w-40 rounded border border-slate-300 px-2 py-0.5"
                            autoFocus
                          />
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
                        </form>
                      ) : (
                        <>
                          <span className="font-medium">{hub.name}</span>
                          {archived && (
                            <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs">
                              archived
                            </span>
                          )}
                          <span className="block text-xs text-slate-400 tabular-nums">
                            {hub.hub_id} · {formatNumber(hub.lat, { decimals: 4 })},{' '}
                            {formatNumber(hub.lon, { decimals: 4 })}
                          </span>
                        </>
                      )}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {hub.county_name}, {hub.state}
                      <span className="block text-xs text-slate-400">FIPS {hub.county_fips}</span>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {hub.census_region}
                      <span className="block text-xs text-slate-400">{hub.timezone}</span>
                    </td>
                    <td className="px-3 py-2 tabular-nums">{hub.revision}</td>
                    <td className="px-3 py-2">
                      {!archived && (
                        <div className="flex gap-1.5">
                          <button
                            type="button"
                            className={BUTTON}
                            disabled={busy}
                            onClick={() => setRenaming({ id: hub.hub_id, name: hub.name })}
                          >
                            Rename
                          </button>
                          <button
                            type="button"
                            className={BUTTON}
                            disabled={busy || mode !== null}
                            onClick={() => setMode({ kind: 'relocate', hub })}
                          >
                            Relocate
                          </button>
                          <button
                            type="button"
                            className={BUTTON}
                            disabled={busy || activeCount <= 1}
                            onClick={() => archive(hub)}
                          >
                            Archive
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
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
  onDone: () => void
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
      if (relocating) await hubsApi.relocate(relocating.hub_id, selected)
      else await hubsApi.create(selected, name.trim() || undefined)
      onDone()
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }

  const candidates = result?.candidates ?? []

  return (
    <section className="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">
            {relocating ? `Relocate ${relocating.name}` : 'Add a hub'}
          </h3>
          <p className="text-sm text-slate-600">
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
          className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 outline-none focus:border-slate-500"
          autoFocus
        />
        <button type="submit" className={PRIMARY} disabled={searching || query.trim().length < 2}>
          {searching ? 'Searching…' : 'Search'}
        </button>
      </form>

      {error && <ErrorNote text={error} />}

      {result && candidates.length === 0 && (
        <p className="text-sm text-slate-500">No locations found for “{result.query}”.</p>
      )}

      {candidates.length > 0 && (
        <fieldset className="space-y-1">
          <legend className="mb-1 text-sm text-slate-600">
            {result?.selection_required
              ? `${candidates.filter((c) => c.eligible).length} matches: choose the right one.`
              : 'Confirm the location.'}
          </legend>
          {candidates.map((c, i) => (
            <label
              key={`${c.source_id ?? i}-${c.lat}-${c.lon}`}
              className={`flex cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 text-sm ${
                c.eligible ? 'hover:bg-slate-50' : 'cursor-not-allowed text-slate-400'
              } ${selected === c ? 'bg-slate-100' : ''}`}
            >
              <input
                type="radio"
                name="candidate"
                className="mt-1"
                disabled={!c.eligible || validating || saving}
                checked={selected === c}
                onChange={() => void select(c)}
              />
              <span>
                <span className="font-medium">{c.label}</span>
                <span className="block text-xs text-slate-500">
                  {[
                    c.admin2 && `County: ${c.admin2}`,
                    c.timezone,
                    c.population != null &&
                      `Population ${formatNumber(c.population, { decimals: 0 })}`,
                    `${formatNumber(c.lat, { decimals: 4 })}, ${formatNumber(c.lon, { decimals: 4 })}`,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
                {!c.eligible && c.ineligible_reason && (
                  <span className="block text-xs text-red-700">{c.ineligible_reason}</span>
                )}
              </span>
            </label>
          ))}
        </fieldset>
      )}

      {validating && <p className="text-sm text-slate-500">Validating location…</p>}

      {validation && (
        <div className="space-y-3">
          <ul className="space-y-1 text-sm">
            {validation.checks.map((c) => (
              <li key={c.check} className="flex gap-2">
                <span className={`w-4 font-semibold ${CHECK_STYLES[c.status]}`}>
                  {CHECK_ICONS[c.status]}
                </span>
                <span className="w-48 shrink-0 text-slate-600">{CHECK_LABELS[c.check]}</span>
                <span className={CHECK_STYLES[c.status]}>{c.detail}</span>
              </li>
            ))}
          </ul>
          {validation.ok ? (
            <div className="flex flex-wrap items-center gap-2">
              {!relocating && (
                <label className="flex items-center gap-2 text-sm text-slate-700">
                  Display name
                  <input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    maxLength={80}
                    className="w-56 rounded border border-slate-300 px-2 py-1"
                  />
                </label>
              )}
              <button
                type="button"
                className={PRIMARY}
                disabled={saving || (!relocating && !name.trim())}
                onClick={() => void save()}
              >
                {saving ? 'Saving…' : relocating ? 'Apply new location' : 'Activate hub'}
              </button>
            </div>
          ) : (
            <p className="text-sm text-red-800">
              This location cannot be used as a hub. Choose another candidate or search again.
            </p>
          )}
        </div>
      )}

      <Attribution sources={[...(result?.attribution ?? []), ...(validation?.attribution ?? [])]} />
    </section>
  )
}

function Attribution({ sources }: { sources: SourceRef[] }) {
  const unique = sources.filter((s, i) => sources.findIndex((t) => t.name === s.name) === i)
  if (unique.length === 0) return null
  return (
    <footer className="space-y-0.5 border-t border-slate-100 pt-2 text-xs text-slate-500">
      {unique.map((s) => (
        <p key={s.name}>
          <a href={s.url} target="_blank" rel="noreferrer" className="underline">
            {s.name}
          </a>
          : {s.attribution_text}
        </p>
      ))}
    </footer>
  )
}
