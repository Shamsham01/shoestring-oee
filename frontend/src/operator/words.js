import {
  jobOrderGood,
  jobPlannedQuantity,
  jobProgressLabel,
  remainingGoodParts,
} from '../lib/jobProgress'
import { quantityWithUnit, unitLabel } from '../lib/uom'

const QUALITY_WORDS = {
  FIRST_PASS_GOOD: 'First-pass accepted',
  REWORK_REQUIRED: 'Rework required',
  REWORK_ACCEPTED: 'Rework accepted',
  FIRST_PASS_SCRAP: 'Scrapped',
  REWORK_SCRAP: 'Rework scrapped',
}

export const QUALITY_ACTIONS = {
  first_pass_accepted: {
    path: '/quality/first-pass-accepted/',
    title: 'First-pass accepted',
    verb: 'Save first-pass accepted',
    needsReason: false,
    confirm: false,
    bucket: 'unclassified',
  },
  scrap: {
    path: '/quality/scrap/',
    title: 'Scrap',
    verb: 'Confirm scrap',
    needsReason: true,
    confirm: true,
    disposition: 'FIRST_PASS_SCRAP',
    bucket: 'unclassified',
  },
  rework_required: {
    path: '/quality/rework-required/',
    title: 'Rework required',
    verb: 'Save rework required',
    needsReason: true,
    confirm: false,
    disposition: 'REWORK_REQUIRED',
    bucket: 'unclassified',
  },
  rework_accepted: {
    path: '/quality/rework-accepted/',
    title: 'Rework accepted',
    verb: 'Save rework accepted',
    needsReason: false,
    confirm: false,
    bucket: 'rework',
  },
  rework_scrap: {
    path: '/quality/rework-scrap/',
    title: 'Rework scrap',
    verb: 'Confirm rework scrap',
    needsReason: true,
    confirm: true,
    disposition: 'REWORK_SCRAP',
    bucket: 'rework',
  },
  rework_completed: {
    path: '/quality/rework-completed/',
    title: 'Record rework',
    verb: 'Save rework',
    needsReason: true,
    confirm: false,
    disposition: 'REWORK_REQUIRED',
    bucket: 'allocatable',
    note: 'Saving marks them as successfully reworked. It does not increase the processed quantity.',
  },
}

const EVENT_WORDS = {
  JOB_STARTED: 'Started',
  JOB_PAUSED: 'Downtime reported',
  PAUSE_REASON_SET: 'Downtime reason set',
  JOB_RESUMED: 'Production resumed',
  JOB_SUSPENDED: 'Suspended',
  SESSION_SUSPENDED: 'Suspended',
  QUANTITY_RECORDED: 'Quantity recorded',
  JOB_COMPLETED: 'Completed',
}

export function formatWhen(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString(undefined, {
    hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short',
  })
}

export function describeEvent(event) {
  const when = formatWhen(event.occurred_at)
  const who = event.operator_name ? ` by ${event.operator_name}` : ''
  const where = event.station_name ? ` at ${event.station_name}` : ''
  if (event.event_type === 'QUANTITY_RECORDED') {
    const method = event.quantity_method === 'CUMULATIVE' ? 'total so far' : 'added'
    const entered = event.quantity_entered ?? event.quantity
    return `${when} Quantity recorded: ${method} ${entered}${who}.`
  }
  if (event.event_type === 'PAUSE_REASON_SET') {
    const reason = event.reason_name || 'the chosen reason'
    return `${when} Downtime reason set to ${reason}${who}.`
  }
  if (event.event_type === 'SESSION_SUSPENDED' || event.event_type === 'JOB_SUSPENDED') {
    const reason = event.reason_name ? `: ${event.reason_name}` : ''
    return `${when} Suspended${reason}${who}${where}.`
  }
  if (QUALITY_WORDS[event.quantity_category]) {
    const reason = event.reason_name ? ` (${event.reason_name})` : ''
    return `${when} ${QUALITY_WORDS[event.quantity_category]}: ${event.quantity}${reason}${who}.`
  }
  const verb = EVENT_WORDS[event.event_type] || 'Recorded'
  return `${when} ${verb}${who}${where}.`
}

