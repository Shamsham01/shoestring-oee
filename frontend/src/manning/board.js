export const wallTime = (value) => String(value || '').slice(0, 5)
export const timeRange = (row) => `${wallTime(row.start_time)}–${wallTime(row.end_time)}`
export const stationLabel = (station) => station.code ? `${station.code} · ${station.name}` : station.name

export function zonedTime(value, timeZone, seconds = false) {
  const time = new Date(value)
  if (!Number.isFinite(time.getTime())) return '—'
  return new Intl.DateTimeFormat(undefined, {
    timeZone, hour: '2-digit', minute: '2-digit', ...(seconds && { second: '2-digit' }),
    hourCycle: 'h23',
  }).format(time)
}

export function scopeValues(params) {
  return Object.fromEntries(['date', 'shift', 'department', 'area', 'workstation']
    .map((field) => [field, params.get(field) || '']).filter(([, value]) => value))
}

export function localDayOffset(day, offset) {
  if (!day) return ''
  const date = new Date(`${day}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0, 10)
}
