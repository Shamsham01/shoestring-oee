// Pure helpers for the shift timeline. Times are shown in the site's zone using the
// local_* strings the API returns, so the browser's own zone does not matter.

export const STATE_LABELS = {
  running: 'Running',
  downtime: 'Downtime',
  downtime_uncoded: 'Downtime, no reason',
  paused_planned: 'Planned pause',
  idle: 'Idle, no job',
  break: 'Break',
  planned_stop: 'Planned stop',
  holiday: 'Holiday',
  off_shift: 'Off shift',
  future: 'Still to come',
}

export const MARKER_LABELS = {
  JOB_STARTED: 'Job started',
  JOB_COMPLETED: 'Job completed',
  SESSION_SUSPENDED: 'Job suspended',
  SCRAP_RECORDED: 'Scrap',
  REWORK_RECORDED: 'Rework',
  REWORK_TIME_STARTED: 'Rework started',
  REWORK_TIME_ENDED: 'Rework ended',
}

const NOT_RUNNING = new Set(['downtime', 'downtime_uncoded', 'paused_planned', 'idle'])

export function isNotRunning(state) {
  return NOT_RUNNING.has(state)
}

export function localClock(value) {
  if (typeof value !== 'string' || value.length < 16) return '—'
  return value.slice(11, 16)
}

export function minutesOf(seconds) {
  const number = Number(seconds)
  if (!Number.isFinite(number) || number <= 0) return 0
  return Math.floor(number / 60)
}

export function shiftDate(value, delta) {
  const [year, month, day] = String(value).split('-').map(Number)
  const next = new Date(Date.UTC(year, month - 1, day + delta))
  return next.toISOString().slice(0, 10)
}

function ms(value) {
  const time = Date.parse(value)
  return Number.isNaN(time) ? null : time
}

function offsetOf(local) {
  const match = /([+-]\d\d):?(\d\d)$/.exec(local || '')
  if (!match) return 0
  const sign = match[1].startsWith('-') ? -1 : 1
  return sign * (Math.abs(Number(match[1])) * 60 + Number(match[2]))
}

function clockAt(time, offsetMinutes) {
  return new Date(time + offsetMinutes * 60000).toISOString().slice(11, 16)
}

// Colour and legend groups. Idle time is split three ways so an unexplained gap
// is never mistaken for one somebody has already declared.
export const CATEGORY_LABELS = {
  running: 'Running',
  downtime: 'Downtime',
  downtime_uncoded: 'Downtime, no reason',
  paused_planned: 'Planned pause',
  idle_unexplained: 'Unexplained idle',
  idle_declared: 'Declared idle',
  idle_short: 'Short gap',
  break: 'Break',
  planned_stop: 'Planned stop',
  holiday: 'Holiday',
  off_shift: 'No shift',
  future: 'Still to come',
}

const DOWNTIME_KINDS = {
  UNPLANNED_DOWNTIME: 'unplanned',
  TEMPORARY_PAUSE: 'temporary',
  UNKNOWN_INTERRUPTION: 'unknown',
}

/** The colour group of one segment. */
export function categoryOf(row) {
  if (row.state === 'idle') {
    if (row.reason?.declared || row.declaration_id) return 'idle_declared'
    return row.loss ? 'idle_unexplained' : 'idle_short'
  }
  return row.state
}

/** Downtime is coloured by the category of its reason. */
export function downtimeKind(row) {
  return DOWNTIME_KINDS[row.reason?.classification] || 'unknown'
}

// Categories that make up planned time that has already passed.
const PLANNED_ELAPSED = ['running', 'downtime', 'downtime_uncoded', 'paused_planned',
  'idle_unexplained', 'idle_declared', 'idle_short']
const LOSS = ['downtime', 'downtime_uncoded', 'idle_unexplained', 'idle_declared']

function tickStep(span) {
  const hours = span / 3600000
  for (const step of [1, 2, 3, 4, 6, 8]) {
    if (hours / step <= 7.01) return step
  }
  return 12
}

// A run that ends on the clock it started on is whole days long: say 24:00, not 00:00.
function endClockAt(start, end, offsetMinutes) {
  const clock = clockAt(end, offsetMinutes)
  return clock === clockAt(start, offsetMinutes) && end - start >= 23 * 3600000 ? '24:00' : clock
}

function ticksFor(start, end, zoneOffset) {
  const span = end - start
  const step = tickStep(span)
  const ticks = []
  const first = Math.ceil(start / 3600000) * 3600000
  for (let at = first; at <= end; at += 3600000) {
    const clock = clockAt(at, zoneOffset)
    const hour = Number(clock.slice(0, 2))
    const major = hour % step === 0
    ticks.push({ left: (100 * (at - start)) / span, label: major ? clock : '', major })
  }
  return ticks
}

