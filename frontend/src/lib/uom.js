/** Format a quantity with an optional unit of measure. */

export function unitLabel(jobOrUom) {
  if (jobOrUom == null) return ''
  if (typeof jobOrUom === 'string') return jobOrUom
  return jobOrUom.product_unit_of_measure
    || jobOrUom.unit_of_measure
    || 'pcs'
}

export function quantityWithUnit(quantity, unit) {
  if (quantity == null) return ''
  const whole = Number(quantity)
  if (!Number.isFinite(whole)) return ''
  const label = (unit || 'pcs').trim()
  return label ? `${whole} ${label}` : String(whole)
}

export function formatByUnit(byUnit) {
  if (!Array.isArray(byUnit) || byUnit.length === 0) return ''
  return byUnit
    .map((row) => quantityWithUnit(row.quantity, row.unit))
    .join(' · ')
}

export function countWithUnit(counts, field = 'output') {
  if (!counts || counts.reason) {
    return { kind: 'missing', primary: 'Not available', detail: counts?.reason_label || '' }
  }
  const mixed = field === 'output' ? counts.output_mixed_units : counts.scrap_mixed_units
  const byUnit = field === 'output' ? counts.output_by_unit : counts.scrap_by_unit
  if (mixed) {
    const text = formatByUnit(byUnit)
    return { kind: 'value', primary: text || '—', detail: 'Mixed units' }
  }
  const quantity = counts[field]
  const unit = field === 'output' ? counts.unit_of_measure : counts.scrap_unit_of_measure
  return { kind: 'value', primary: quantityWithUnit(quantity, unit), detail: '' }
}

export function runRateText({ done, operatingMinutes, unit }) {
  const output = Number(done)
  const minutes = Number(operatingMinutes)
  if (!Number.isFinite(output) || !Number.isFinite(minutes) || minutes <= 0 || output <= 0) {
    return ''
  }
  const perHour = Math.round((output / minutes) * 60)
  return `${perHour} ${unit || 'pcs'}/hr`
}