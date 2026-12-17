import { useState } from 'react'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'

export const BENCH_PIN_KEY = 'shoestring.operatorBenchPin'

export function directoryEntries(data) {
  return [
    ...(data?.cells || []).filter((cell) => cell.stations.length),
    ...(data?.standalone_stations || []).map((station) => ({
      id: station.id, name: station.name, code: station.code,
      area_id: station.area_id, area_name: station.area_name,
      stations: [station], standalone: true,
    })),
  ]
}

export function readBenchPin(storage) {
  try {
    const pin = JSON.parse(storage.getItem(BENCH_PIN_KEY))
    return typeof pin?.cellId === 'string' && typeof pin.stationId === 'string' ? pin : null
  } catch {
    return null
  }
}

export function writeBenchPin(storage, pin) {
  try {
    if (pin) storage.setItem(BENCH_PIN_KEY, JSON.stringify(pin))
    else storage.removeItem(BENCH_PIN_KEY)
    return true
  } catch {
    return false
  }
}

export function CellPicker({ entries, query, onChoose, onCancel }) {
  const [search, setSearch] = useState('')
  const groups = new Map()
  const term = search.trim().toLocaleLowerCase()
  for (const entry of entries) {
    const label = entry.area_name || 'No assembly area'
    const searchable = [entry.name, entry.code, label, ...entry.stations.flatMap((s) => [s.name, s.code])]
    if (!searchable.some((value) => value?.toLocaleLowerCase().includes(term))) continue
    const key = entry.area_id || label
    if (!groups.has(key)) groups.set(key, { label, rows: [] })
    groups.get(key).rows.push(entry)
  }
  return (
    <section className="operator op-screen">
      <div className="op-panel op-picker">
        <h2>Choose a production cell</h2>
        <label className="form-label" htmlFor="cell-search">Search cells or workstations</label>
        <input id="cell-search" className="form-control" type="search" value={search}
          autoComplete="off" onChange={(event) => setSearch(event.target.value)} />
        {query.isPending && <Loading label="Loading production cells" />}
        {query.error && <ErrorAlert error={query.error} onRetry={() => query.refetch()} />}
        {Array.from(groups, ([key, group]) => (
          <section key={key} className="my-3">
            <h3 className="h6">{group.label}</h3>
            <div className="op-station-list">
              {group.rows.map((entry) => (
                <button key={entry.id} type="button" className="op-station"
                  aria-label={entry.standalone ? `${entry.name} (${entry.code})`
                    : `${entry.name} · ${entry.stations.length} ${entry.stations.length === 1 ? 'station' : 'stations'}`} onClick={() => onChoose(entry)}>
                  <span className="op-station-copy">
                    <span className="op-station-name">{entry.name}</span>
                    <span className="op-station-code"> · {entry.stations.length} {entry.stations.length === 1 ? 'station' : 'stations'}
                      {entry.standalone && ' · Standalone workstation'}</span>
                  </span>
                </button>
              ))}
            </div>
          </section>
        ))}
        {!query.isPending && !query.error && !groups.size && <p className="mt-3">No production cells or workstations match.</p>}
        {onCancel && <button type="button" className="btn btn-outline-secondary mt-3" onClick={onCancel}>Cancel</button>}
      </div>
    </section>
  )
}

export function BenchNavigation({ cell, stationId, pinned, onPin, onOverview, onStation }) {
  return (
    <nav className="op-cell-bench-nav" aria-label="Workstation benches">
      <button type="button" className="btn btn-sm btn-outline-secondary" onClick={onOverview}>← {cell.name} Overview</button>
      <ul>
        {cell.stations.map((station) => (
          <li key={station.id}>
            <button type="button"
              className={`btn btn-sm ${station.id === stationId ? 'btn-primary' : 'btn-outline-secondary'}`}
              aria-current={station.id === stationId ? 'location' : undefined}
              title={station.name} onClick={() => onStation(station.id)}>
              {station.code || station.name}
            </button>
          </li>
        ))}
      </ul>
      {onPin && <button type="button" className="btn btn-sm btn-outline-secondary op-cell-pin" aria-pressed={pinned} onClick={onPin}>
        {pinned ? 'Unpin this workstation' : 'Pin this workstation on this screen'}
      </button>}
    </nav>
  )
}
