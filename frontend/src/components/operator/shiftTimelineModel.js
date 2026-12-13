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

/**
 * One lane per shift. Without shifts (missing calendar) one lane covers the
 * whole window. Each segment and marker gets a left offset and width in percent.
 */
export function timelineLanes(body) {
  if (!body || !Array.isArray(body.segments)) return []
  const zoneOffset = offsetOf(body.segments[0]?.local_start)
  const lanes = (body.shifts?.length ? body.shifts : [{
    id: 'window', name: 'Whole day', start: body.window?.start, end: body.window?.end,
    totals: body.totals,
  }])
  return lanes.map((shift) => {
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
        key: row.start + row.state,
        left: (100 * (from - start)) / span,
        width: (100 * (to - from)) / span,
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
    const ticks = []
    const firstHour = Math.ceil(start / 3600000) * 3600000
    const stepHours = span > 12 * 3600000 ? 4 : 2
    for (let tick = firstHour; tick <= end; tick += stepHours * 3600000) {
      ticks.push({ left: (100 * (tick - start)) / span, label: clockAt(tick, zoneOffset) })
    }
    const totals = shift.totals || {}
    return {
      id: shift.id,
      name: shift.name,
      startClock: clockAt(start, zoneOffset),
      endClock: clockAt(end, zoneOffset),
      segments,
      markers,
      ticks,
      totals: {
        running: minutesOf(totals.running_seconds),
        notRunning: minutesOf(totals.not_running_planned_seconds),
        idle: minutesOf(totals.idle_seconds),
        downtime: minutesOf((totals.downtime_seconds || 0) + (totals.downtime_uncoded_seconds || 0)),
        planned: minutesOf(totals.planned_elapsed_seconds),
      },
    }
  }).filter(Boolean)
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
