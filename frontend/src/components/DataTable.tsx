import type { ResolvedTable } from '../api/client'
import { formatShare, HAZARD_LABELS, isIncompleteCoverage } from '../format'
import { CellText } from './StatusBadge'

export function DataTable({ component }: { component: ResolvedTable }) {
  const { rows, columns } = component
  const showRank = rows.some((r) => r.rank != null)
  const showHazard = rows.some((r) => r.hazard)
  const showPeriod = rows.some((r) => r.period_label)
  const showHub = !showHazard || new Set(rows.map((r) => r.hub_id)).size > 1
  const showDominant = rows.some((r) => r.dominant_hazard)
  const partialCoverage = rows.some((r) =>
    columns.some((c) => isIncompleteCoverage(r.cells[c.key])),
  )

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs text-slate-500">
          <tr>
            {showRank && <th className="px-4 py-2 font-medium">Rank</th>}
            {showHub && <th className="px-4 py-2 font-medium">Hub</th>}
            {showHazard && <th className="px-4 py-2 font-medium">Hazard</th>}
            {showPeriod && <th className="px-4 py-2 font-medium">Period</th>}
            {columns.map((c) => (
              <th key={c.key} className="px-4 py-2 text-right font-medium">
                {c.label}
                <span className="block font-normal text-slate-400">{c.unit}</span>
              </th>
            ))}
            {showDominant && <th className="px-4 py-2 font-medium">Main driver</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((row, i) => (
            <tr key={`${row.hub_id}-${row.hazard ?? ''}-${row.period_label ?? ''}-${i}`}>
              {showRank && (
                <td className="px-4 py-2 tabular-nums text-slate-500">
                  {row.rank ?? '—'}
                  {(row.tied_with ?? []).length > 0 && (
                    <span className="ml-1 text-xs" title={`Tied with ${row.tied_with?.join(', ')}`}>
                      (tie)
                    </span>
                  )}
                </td>
              )}
              {showHub && <td className="px-4 py-2 text-slate-900">{row.hub_name}</td>}
              {showHazard && (
                <td className="px-4 py-2 text-slate-900">
                  {row.hazard ? HAZARD_LABELS[row.hazard] : '—'}
                </td>
              )}
              {showPeriod && <td className="px-4 py-2 tabular-nums">{row.period_label}</td>}
              {columns.map((c) => (
                <td key={c.key} className="px-4 py-2 text-right tabular-nums">
                  <CellText cell={row.cells[c.key]} spec={c} />
                </td>
              ))}
              {showDominant && (
                <td className="px-4 py-2 text-slate-600">
                  {row.dominant_hazard
                    ? `${HAZARD_LABELS[row.dominant_hazard]}${
                        row.dominant_share != null ? ` (${formatShare(row.dominant_share)})` : ''
                      }`
                    : '—'}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {partialCoverage && (
        <p className="px-4 py-1 text-xs text-amber-700">
          * Incomplete coverage: some days in the period have no data (hover for counts).
        </p>
      )}
    </div>
  )
}
