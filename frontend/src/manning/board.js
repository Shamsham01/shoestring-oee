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

export const UNASSIGNED_AREA = 'unassigned'

export function manningAreas(stations) {
  const areas = new Map()
  for (const row of stations) {
    const station = row.workstation
    const areaId = station.area?.id || UNASSIGNED_AREA
    if (!areas.has(areaId)) {
      areas.set(areaId, {
        id: areaId,
        name: station.area?.name || 'No assembly area',
        department: station.department?.name || '',
        groups: new Map(),
      })
    }
    const groups = areas.get(areaId).groups
    const cell = station.production_cell
    const groupId = cell ? `cell:${cell.id}` : `station:${station.id}`
    if (!groups.has(groupId)) groups.set(groupId, { id: groupId, cell, stations: [] })
    groups.get(groupId).stations.push(row)
  }
  return [...areas.values()].sort((a, b) =>
    a.department.localeCompare(b.department) || a.name.localeCompare(b.name)
  ).map(({ groups, ...area }) => ({
    ...area,
    groups: [...groups.values()].sort((a, b) =>
      Number(b.stations.length > 1) - Number(a.stations.length > 1) ||
      (a.cell?.code || a.stations[0].workstation.code || '').localeCompare(
        b.cell?.code || b.stations[0].workstation.code || '', undefined, { numeric: true },
      )
    ).map((group) => ({
      ...group,
      stations: group.stations.sort((a, b) =>
        (a.workstation.step_sequence ?? Infinity) - (b.workstation.step_sequence ?? Infinity)
          || a.workstation.name.localeCompare(b.workstation.name, undefined, { numeric: true })
      ),
    })),
  }))
}

export function manningPages(areas, selection, pageSize = 4) {
  const pages = []
  for (const area of areas) {
    if (selection.length && !selection.includes(area.id)) continue
    for (let offset = 0; offset < area.groups.length; offset += pageSize) {
      pages.push({
        ...area,
        key: `${area.id}:${offset}`,
        groups: area.groups.slice(offset, offset + pageSize),
        number: 1 + Math.floor(offset / pageSize),
        count: Math.ceil(area.groups.length / pageSize),
      })
    }
  }
  return pages
}