export function statusLabel(job) {
  if (job.status === 'COMPLETED') {
    if (job.short_closed) return 'Completed short'
    if (job.over_produced) return 'Completed over plan'
    return 'Completed'
  }
  if (job.current_session_status === 'ACTIVE') return 'Running'
  if (job.current_session_status === 'PAUSED') return 'Downtime in progress'
  if (job.status === 'SUSPENDED') return 'Suspended'
  if (job.status === 'IN_PROGRESS') return 'In progress'
  return 'Not started'
}

export function progressText(job, quality, bars, progress) {
  const unit = unitLabel(job)
  const planned = jobPlannedQuantity(job, progress)
  const good = jobOrderGood(job, quality, bars, progress)
  return jobProgressLabel(job, good, planned, unit).replace(' / ', ' of ')
}

/** Good parts still needed to fulfill the order. Over-plan good output leaves none remaining. */
export function remainingQuantity(job, quality, bars, progress) {
  return remainingGoodParts(job, quality, bars, progress)
}

export function qualityAvailable(account, action) {
  if (!account || !action) return 0
  let value
  if (action.bucket === 'rework') value = account.rework_unresolved
  else if (goodByDefault(account)) value = account.allocatable ?? account.unclassified
  else value = account.unclassified
  return Number.isInteger(value) && value > 0 ? value : 0
}

export function goodByDefault(account) {
  return account?.quality_definition === 'GOOD_BY_DEFAULT_V1'
    || account?.quality_policy === 'GOOD_BY_DEFAULT'
}

export function qualityProblem({ value, available }) {
  if (!Number.isInteger(value) || value < 1) return 'Enter at least 1.'
  if (value > 1000000) return 'Enter 1,000,000 or less.'
  if (value > available) {
    return available < 1
      ? 'No units are waiting for this record.'
      : `Enter ${available} or fewer. Only that many units are waiting.`
  }
  return ''
}

export function ratioLabel(ratio) {
  if (!ratio || !Number.isInteger(ratio.numerator) || !Number.isInteger(ratio.denominator)) {
    return 'Not available'
  }
  return `${ratio.numerator} of ${ratio.denominator}`
}

export function dispositionLabel(category) {
  return QUALITY_WORDS[category] || category || ''
}

export function quantityProblem({ method, value, processed }) {
  if (!Number.isInteger(value) || value < 0) return 'Enter a whole number.'
  if (value > 1000000) return 'Enter 1,000,000 or less.'
  if (method === 'ADDITIONAL' && value < 1) return 'Enter at least 1.'
  if (method === 'CUMULATIVE' && value <= processed) {
    return `Enter a total higher than ${processed}.`
  }
  return ''
}

export function nextTotal({ method, value, processed }) {
  return method === 'CUMULATIVE' ? value : processed + value
}

/** What Record output would store. A blank entry changes nothing. */
export function outputPreview({ method, digits, processed, planned }) {
  const blank = digits === '' || digits === null || digits === undefined
  const entered = blank ? null : Number(digits)
  const problem = blank ? '' : quantityProblem({ method, value: entered, processed })
  const expected = !blank && !problem ? nextTotal({ method, value: entered, processed }) : null
  return {
    planned,
    recorded: processed,
    entered,
    expected,
    added: expected === null ? null : expected - processed,
    problem,
    over: expected !== null && expected > planned,
  }
}

export function wouldExceedPlan({ method, value, processed, planned }) {
  return nextTotal({ method, value, processed }) > planned
}

