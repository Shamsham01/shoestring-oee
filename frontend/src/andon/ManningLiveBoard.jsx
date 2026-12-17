import { useEffect, useState } from 'react'
import { manningAreas, manningPages, stationLabel, timeRange, zonedTime } from '../manning/board'
import '../manning/manning.css'

function UpcomingMoves({ moves, zone }) {
  return (
    <section className="manning-tv-moves" aria-labelledby="manning-moves-heading">
      <h2 id="manning-moves-heading">Upcoming moves</h2>
      {moves.length === 0 ? <p>No more workstation moves scheduled.</p> : (
        <ol data-testid="manning-upcoming-moves">
          {moves.slice(0, 6).map((move) => (
            <li key={`${move.operator.id}-${move.at}`}>
              <time dateTime={move.at}>{zonedTime(move.at, zone)}</time>
              <span><strong>{move.operator.name}</strong><br />
                {move.from.name} <span aria-label="to">→</span> {move.to.name}
              </span>
            </li>
          ))}
        </ol>
      )}
      {moves.length > 6 && <p>{moves.length - 6} more moves are shown in the shift timeline.</p>}
    </section>
  )
}

function StationCard({ workstation, active, movesByOperator, zone, nested }) {
  return (
    <article className={active.length ? 'is-staffed' : ''}>
      <header>
        {nested && workstation.step_sequence != null && (
          <span>Step {workstation.step_sequence}{workstation.is_output_station ? ' · Output' : ''}</span>
        )}
        <h3>{workstation.name}</h3>
      </header>
      {!active.length ? <p>Not assigned now</p> : (
        <ul>{active.map((row) => {
          const move = movesByOperator.get(`${row.operator.id}:${workstation.id}`)
          return (
            <li key={row.id}>
              <div><strong>{row.operator.name}</strong>{row.note && <small>{row.note}</small>}</div>
              <span>{timeRange(row)}</span>
              {move && <span className="manning-tv-move-badge">
                Moves at {zonedTime(move.at, zone)} → {move.to.name}
              </span>}
            </li>
          )
        })}</ul>
      )}
    </article>
  )
}

