import { factorPercent } from '../../dashboard/metrics'

const SCRAP_DISPOSITIONS = new Set(['', 'FIRST_PASS_SCRAP', 'REWORK_SCRAP'])
const REWORK_DISPOSITIONS = new Set(['REWORK_REQUIRED'])

const STANDARD_REASONS = {
  no_planned_production_time: 'No planned production time in this period.',
  calendar_conflict: 'The shift calendar has a conflict.',
  no_approved_standard: 'Awaiting an approved cycle time.',
  no_operating_time: 'No operating time yet.',
  no_processed_quantity: 'No processed quantity yet.',
  rework_outcome_pending: 'Rework outcome is still pending.',
  quality_invalid: 'Quality records do not add up.',
  learning: 'Awaiting target learning.',
  no_output: 'No output recorded yet.',
  no_productive_time: 'No productive time yet.',
}

function wholeMinutes(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return null
  return Math.max(0, Math.trunc(number))
}

function compareName(left, right) {
  return left.name.localeCompare(right.name)
}

export function percentText(fraction) {
  if (!Number.isFinite(fraction) || fraction <= 0) return '0%'
  const rounded = Math.round(fraction * 1000) / 10
  if (rounded <= 0) return '0%'
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

export function factorContext(key, factor) {
  if (!factor) return ''
  const percent = factorPercent(factor)
  if (percent != null) {
    if (key === 'availability') {
      const operating = wholeMinutes(factor.operating_minutes)
      const planned = wholeMinutes(factor.planned_minutes)
      if (operating != null && planned != null) return `${operating} of ${planned} min planned`
    }
    if (key === 'performance') {
      const ideal = wholeMinutes(factor.ideal_minutes)
      const operating = wholeMinutes(factor.operating_minutes)
      if (ideal != null && operating != null) {
        return `${ideal} ideal min in ${operating} operating min`
      }
    }
    if (key === 'quality' && factor.numerator != null && factor.denominator != null) {
      return `${factor.numerator} / ${factor.denominator}`
    }
    return ''
  }
  if (factor.detail) return factor.detail
  if (factor.reason_label) return factor.reason_label
  if (factor.reason && STANDARD_REASONS[factor.reason]) return STANDARD_REASONS[factor.reason]
  if (key === 'performance' || key === 'oee') {
    return 'Awaiting an approved cycle time or target learning.'
  }
  return ''
}

/**
 * Recorded interruption rows in Pareto order: displayed minutes descending,
 * then stop count descending, then name ascending.
 */
export function downtimeRows(byReason) {
  const source = Array.isArray(byReason) ? byReason : []
  const rows = source.map((row) => {
    const seconds = Math.max(0, Number(row?.seconds) || 0)
    return {
      key: String(row?.id || row?.code || row?.name || 'uncoded'),
      name: row?.name || 'Uncoded',
      seconds,
      minutes: Math.max(0, Math.round(seconds / 60)),
      count: Math.max(0, Number(row?.count) || 0),
    }
  }).filter((row) => row.seconds > 0 || row.count > 0)
  rows.sort((left, right) => (
    right.minutes - left.minutes
    || right.count - left.count
    || compareName(left, right)
  ))
  return annotateShares(rows, 'seconds', (row) => `${row.minutes}m (${row.count})`)
}

export function qualityLossRows(payload) {
  const scrap = new Map()
  const rework = new Map()
  for (const row of qualityReasonSource(payload)) {
    const quantity = Number(row?.quantity) || 0
    if (quantity <= 0) continue
    const disposition = row?.disposition || ''
    const name = row?.name || 'No reason'
    const key = `${row?.reason || row?.code || name}|${disposition}`
    if (REWORK_DISPOSITIONS.has(disposition)) addQuantity(rework, key, name, quantity)
    else if (SCRAP_DISPOSITIONS.has(disposition)) addQuantity(scrap, key, name, quantity)
  }
  return {
    scrap: rankedQuantities(scrap),
    rework: rankedQuantities(rework),
  }
}

export function timeBreakdown(availability, label = 'Today') {
  if (!availability || availability.available !== true) return null
  const planned = wholeMinutes(availability.planned_minutes)
  const running = wholeMinutes(availability.operating_minutes)
  const downtime = wholeMinutes(availability.verified_loss_minutes)
  if (planned == null || planned <= 0 || running == null || downtime == null) return null
  const base = Math.max(planned, running + downtime, 1)
  return {
    label,
    planned,
    running,
    downtime,
    runningWidth: (100 * running) / base,
    downtimeWidth: (100 * downtime) / base,
    runningShare: running / planned,
    downtimeShare: downtime / planned,
  }
}

export function shiftTimeBreakdown(bars) {
  const downtime = bars?.downtime
  if (!downtime) return null
  return timeBreakdown({
    available: true,
    planned_minutes: downtime.planned_minutes,
    operating_minutes: downtime.operating_minutes,
    verified_loss_minutes: downtime.verified_loss_minutes,
  }, 'This shift')
}

/**
 * Hour buckets already returned by the shift operator panel.
 * Prefer running and downtime minutes. Fall back to OEE only when the
 * bucket has a real factor and no minute fields.
 */
export function shiftHourChart(hourly) {
  if (!Array.isArray(hourly) || hourly.length === 0) return null
  const points = []
  for (const bucket of hourly) {
    const availability = bucket?.availability || {}
    const running = wholeMinutes(availability.operating_minutes)
    const downtime = wholeMinutes(availability.verified_loss_minutes)
    const hasMinutes = running != null || downtime != null
    const oee = factorPercent(bucket?.oee)
    if (!hasMinutes && oee == null) continue
    points.push({
      key: String(bucket?.start || bucket?.label || points.length),
      label: bucket?.label || '',
      running: running ?? 0,
      downtime: downtime ?? 0,
      hasMinutes,
      oee,
    })
  }
  if (points.length === 0) return null
  const mode = points.some((point) => point.hasMinutes) ? 'minutes' : 'oee'
  const max = Math.max(1, ...points.map((point) => (
    mode === 'oee' ? (point.oee || 0) : point.running + point.downtime
  )))
  return {
    mode,
    points: points.map((point) => ({
      ...point,
      runningHeight: mode === 'minutes' ? (100 * point.running) / max : 0,
      downtimeHeight: mode === 'minutes' ? (100 * point.downtime) / max : 0,
      oeeHeight: mode === 'oee' && point.oee != null ? (100 * Math.min(100, point.oee)) / max : 0,
    })),
  }
}

function qualityReasonSource(payload) {
  if (!payload || typeof payload !== 'object') return []
  if (Array.isArray(payload.by_reason)) return payload.by_reason
  if (payload.mixed_policies && Array.isArray(payload.policies)) {
    return payload.policies.flatMap((section) => section?.by_reason || [])
  }
  return []
}

function addQuantity(map, key, name, quantity) {
  const existing = map.get(key)
  if (existing) existing.quantity += quantity
  else map.set(key, { key, name, quantity })
}

function rankedQuantities(map) {
  const rows = [...map.values()]
  rows.sort((left, right) => right.quantity - left.quantity || compareName(left, right))
  return annotateShares(rows, 'quantity', (row) => String(row.quantity))
}

function annotateShares(rows, valueKey, caption) {
  const total = rows.reduce((sum, row) => sum + row[valueKey], 0)
  let cumulative = 0
  return rows.map((row) => {
    cumulative += row[valueKey]
    return {
      ...row,
      share: total > 0 ? row[valueKey] / total : 0,
      cumulative: total > 0 ? cumulative / total : 0,
      caption: caption(row),
    }
  })
}
