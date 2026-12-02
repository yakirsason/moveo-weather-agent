// Display formatting shared by every view. Numbers are formatted, never recomputed.
import type { Cell, HazardCode } from './api/client'

export const HAZARD_LABELS: Record<HazardCode, string> = {
  WNTW: 'Winter Weather',
  CWAV: 'Cold Wave',
  ISTM: 'Ice Storm',
  IFLD: 'Inland Flooding',
  CFLD: 'Coastal Flooding',
  HRCN: 'Hurricane',
  TRND: 'Tornado',
  HAIL: 'Hail',
  SWND: 'Strong Wind',
  HWAV: 'Heat Wave',
}

const STATUS_TEXT: Record<Cell['status'], string> = {
  value: '',
  zero: '0',
  not_applicable: 'Not applicable',
  insufficient_data: 'Insufficient data',
  unavailable: 'Unavailable',
}

/** Fixed decimals as defined by the metric (Column.decimals). */
export function formatNumber(value: number, decimals: number): string {
  return value.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

export function formatCell(cell: Cell | undefined, decimals: number): string {
  if (!cell) return '—'
  if (cell.status === 'value' && cell.value != null) return formatNumber(cell.value, decimals)
  return STATUS_TEXT[cell.status]
}

export function formatShare(share: number): string {
  return `${Math.round(share * 100)}%`
}
