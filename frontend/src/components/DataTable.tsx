import type { ResolvedTable } from '../api/client'
import { formatCell, formatShare, HAZARD_LABELS } from '../format'

export function DataTable({ table }: { table: ResolvedTable }) {
  const showRank = table.rows.some((r) => r.rank != null)
  const showDominant = table.rows.some((r) => r.dominant_hazard)
  const hubNames = new Map(table.rows.map((r) => [r.hub_id, r.hub_name]))
  const excluded = table.excluded ?? []

  return (
    <figure className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <figcaption className="flex items-baseline justify-between gap-4 border-b border-slate-200 px-4 py-2">
        <span className="text-sm font-medium text-slate-800">{table.title}</span>
        <span className="font-mono text-xs text-slate-400">{table.evidence_id}</span>
      </figcaption>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              {showRank && <th className="px-4 py-2 font-medium">Rank</th>}
              <th className="px-4 py-2 font-medium">Hub</th>
              {table.columns.map((c) => (
                <th key={c.key} className="px-4 py-2 text-right font-medium">
                  {c.label}
                  <span className="block font-normal text-slate-400">{c.unit}</span>
                </th>
              ))}
              {showDominant && <th className="px-4 py-2 font-medium">Main driver</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {table.rows.map((row) => (
              <tr key={row.hub_id}>
                {showRank && (
                  <td className="px-4 py-2 tabular-nums text-slate-500">
                    {row.rank ?? '—'}
                    {(row.tied_with ?? []).length > 0 && (
                      <span
                        className="ml-1 text-xs"
                        title={`Tied with ${row.tied_with?.join(', ')}`}
                      >
                        (tie)
                      </span>
                    )}
                  </td>
                )}
                <td className="px-4 py-2 text-slate-900">{row.hub_name}</td>
                {table.columns.map((c) => (
                  <td key={c.key} className="px-4 py-2 text-right tabular-nums">
                    {formatCell(row.cells[c.key], c.decimals)}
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
      </div>
      {excluded.length > 0 && (
        <p className="border-t border-slate-200 px-4 py-2 text-xs text-amber-800">
          Not ranked:{' '}
          {excluded.map((e) => `${hubNames.get(e.hub_id) ?? e.hub_id} (${e.reason})`).join('; ')}
        </p>
      )}
    </figure>
  )
}
