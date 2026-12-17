import { useState } from 'react'
import { Link } from 'react-router-dom'
import { FactorBars } from './parts'
import { factorPercent, factorTone, percentLabel, quantityFigure } from './metrics'

const FILTERS = [
  ['all', 'All'],
  ['running', 'Running'],
  ['paused', 'Paused'],
  ['downtime', 'Down'],
  ['idle', 'Idle'],
]

const STATE_LABEL = {
  running: 'Running',
  paused: 'Paused',
  downtime: 'Downtime',
  idle: 'Idle',
}

const STATE_TONE = {
  running: 'good',
  paused: 'warn',
  downtime: 'bad',
  idle: 'idle',
}

export default function WorkstationStrip({ stations, cells = [], zones = [], zoneChoices = [], onZones }) {
  const [filter, setFilter] = useState('all')
  const visible = filter === 'all' ? stations : stations.filter((row) => row.state === filter)
  const selected = new Set(zones)
  const grouped = new Set(cells.flatMap((cell) => cell.station_ids))
  const visibleById = new Map(visible.map((station) => [station.id, station]))
  const standalone = visible.filter((station) => !grouped.has(station.id))
  return (
    <section data-testid="workstations-strip" aria-labelledby={cells.length ? "production-cells-heading" : "workstations-heading"}>
      <div className="ov-section-head">
        {cells.length
          ? <h2 id="production-cells-heading">Production cells</h2>
          : <h2 id="workstations-heading">Workstations</h2>}
        <div className="ov-switch-row">
          <div className="ov-switch" role="group" aria-label="Zones" data-testid="zone-filter">
            <button
              type="button"
              aria-pressed={selected.size === 0}
              onClick={() => onZones?.([])}
            >
              All zones
            </button>
            {zoneChoices.map((choice) => {
              const token = choice.unassigned ? 'none' : String(choice.id)
              const on = selected.has(token)
              return (
                <button
                  key={token}
                  type="button"
                  aria-pressed={on}
                  onClick={() => {
                    const next = on ? zones.filter((item) => item !== token) : [...zones, token]
                    onZones?.(next)
                  }}
                >
                  {choice.name}
                </button>
              )
            })}
          </div>
          <div className="ov-switch" role="group" aria-label="Workstation status">
            {FILTERS.map(([key, label]) => (
              <button
                key={key}
                type="button"
                aria-pressed={filter === key}
                onClick={() => setFilter(key)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>
      {stations.length === 0 ? <p>No workstations in this view.</p> : null}
      {stations.length > 0 && visible.length === 0 ? <p>No workstations match this status.</p> : null}
      {cells.length > 0 && (
        <div className="ov-grid" data-testid="production-cell-grid">
          {cells.map((cell) => (
            <article className="ov-tile" key={cell.id}>
              <div className="ov-card-head">
                <span>{quantityFigure(cell.counts, 'good').primary} finished</span>
                <span className={`ov-badge is-${factorTone(factorPercent(cell.oee))}`}>
                  {percentLabel(factorPercent(cell.oee))}
                </span>
              </div>
              <h3>{cell.name}</h3>
              <p className="ov-code ss-mono">{cell.code}</p>
              <FactorBars compact availability={cell.availability}
                performance={cell.performance} quality={cell.quality} />
              <Link className="ov-open" to={`/operator?cell=${cell.id}`}>Open cell</Link>
              {cell.station_ids.some((id) => visibleById.has(id)) && (
                <details>
                  <summary>Workstations ({cell.station_ids.length})</summary>
                  {cell.station_ids.map((id) => visibleById.get(id))
                    .filter(Boolean).map((station) => (
                      <WorkstationCard key={station.id} station={station} cellId={cell.id} />
                    ))}
                </details>
              )}
            </article>
          ))}
        </div>
      )}
      {cells.length > 0 && standalone.length > 0 && <h3>Standalone workstations</h3>}
      <div className="ov-grid" data-testid="workstation-grid">
        {standalone.map((station) => <WorkstationCard key={station.id} station={station} />)}
      </div>
    </section>
  )
}

function WorkstationCard({ station, cellId }) {
  return (
    <article className={`ov-tile is-${STATE_TONE[station.state] || 'idle'}`}>
      <div className="ov-card-head">
        <span className={`ov-pill is-${STATE_TONE[station.state] || 'idle'}`}>
          {STATE_LABEL[station.state] || station.state}
        </span>
        <span className={`ov-badge is-${factorTone(factorPercent(station.oee))}`}>
          {percentLabel(factorPercent(station.oee))}
        </span>
      </div>
      <h3>{station.name}</h3>
      <p className="ov-code ss-mono">{station.code}</p>
      <p className="ov-place" title={`${station.department_name} · ${station.area_name}`}>
        {station.department_name} · {station.area_name}
      </p>
      <JobLine station={station} />
      <FactorBars
        compact
        availability={station.availability}
        performance={station.performance}
        quality={station.quality}
      />
      <Link
        className="ov-open"
        to={cellId ? `/operator?cell=${cellId}&station=${station.id}` : `/operator?workstation=${station.id}`}
        aria-label={`Open workstation ${station.name}`}
      >
        Open workstation
      </Link>
    </article>
  )
}

function JobLine({ station }) {
  const job = station.job
  if (!job) return <p className="ov-job-empty">No active job</p>
  const planned = Number(job.planned) || 0
  const processed = Number(job.processed) || 0
  const good = Number.isInteger(job.good) ? job.good : processed
  const width = planned > 0 ? Math.max(0, Math.min(100, (100 * good) / planned)) : 0
  const operators = (station.operators || []).join(', ')
  return (
    <div className="ov-job">
      <p className="ov-job-title">
        <span className="ss-mono">{job.job_number}</span>
        {' · '}
        {job.product_name}
      </p>
      <p className="ov-job-progress-label">
        {good} / {planned} {job.unit_of_measure || 'pcs'}
      </p>
      {planned > 0 ? (
        <div
          className="ov-track"
          role="meter"
          aria-label={`${job.job_number} progress`}
          aria-valuemin={0}
          aria-valuemax={planned}
          aria-valuenow={good}
        >
          <span className="ov-fill is-good" style={{ inlineSize: `${width}%` }} />
        </div>
      ) : null}
      <p>{operators || 'No operator signed in'}</p>
      {station.interruption?.reason ? <p className="ov-reason">{station.interruption.reason}</p> : null}
    </div>
  )
}