function StationCards({ areas, moves, zone }) {
  const movesByOperator = new Map()
  for (const move of moves) {
    const key = `${move.operator.id}:${move.from.id}`
    if (!movesByOperator.has(key)) movesByOperator.set(key, move)
  }
  return (
    <section className="manning-tv-now" aria-labelledby="manning-now-heading">
      <h2 id="manning-now-heading">On station now</h2>
      {areas.length === 0 ? <p>No workstations match this scope.</p> : (
        <div data-testid="manning-active-stations">
          {areas.map((area) => (
            <section key={area.id} className="manning-tv-area">
              <h3>{area.name}{area.count > 1 ? ` · ${area.number} / ${area.count}` : ''}</h3>
              <div className="manning-tv-groups">
                {area.groups.map(({ id, cell, stations }) => cell && stations.length > 1 ? (
                  <section className="manning-tv-cell" key={id}>
                    <header><strong>{cell.name}</strong><span>{stations.filter(({ active }) => active.length).length} / {stations.length} staffed</span></header>
                    <div className="manning-tv-stations">
                      {stations.map((row) => <StationCard key={row.workstation.id} {...row} movesByOperator={movesByOperator} zone={zone} nested />)}
                    </div>
                  </section>
                ) : (
                  <div className="manning-tv-stations" key={id}>
                    {stations.map((row) => <StationCard key={row.workstation.id} {...row}
                      workstation={{ ...row.workstation, name: cell?.name || row.workstation.name }}
                      movesByOperator={movesByOperator} zone={zone} />)}
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </section>
  )
}

export function ManningCarouselSettings({ areas, selection, rotate, theme, onSave }) {
  const [selected, setSelected] = useState(selection)
  const [seconds, setSeconds] = useState(rotate || 20)
  const [light, setLight] = useState(theme === 'light')
  return (
    <details className="manning-carousel-settings">
      <summary>Area carousel</summary>
      <form onSubmit={(event) => {
        event.preventDefault()
        onSave(selected, Number(seconds), light ? 'light' : 'dark')
        event.currentTarget.closest('details').open = false
      }}>
        <fieldset>
          <legend>Assembly areas</legend>
          <p>Leave all unticked to include every area.</p>
          {areas.map((area) => <label key={area.id}>
            <input type="checkbox" checked={selected.includes(area.id)} onChange={(event) => {
              setSelected(event.target.checked ? [...selected, area.id] : selected.filter((id) => id !== area.id))
            }} /> {[area.department, area.name].filter(Boolean).join(' · ')}
          </label>)}
        </fieldset>
        <label>Seconds per page
          <input type="number" min="5" max="120" step="1" required value={seconds}
            onChange={(event) => setSeconds(event.target.value)} />
        </label>
        <label><input type="checkbox" checked={light} onChange={(event) => setLight(event.target.checked)} /> Light theme</label>
        <div className="manning-carousel-actions">
          <button type="submit">Start carousel</button>
          {rotate > 0 && <button type="button" onClick={(event) => {
            onSave([], 0, light ? 'light' : 'dark')
            event.currentTarget.closest('details').open = false
          }}>Stop carousel</button>}
        </div>
      </form>
    </details>
  )
}

function timelinePosition(row, start, end) {
  if (!Number.isFinite(start) || !(end > start)) return null
  const from = (Date.parse(row.starts_at) - start) * 100 / (end - start)
  const to = (Date.parse(row.ends_at) - start) * 100 / (end - start)
  if (!Number.isFinite(from) || !Number.isFinite(to) || from >= 100 || to < 0) return null
  return { left: `${Math.max(0, from)}%`, width: `${Math.max(0.6, Math.min(100, to) - Math.max(0, from))}%` }
}

function ShiftTimeline({ stations, window, zone, clockNow, date }) {
  const start = Date.parse(window?.starts_at)
  const end = Date.parse(window?.ends_at)
  const validWindow = Number.isFinite(start) && end > start
  const marker = validWindow ? (clockNow.getTime() - start) * 100 / (end - start) : -1
  const planned = stations.filter((row) => row.timeline.length)
  return (
    <section className="manning-tv-timeline" aria-labelledby="manning-timeline-heading">
      <div className="manning-tv-timeline-title">
        <h2 id="manning-timeline-heading">Shift timeline</h2>
        <span>{date}</span>
      </div>
      {planned.length === 0 ? <p>No assignments have been planned for this board.</p> : (
        <>
          {validWindow && <div className="manning-tv-ruler" aria-hidden="true">
            {[0, 25, 50, 75, 100].map((t) => (
              <span key={t}>{zonedTime(start + (end - start) * t / 100, zone)}</span>
            ))}
          </div>}
          {planned.map(({ workstation, timeline }) => (
            <div className="manning-tv-lanes" key={workstation.id}>
              <h3>{stationLabel(workstation)}</h3>
              <ol>
                {timeline.map((row) => {
                  const style = timelinePosition(row, start, end)
                  return (
                    <li key={row.id}>
                      <div className="manning-tv-lane-label"><strong>{row.operator.name}</strong>
                        <span>{timeRange(row)}</span></div>
                      {style && <div className="manning-tv-track" aria-hidden="true">
                        <span className="manning-tv-block" style={style} />
                        {marker >= 0 && marker <= 100 && <span className="manning-tv-marker" style={{ left: `${marker}%` }} />}
                      </div>}
                    </li>
                  )
                })}
              </ol>
            </div>
          ))}
        </>
      )}
    </section>
  )
}

export default function ManningLiveBoard({ board, clockNow, selection = [], rotate = 0, kiosk = false }) {
  const { site, date, stations = [], moves = [], window: shiftWindow } = board
  const areas = manningAreas(stations)
  const pages = rotate ? manningPages(areas, selection) : []
  const [pageIndex, setPageIndex] = useState(0)
  const [paused, setPaused] = useState(false)
  const pageCount = pages.length
  useEffect(() => {
    if (!(rotate > 0) || pageCount < 2 || paused) return undefined
    const timer = window.setInterval(() => {
      if (!document.hidden) setPageIndex((page) => (page + 1) % pageCount)
    }, rotate * 1000)
    return () => window.clearInterval(timer)
  }, [pageCount, paused, rotate])
  const index = pageCount ? pageIndex % pageCount : 0
  const page = pages[index]
  const visibleAreas = rotate ? (page ? [page] : []) : areas
  const visibleStations = page ? page.groups.flatMap((group) => group.stations) : rotate ? [] : stations
  const stationIds = new Set(visibleStations.map(({ workstation }) => workstation.id))
  const visibleMoves = rotate
    ? moves.filter((move) => stationIds.has(move.from.id) || stationIds.has(move.to.id))
    : moves
  return (
    <div className="manning-tv-board" data-testid="manning-live-board">
      {rotate > 0 && <div className="manning-carousel-status">
        {page
          ? <strong>{page.department ? `${page.department} · ` : ''}{page.name} · Page {index + 1} of {pageCount}</strong>
          : <strong>No workstations in the chosen carousel areas</strong>}
        {pageCount > 1 && !kiosk && <div>
          <button type="button" onClick={() => setPageIndex((index + pageCount - 1) % pageCount)}>Previous area page</button>
          <button type="button" onClick={() => setPaused(!paused)}>{paused ? 'Resume rotation' : 'Pause rotation'}</button>
          <button type="button" onClick={() => setPageIndex((index + 1) % pageCount)}>Next area page</button>
        </div>}
      </div>}
      <StationCards areas={visibleAreas} moves={visibleMoves} zone={site.time_zone} />
      <UpcomingMoves moves={visibleMoves} zone={site.time_zone} />
      <ShiftTimeline stations={visibleStations} window={shiftWindow} zone={site.time_zone}
        clockNow={clockNow} date={date} />
    </div>
  )
}