/** Markers closer than minGapPct of the lane width share one icon with a count. */
export function markerClusters(markers, minGapPct) {
  const out = []
  for (const marker of markers) {
    const last = out[out.length - 1]
    if (last && marker.left - last.left < minGapPct) {
      last.items.push(marker)
      continue
    }
    out.push({ id: marker.id, left: marker.left, type: marker.type, items: [marker] })
  }
  return out
}

export function summarise(rows) {
  const minutes = Object.fromEntries(Object.keys(CATEGORY_LABELS).map((key) => [key, 0]))
  for (const row of rows) minutes[row.category] += (row.ms || 0) / 60000
  const planned = PLANNED_ELAPSED.reduce((sum, key) => sum + minutes[key], 0)
  const loss = LOSS.reduce((sum, key) => sum + minutes[key], 0)
  const round = Object.fromEntries(Object.entries(minutes).map(([key, value]) => [key, Math.round(value)]))
  return {
    minutes: round,
    planned: Math.round(planned),
    running: round.running,
    downtime: round.downtime + round.downtime_uncoded,
    idle: round.idle_unexplained + round.idle_declared + round.idle_short,
    unexplained: round.idle_unexplained,
    availability: planned > 0 ? Math.max(0, Math.min(100, Math.round((100 * (planned - loss)) / planned))) : null,
  }
}

function buildLane(body, shift, zoneOffset, extra = {}) {
  const start = ms(shift.start)
  const end = ms(shift.end)
  if (start == null || end == null || end <= start) return null
  const span = end - start
  const segments = []
  for (const row of body.segments) {
    const from = Math.max(start, ms(row.start))
    const to = Math.min(end, ms(row.end))
    if (!(to > from)) continue
    segments.push({
      ...row,
      key: row.start + row.state + (row.declaration_id || ''),
      category: categoryOf(row),
      left: (100 * (from - start)) / span,
      width: (100 * (to - from)) / span,
      ms: to - from,
      clipStart: clockAt(from, zoneOffset),
      clipEnd: clockAt(to, zoneOffset),
      minutes: Math.round((to - from) / 60000),
    })
  }
  const markers = (body.markers || [])
    .filter((marker) => {
      const at = ms(marker.at)
      return at != null && at >= start && at < end
    })
    .map((marker) => ({
      ...marker,
      left: (100 * (ms(marker.at) - start)) / span,
      clock: clockAt(ms(marker.at), zoneOffset),
    }))
  const asOf = ms(body.as_of)
  const now = asOf != null && asOf >= start && asOf <= end
    ? { left: (100 * (asOf - start)) / span, clock: clockAt(asOf, zoneOffset) }
    : null
  const totals = shift.totals || {}
  return {
    id: shift.id,
    name: shift.name,
    startClock: clockAt(start, zoneOffset),
    endClock: endClockAt(start, end, zoneOffset),
    spanHours: span / 3600000,
    segments,
    markers,
    ticks: ticksFor(start, end, zoneOffset),
    now,
    summary: summarise(segments),
    totals: {
      running: minutesOf(totals.running_seconds),
      notRunning: minutesOf(totals.not_running_planned_seconds),
      idle: minutesOf(totals.idle_seconds),
      downtime: minutesOf((totals.downtime_seconds || 0) + (totals.downtime_uncoded_seconds || 0)),
      planned: minutesOf(totals.planned_elapsed_seconds),
    },
    ...extra,
  }
}

/**
 * Lanes for the timeline. In 'shift' mode there is one lane per shift, each
 * zoomed to that shift. In 'day' mode one lane covers the whole window and the
 * shifts become labelled bands on it. Without shifts (missing calendar) one
 * lane covers the whole window either way. Each segment, marker and tick gets
 * a left offset in percent.
 */
export function timelineLanes(body, mode = 'shift') {
  if (!body || !Array.isArray(body.segments)) return []
  const zoneOffset = offsetOf(body.segments[0]?.local_start)
  const shifts = body.shifts || []
  const window = {
    id: 'window', name: 'Whole day', start: body.window?.start, end: body.window?.end,
    totals: body.totals,
  }
  if (!shifts.length) {
    const lane = buildLane(body, window, zoneOffset, { bands: [] })
    return lane ? [lane] : []
  }
  if (mode === 'day') {
    const winStart = ms(window.start)
    const winEnd = ms(window.end)
    const span = winEnd - winStart
    const bands = shifts.map((shift) => {
      const from = Math.max(winStart, ms(shift.start))
      const to = Math.min(winEnd, ms(shift.end))
      const inside = buildLane(body, shift, zoneOffset)
      return {
        id: shift.id,
        name: shift.name,
        startClock: clockAt(ms(shift.start), zoneOffset),
        endClock: endClockAt(ms(shift.start), ms(shift.end), zoneOffset),
        left: (100 * (from - winStart)) / span,
        width: (100 * (to - from)) / span,
        summary: inside?.summary || summarise([]),
      }
    })
    const lane = buildLane(body, window, zoneOffset, { bands, wholeDay: true })
    return lane ? [lane] : []
  }
  return shifts.map((shift) => buildLane(body, shift, zoneOffset, { bands: [] })).filter(Boolean)
}

