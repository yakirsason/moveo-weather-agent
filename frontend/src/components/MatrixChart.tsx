import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { Cell, ResolvedColumn, ResolvedTable } from '../api/client'
import { formatCell, formatCoverage, formatNumber, plotValue, SERIES_COLORS } from '../format'

type Datum = { label: string; [seriesKey: string]: number | string | null }

/** Bar or line chart over the backend-resolved series. Values are evidence cells: missing data is a gap
 * (never 0), and labels/tooltips use the shared formatter. One axis: the backend only puts columns with
 * the same unit and dimension into one chart. */
export function MatrixChart({ component }: { component: ResolvedTable }) {
  const series = (component.series ?? []).slice(0, SERIES_COLORS.length)
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const first = series[0] ? columns.get(series[0].column_key) : undefined
  if (!first || series.length === 0) {
    return <p className="px-4 py-6 text-sm text-slate-500">No numeric values to chart.</p>
  }

  const labels: string[] = []
  const cells = new Map<string, Cell>()
  for (const s of series) {
    for (const p of s.points) {
      if (!labels.includes(p.label)) labels.push(p.label)
      cells.set(`${s.key}\u0000${p.label}`, p.cell)
    }
  }
  const data: Datum[] = labels.map((label) => {
    const d: Datum = { label }
    for (const s of series) d[s.key] = plotValue(cells.get(`${s.key}\u0000${label}`))
    return d
  })
  const seriesColumn = (key: string): ResolvedColumn =>
    columns.get(series.find((s) => s.key === key)?.column_key ?? '') ?? first
  const tooltip = (
    <Tooltip
      cursor={{ fill: 'rgba(148, 163, 184, 0.12)' }}
      content={({ active, label }) => {
        if (!active || label == null) return null
        return (
          <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs shadow-sm">
            <p className="mb-1 font-medium text-slate-800">{String(label)}</p>
            {series.map((s, i) => {
              const cell = cells.get(`${s.key}\u0000${String(label)}`)
              if (!cell) return null
              const col = seriesColumn(s.key)
              const coverage = formatCoverage(cell)
              return (
                <p key={s.key} className="flex items-center gap-2 text-slate-700">
                  <span
                    className="inline-block h-2 w-2 rounded-full"
                    style={{ background: SERIES_COLORS[i] }}
                  />
                  <span>{s.label}:</span>
                  <span className="font-medium tabular-nums">
                    {formatCell(cell, col)} {cell.value != null ? col.unit : ''}
                  </span>
                  {coverage && <span className="text-slate-400">({coverage})</span>}
                </p>
              )
            })}
          </div>
        )
      }}
    />
  )
  const axisProps = {
    tick: { fontSize: 12, fill: '#64748b' },
    tickLine: false,
    axisLine: { stroke: '#cbd5e1' },
  }
  const yAxis = (
    <YAxis
      {...axisProps}
      axisLine={false}
      width={72}
      tickFormatter={(v: number) => formatNumber(v, first)}
      label={{
        value: first.unit,
        angle: -90,
        position: 'insideLeft',
        style: { fontSize: 11, fill: '#94a3b8', textAnchor: 'middle' },
      }}
    />
  )
  const legend = series.length > 1 ? <Legend wrapperStyle={{ fontSize: 12 }} /> : null
  const common = { data, margin: { top: 12, right: 16, bottom: 8, left: 8 } }

  return (
    <div
      className="h-72 px-2 py-3"
      role="img"
      aria-label={`${component.title} (${component.type})`}
    >
      <ResponsiveContainer width="100%" height="100%">
        {component.type === 'line_chart' ? (
          <LineChart {...common}>
            <CartesianGrid stroke="#eef2f6" vertical={false} />
            <XAxis dataKey="label" {...axisProps} />
            {yAxis}
            {tooltip}
            {legend}
            {series.map((s, i) => (
              <Line
                key={s.key}
                dataKey={s.key}
                name={s.label}
                type="linear"
                stroke={SERIES_COLORS[i]}
                strokeWidth={2}
                dot={{ r: 4, strokeWidth: 2, stroke: '#fff', fill: SERIES_COLORS[i] }}
                activeDot={{ r: 5 }}
                connectNulls={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        ) : (
          <BarChart {...common} barGap={2}>
            <CartesianGrid stroke="#eef2f6" vertical={false} />
            <XAxis dataKey="label" {...axisProps} interval={0} />
            {yAxis}
            {tooltip}
            {legend}
            {series.map((s, i) => (
              <Bar
                key={s.key}
                dataKey={s.key}
                name={s.label}
                fill={SERIES_COLORS[i]}
                radius={[4, 4, 0, 0]}
                maxBarSize={48}
                isAnimationActive={false}
              />
            ))}
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  )
}
