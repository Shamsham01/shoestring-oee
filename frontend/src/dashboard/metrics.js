import { formatByUnit, quantityWithUnit } from '../lib/uom'

export const PERIODS = [
  ['current_shift', 'Current shift'],
  ['today', 'Today'],
  ['last_7_days', 'Last 7 days'],
  ['last_30_days', 'Last 30 days'],
  ['custom', 'Custom range'],
]

export function factorPercent(factor) {
  if (!factor || factor.available !== true
      || factor.numerator == null || factor.denominator == null
      || Number(factor.denominator) === 0) {
    return null
  }
  return (100 * Number(factor.numerator)) / Number(factor.denominator)
}

export function factorTone(percent) {
  if (percent == null || Number.isNaN(percent)) return 'neutral'
  if (percent >= 80) return 'good'
  if (percent >= 60) return 'warn'
  return 'bad'
}

export function percentLabel(percent) {
  if (percent == null) return 'Not available'
  const rounded = Math.round(percent * 10) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

export function quantityFigure(counts, field) {
  if (!counts || counts.reason) {
    return { kind: 'missing', primary: 'Not available', detail: counts?.reason_label || '' }
  }
  if (counts[`${field}_mixed_units`]) {
    const text = formatByUnit(counts[`${field}_by_unit`])
    return { kind: 'value', primary: text || '—', detail: 'Mixed units' }
  }
  const unit = field === 'scrap'
    ? counts.scrap_unit_of_measure
    : field === 'good'
      ? (counts.good_unit_of_measure || counts.unit_of_measure)
      : counts.unit_of_measure
  const quantity = counts[field]
  if (quantity == null) {
    return { kind: 'missing', primary: 'Not available', detail: counts.reason_label || '' }
  }
  return { kind: 'value', primary: quantityWithUnit(quantity, unit || 'pcs'), detail: '' }
}

export function entityKey(row) {
  return row?.unassigned || !row?.id ? 'none' : row.id
}

export function sameEntity(row, routeId) {
  if (!routeId) return false
  return entityKey(row) === routeId
}
