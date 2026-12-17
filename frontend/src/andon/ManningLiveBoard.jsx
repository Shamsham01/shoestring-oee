import { stationLabel, timeRange, zonedTime } from '../manning/board'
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

function StationCards({ stations, moves, zone }) {
  return (
    <section className="manning-tv-now" aria-labelledby="manning-now-heading">
      <h2 id="manning-now-heading">On station now</h2>
      {stations.length === 0 ? <p>No workstations match this scope.</p> : (
        <div className="manning-tv-stations" data-testid="manning-active-stations">
          {stations.map(({ workstation, active }) => (
            <article key={workstation.id} className={active.length ? 'is-staffed' : ''}>
              <header><span>{workstation.code}</span><h3>{workstation.name}</h3></header>
              {!active.length ? <p>No one assigned right now</p> : (
                <ul>{active.map((row) => {
                  const move = moves.find((item) => item.operator.id === row.operator.id
                    && item.from.id === workstation.id)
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
          ))}
        </div>
      )}
    </section>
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

export default function ManningLiveBoard({ board, clockNow }) {
  const { site, date, stations = [], moves = [], window } = board
  return (
    <div className="manning-tv-board" data-testid="manning-live-board">
      <UpcomingMoves moves={moves} zone={site.time_zone} />
      <StationCards stations={stations} moves={moves} zone={site.time_zone} />
      <ShiftTimeline stations={stations} window={window} zone={site.time_zone}
        clockNow={clockNow} date={date} />
    </div>
  )
}
