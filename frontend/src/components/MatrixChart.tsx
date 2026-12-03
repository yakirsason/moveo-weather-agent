import {
  Bar,
  BarChart,
  LabelList,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { useEffect, useRef, useState } from 'react'
import type { Cell, ResolvedColumn, ResolvedTable } from '../api/client'
import {
  columnText,
  componentTitle,
  isTimeSeries,
  labelsNeedPeriod,
  niceTicks,
  partialCoverageText,
} from '../display'
import { formatCell, formatTick, plotValue } from '../format'

type Datum = { label: string; [seriesKey: string]: number | string | null }

/** Below this chart width the tooltip is pinned to the chart's left edge (phones). */
const NARROW_CHART_PX = 480
const TIP_INSET = 4

// Design tokens (index.css). One series is drawn in the accent; several use the categorical slots, which
// contain no warm hue because warm means risk or a problem.
const SERIES = Array.from({ length: 8 }, (_, i) => `var(--color-series-${i + 1})`)
const AXIS_TEXT = 'var(--color-muted)'
const GRID = 'var(--color-grid)'
const BASELINE = 'var(--color-line-strong)'

/** Bar or line chart over the backend-resolved series. Values are evidence cells: missing data is a gap
 * (never 0), and labels/tooltips use the shared formatter. One axis: the backend only puts columns with
 * the same unit and dimension into one chart. Axis ticks are round scale marks, not evidence values. */
export function MatrixChart({ component }: { component: ResolvedTable }) {
  // Tooltip on small screens (M12, D74): it must stay inside the chart. Narrow charts pin it to the chart's
  // left edge with the chart's width as its limit (long series names wrap; values never break); a tap
  // outside the chart dismisses it (touch has no mouse-leave).
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [dismissed, setDismissed] = useState(false)
  useEffect(() => {
    const el = box.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const outside = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setDismissed(true)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  const narrow = width > 0 && width < NARROW_CHART_PX

  const series = (component.series ?? []).slice(0, SERIES.length)
  const columns = new Map(component.columns.map((c) => [c.key, c]))
  const first = series[0] ? columns.get(series[0].column_key) : undefined
  if (!first || series.length === 0) {
    return <p className="px-4 py-6 text-body text-muted">No numeric values to chart.</p>
  }
  const withPeriod = labelsNeedPeriod(component)

  const labels: string[] = []
  const cells = new Map<string, Cell>()
  const values: number[] = []
  for (const s of series) {
    for (const p of s.points) {
      if (!labels.includes(p.label)) labels.push(p.label)
      cells.set(`${s.key}\u0000${p.label}`, p.cell)
      const v = plotValue(p.cell)
      if (v != null) values.push(v)
    }
  }
  const data: Datum[] = labels.map((label) => {
    const d: Datum = { label }
    for (const s of series) d[s.key] = plotValue(cells.get(`${s.key}\u0000${label}`))
    return d
  })
  const ticks = niceTicks(Math.min(0, ...values), Math.max(0, ...values))
  const colors = series.length === 1 ? [SERIES[0]] : SERIES
  const seriesColumn = (key: string): ResolvedColumn =>
    columns.get(series.find((s) => s.key === key)?.column_key ?? '') ?? first
  // Series named after a raw column label get the readable label (metric and period in words, D35).
  const seriesLabel = (key: string, label: string): string => {
    const col = seriesColumn(key)
    return label === col.label ? columnText(col, { withPeriod }) : label
  }
  // Bars over categories (hubs, hazards) run horizontally so every label stays readable at any width;
  // bars over periods stay vertical (time runs left to right).
  const horizontal = component.type === 'bar_chart' && !isTimeSeries(component)
  const manyLabels = component.type === 'bar_chart' && !horizontal && labels.length > 8
  // A bar category without any plottable value would be an unexplained gap: its axis label carries the
  // status ("Unavailable", "Insufficient data"; "No data" when several series are missing), never a 0.
  const missingText = new Map<string, string>()
  if (component.type === 'bar_chart') {
    for (const label of labels) {
      const missing = series.map((s) => cells.get(`${s.key}\u0000${label}`))
      if (missing.every((c) => plotValue(c) == null)) {
        const texts = new Set(missing.map((c, i) => formatCell(c, seriesColumn(series[i].key))))
        missingText.set(label, texts.size === 1 ? [...texts][0] : 'No data')
      }
    }
  }
  const tickProps = { fontSize: 12, fill: AXIS_TEXT }
  const categoryTick = (props: {
    x?: number | string
    y?: number | string
    payload?: { value?: unknown }
  }) => {
    const label = String(props.payload?.value ?? '')
    const status = missingText.get(label)
    if (horizontal) {
      return (
        <g transform={`translate(${props.x ?? 0},${props.y ?? 0})`}>
          <text {...tickProps} fill="var(--color-ink-2)" dy={status ? -2 : 4} textAnchor="end">
            {label}
          </text>
          {status && (
            <text fontSize={11} fill="var(--color-warn)" dy={11} textAnchor="end">
              {status}
            </text>
          )}
        </g>
      )
    }
    return (
      <g transform={`translate(${props.x ?? 0},${props.y ?? 0})`}>
        <g transform={manyLabels ? 'rotate(-35)' : undefined}>
          <text {...tickProps} dy={12} textAnchor={manyLabels ? 'end' : 'middle'}>
            {label}
          </text>
          {status && (
            <text
              fontSize={11}
              fill="var(--color-warn)"
              dy={27}
              textAnchor={manyLabels ? 'end' : 'middle'}
            >
              {status}
            </text>
          )}
        </g>
      </g>
    )
  }

  const tooltip = (
    <Tooltip
      cursor={
        component.type === 'line_chart'
          ? { stroke: BASELINE, strokeWidth: 1 }
          : { fill: 'var(--color-subtle)', fillOpacity: 0.8, stroke: 'none' }
      }
      isAnimationActive={false}
      active={dismissed ? false : undefined}
      allowEscapeViewBox={{ x: false, y: false }}
      position={narrow ? { x: TIP_INSET } : undefined}
      wrapperStyle={{ maxWidth: `calc(100% - ${2 * TIP_INSET}px)`, zIndex: 10 }}
      content={({ active, label }) => {
        if (!active || label == null) return null
        return (
          <div className="max-w-full min-w-40 rounded-control bg-tip px-3 py-2 text-caption text-white shadow-pop">
            <p className="mb-1 text-white/70">{String(label)}</p>
            {series.map((s, i) => {
              const cell = cells.get(`${s.key}\u0000${String(label)}`)
              if (!cell) return null
              const col = seriesColumn(s.key)
              const coverage = partialCoverageText(cell) // D74 U25: only when partial
              return (
                <p key={s.key} className="flex items-baseline gap-2">
                  {series.length > 1 && (
                    <span
                      className="inline-block h-2 w-2 shrink-0 translate-y-[-1px] rounded-full"
                      style={{ background: colors[i] }}
                    />
                  )}
                  {series.length > 1 && (
                    <span className="min-w-0 break-words text-white/80">
                      {seriesLabel(s.key, s.label)}
                    </span>
                  )}
                  <span className="ml-auto shrink-0 text-meta font-medium whitespace-nowrap tabular-nums">
                    {formatCell(cell, col)} {cell.value != null ? col.unit : ''}
                  </span>
                  {coverage && (
                    <span className="whitespace-nowrap tabular-nums text-warn-on-tip">
                      {coverage}
                    </span>
                  )}
                </p>
              )
            })}
          </div>
        )
      }}
    />
  )
  const valueAxis = {
    tick: tickProps,
    tickLine: false,
    ticks,
    domain: [ticks[0], ticks[ticks.length - 1]],
    interval: 0,
    tickFormatter: (v: number) => formatTick(v),
  } as const
  // Category labels are measured roughly (7 px per character at 12 px) to size the label column.
  const labelWidth = Math.min(200, Math.max(64, ...labels.map((l) => l.length * 7 + 12)))
  const xAxis = horizontal ? (
    <XAxis type="number" {...valueAxis} axisLine={false} height={24} />
  ) : (
    <XAxis
      dataKey="label"
      tick={component.type === 'bar_chart' ? categoryTick : tickProps}
      tickLine={false}
      axisLine={{ stroke: BASELINE }}
      interval={component.type === 'bar_chart' ? 0 : 'preserveStartEnd'}
      height={(manyLabels ? 64 : 28) + (missingText.size > 0 ? 16 : 0)}
      tickMargin={6}
    />
  )
  const yAxis = horizontal ? (
    <YAxis
      type="category"
      dataKey="label"
      tick={categoryTick}
      tickLine={false}
      axisLine={{ stroke: BASELINE }}
      interval={0}
      width={labelWidth}
    />
  ) : (
    <YAxis {...valueAxis} axisLine={false} width={56} />
  )
  // D44: direct value labels on short bar sets. The text is the shared formatter's output for the same
  // evidence cell as the table and tooltip; the unit stays on the axis caption. Missing values get no
  // label (their status is on the category axis), so nothing ever reads as 0. Skipped when the bars are
  // too many or too narrow to carry a label without overlap.
  const valueLabels =
    component.type === 'bar_chart' &&
    labels.length <= 12 &&
    (horizontal ? series.length <= 3 : series.length === 1 && labels.length <= 8)
  const valueText = (seriesKey: string, index: number | undefined): string | null => {
    const label = index != null ? labels[index] : undefined
    const cell = label != null ? cells.get(`${seriesKey}\u0000${label}`) : undefined
    return plotValue(cell) == null ? null : formatCell(cell, seriesColumn(seriesKey))
  }
  const longestValue = valueLabels
    ? Math.max(0, ...series.flatMap((s) => labels.map((_, i) => valueText(s.key, i)?.length ?? 0)))
    : 0
  const common = {
    data,
    margin: {
      top: valueLabels && !horizontal ? 18 : 8,
      right: valueLabels && horizontal ? longestValue * 7 + 16 : 16,
      bottom: 4,
      left: 0,
    },
  }
  // Horizontal bars: about 30 px per category (more for grouped bars), so the chart grows with the list.
  const rowHeight = Math.max(30, series.length * 14 + 16)
  const height = horizontal ? labels.length * rowHeight + 40 : manyLabels ? 320 : 256

  return (
    <div
      ref={box}
      className="px-2 pt-1 pb-3"
      onPointerDown={() => setDismissed(false)}
      onPointerMove={() => setDismissed(false)}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-2 pb-1">
        <span className="text-caption text-muted" title={first.help ?? undefined}>
          {first.unit}
        </span>
        {/* A single-hub line chart names its hub here too (time series are one series per hub, labelled with
            the hub's name); otherwise only a table, if any, would say which hub the line is. */}
        {(series.length > 1 || component.type === 'line_chart') && (
          <ul
            className="flex flex-wrap gap-x-4 gap-y-1 text-caption text-ink-2"
            aria-label="Legend"
          >
            {series.map((s, i) => (
              <li key={s.key} className="flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className={
                    component.type === 'line_chart'
                      ? 'inline-block h-0.5 w-3 rounded-full'
                      : 'inline-block h-2.5 w-2.5 rounded-[3px]'
                  }
                  style={{ background: colors[i] }}
                />
                {seriesLabel(s.key, s.label)}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div
        style={{ height }}
        role="img"
        aria-label={`${componentTitle(component)} (${component.type === 'line_chart' ? 'line chart' : 'bar chart'})`}
      >
        <ResponsiveContainer width="100%" height="100%">
          {component.type === 'line_chart' ? (
            <LineChart {...common}>
              <CartesianGrid stroke={GRID} vertical={false} />
              {xAxis}
              {yAxis}
              {tooltip}
              {series.map((s, i) => (
                <Line
                  key={s.key}
                  dataKey={s.key}
                  name={seriesLabel(s.key, s.label)}
                  type="linear"
                  stroke={colors[i]}
                  strokeWidth={2}
                  // Small dots stay on: isolated values between gaps (missing data) must remain visible.
                  dot={{ r: 3, strokeWidth: 1.5, stroke: 'var(--color-surface)', fill: colors[i] }}
                  activeDot={{ r: 5, strokeWidth: 2, stroke: 'var(--color-surface)' }}
                  connectNulls={false}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          ) : (
            <BarChart
              {...common}
              layout={horizontal ? 'vertical' : 'horizontal'}
              barGap={2}
              barCategoryGap="24%"
            >
              <CartesianGrid stroke={GRID} vertical={horizontal} horizontal={!horizontal} />
              {xAxis}
              {yAxis}
              {tooltip}
              {series.map((s, i) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={seriesLabel(s.key, s.label)}
                  fill={colors[i]}
                  radius={horizontal ? [0, 3, 3, 0] : [3, 3, 0, 0]}
                  maxBarSize={horizontal ? 18 : 44}
                  isAnimationActive={false}
                >
                  {valueLabels && (
                    <LabelList
                      dataKey={s.key}
                      content={(props) => {
                        const text = valueText(s.key, props.index)
                        if (text == null) return null
                        const x = Number(props.x ?? 0)
                        const y = Number(props.y ?? 0)
                        const w = Number(props.width ?? 0)
                        const h = Number(props.height ?? 0)
                        return (
                          <text
                            x={horizontal ? x + w + 6 : x + w / 2}
                            y={horizontal ? y + h / 2 : y - 6}
                            dy={horizontal ? 4 : 0}
                            textAnchor={horizontal ? 'start' : 'middle'}
                            fontSize={11}
                            fill="var(--color-ink-2)"
                            style={{ fontVariantNumeric: 'tabular-nums' }}
                          >
                            {text}
                          </text>
                        )
                      }}
                    />
                  )}
                </Bar>
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  )
}