/** One line for a tooltip or a screen reader. */
export function describeSegment(row) {
  const name = CATEGORY_LABELS[row.category] || row.state
  const why = row.reason?.name ? ': ' + row.reason.name : ''
  const job = row.job?.job_number ? ', job ' + row.job.job_number : ''
  return name + why + ', ' + row.clipStart + ' to ' + row.clipEnd + ', ' + row.minutes + ' min' + job
}

function localIso(time, offsetMinutes) {
  return new Date(time + offsetMinutes * 60000).toISOString().slice(0, 16)
}

/** The parts of an idle gap that nobody has declared yet, in milliseconds. */
export function freeIntervals(gap) {
  const start = ms(gap?.start)
  const end = ms(gap?.end)
  if (start == null || end == null || end <= start) return []
  const offset = offsetOf(gap.local_start)
  const taken = (gap.declarations || [])
    .map((row) => [ms(row.start), ms(row.end)])
    .filter(([a, b]) => a != null && b != null)
    .sort((left, right) => left[0] - right[0])
  const out = []
  let cursor = start
  for (const [a, b] of taken) {
    if (b <= cursor || a >= end) continue
    if (a > cursor) out.push([cursor, a])
    cursor = Math.max(cursor, b)
  }
  if (cursor < end) out.push([cursor, end])
  return out
    .filter(([a, b]) => b - a >= 60000)
    .map(([a, b]) => ({ start: a, end: b, ms: b - a, localStart: localIso(a, offset), localEnd: localIso(b, offset) }))
}

/** The unexplained gap above the threshold that ended just now, if any. */
export function promptGap(body, nowMs, withinMs = 10 * 60000) {
  const gaps = (body?.gaps || []).filter(
    (gap) => gap.above_threshold && gap.unexplained_seconds >= 60,
  )
  const last = gaps[gaps.length - 1]
  if (!last) return null
  const end = ms(last.end)
  if (end == null || Math.abs(nowMs - end) > withinMs) return null
  return last
}

export function gapFor(body, segment) {
  const at = ms(segment?.start)
  return (body?.gaps || []).find((gap) => ms(gap.start) <= at && at < ms(gap.end)) || null
}

const LEGEND_ORDER = ['running', 'downtime_unplanned', 'downtime_temporary', 'downtime_unknown',
  'downtime_uncoded', 'paused_planned', 'idle_unexplained', 'idle_declared', 'idle_short',
  'break', 'planned_stop', 'holiday', 'off_shift']

export const LEGEND_LABELS = {
  ...CATEGORY_LABELS,
  downtime_unplanned: 'Unplanned downtime',
  downtime_temporary: 'Temporary pause',
  downtime_unknown: 'Other interruption',
}

const ALWAYS = new Set(['running', 'idle_unexplained'])

/** Legend rows with minutes and the share of planned time that has passed. */
export function legendFor(lanes) {
  const minutes = {}
  for (const lane of lanes) {
    for (const row of lane.segments) {
      const key = row.category === 'downtime' ? 'downtime_' + downtimeKind(row) : row.category
      minutes[key] = (minutes[key] || 0) + row.ms / 60000
    }
  }
  const planned = ['running', 'downtime_unplanned', 'downtime_temporary', 'downtime_unknown',
    'downtime_uncoded', 'paused_planned', 'idle_unexplained', 'idle_declared', 'idle_short']
    .reduce((sum, key) => sum + (minutes[key] || 0), 0)
  return LEGEND_ORDER
    .filter((key) => ALWAYS.has(key) || (minutes[key] || 0) >= 0.5)
    .map((key) => {
      const value = Math.round(minutes[key] || 0)
      const counts = key !== 'break' && key !== 'planned_stop' && key !== 'holiday' && key !== 'off_shift'
      return {
        key,
        label: LEGEND_LABELS[key],
        minutes: value,
        percent: counts && planned > 0 ? Math.round((100 * (minutes[key] || 0)) / planned) : null,
      }
    })
}