export function completionPreview({ processed, planned, finalMethod, finalValue }) {
  const hasFinal = finalValue !== '' && finalValue !== null && finalValue !== undefined
  const value = hasFinal ? Number(finalValue) : null
  if (hasFinal && !Number.isInteger(value)) {
    return { error: 'Enter a whole number.', total: processed, short: false, over: false, empty: false }
  }
  if (hasFinal) {
    const problem = quantityProblem({ method: finalMethod, value, processed })
    if (problem) return { error: problem, total: processed, short: false, over: false, empty: false }
  }
  const total = hasFinal ? nextTotal({ method: finalMethod, value, processed }) : processed
  return {
    error: '',
    total,
    short: total < planned,
    over: total > planned,
    empty: total < 1,
  }
}

export function sessionHere(job, station) {
  return Boolean(
    station?.current_session
    && station.current_session.job === job.id
    && (station.current_session.state === 'ACTIVE' || station.current_session.state === 'PAUSED'),
  )
}

/** Which actions the job panel offers. Server fields only; nothing is guessed as saved. */
export function panelMode(job, station) {
  if (!job || job.status === 'COMPLETED') return 'done'
  if (station?.current_session?.job === job.id) {
    return station.current_session.state === 'PAUSED' ? 'paused' : 'active'
  }
  if (job.current_session_status === 'ACTIVE' || job.current_session_status === 'PAUSED') return 'elsewhere'
  return 'start'
}

export function sessionIdFor(job, station) {
  if (station?.current_session?.job === job.id) return station.current_session.id
  if (panelMode(job, station) === 'elsewhere') return null
  return job.current_session || null
}

export function jobRunningElsewhere(job, station) {
  const current = job.current_session_status === 'ACTIVE' || job.current_session_status === 'PAUSED'
  return current && !sessionHere(job, station)
}

export function durationLabel(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours) return `${hours} h ${minutes} min ${secs} s`
  if (minutes) return `${minutes} min ${secs} s`
  return `${secs} s`
}

/** Compact timer for tight cockpit controls (no spaces inside unit suffixes). */
export function compactDurationLabel(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours) return `${hours}h ${minutes}m`
  if (minutes) return `${minutes}m ${secs}s`
  return `${secs}s`
}

/** Move open totals forward from the server figure. A closed session does not move. */
export function liveAccount(account, { now, fetchedAt, sessionOpen, paused }) {
  if (!account) return null
  const extra = sessionOpen ? Math.max(0, Math.floor((now - fetchedAt) / 1000)) : 0
  return {
    elapsed: account.production_elapsed_seconds + extra,
    interruption: account.recorded_interruption_seconds + (paused ? extra : 0),
    net: account.net_productive_seconds + (sessionOpen && !paused ? extra : 0),
  }
}

export function interruptionSeconds(row, { now, fetchedAt }) {
  if (!row) return null
  if (row.ended_at) return row.duration_seconds
  return row.duration_seconds + Math.max(0, Math.floor((now - fetchedAt) / 1000))
}

/** OEE quality ratios are reduced fractions (100/100 → 1/1); caption matches first-pass yield. */
export function qualityUnitCaption(factor, barsQuality, unit, qualityAccount) {
  if (qualityAccount && Number.isFinite(qualityAccount.processed)) {
    const processed = Math.trunc(qualityAccount.processed)
    const good = Math.trunc(qualityAccount.first_pass_good ?? NaN)
    if (processed > 0 && Number.isFinite(good) && good >= 0) {
      const suffix = unit ? ` ${unit}` : ''
      return `${good} of ${processed}${suffix}`
    }
  }
  const bar = barsQuality
  if (bar && Number.isFinite(bar.good) && Number.isFinite(bar.processed)) {
    const good = Math.trunc(bar.good)
    const processed = Math.trunc(bar.processed)
    if (processed >= 0 && good >= 0) {
      const suffix = unit ? ` ${unit}` : ''
      return `${good} of ${processed}${suffix}`
    }
  }
  if (!factor?.available) return ''
  const { numerator, denominator } = factor
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)) return ''
  const suffix = unit ? ` ${unit}` : ''
  return `${numerator} of ${denominator}${suffix}`
}

