import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from 'react-bootstrap'
import { api } from '../../api/client'
import ErrorAlert from '../ErrorAlert'
import Loading from '../Loading'
import GapDialog from './GapDialog'
import {
  MARKER_LABELS,
  STATE_LABELS,
  gapFor,
  isNotRunning,
  shiftDate,
  timelineLanes,
} from './shiftTimelineModel'

const LEGEND = ['running', 'downtime', 'downtime_uncoded', 'paused_planned', 'idle', 'break',
  'planned_stop', 'off_shift']

function markerGlyph(type) {
  if (type === 'JOB_STARTED') return '▶'
  if (type === 'JOB_COMPLETED') return '✓'
  if (type === 'SESSION_SUSPENDED') return '⏸'
  if (type === 'SCRAP_RECORDED') return '✕'
  return '↺'
}

function segmentTitle(row) {
  const what = row.reason?.name ? STATE_LABELS[row.state] + ': ' + row.reason.name : STATE_LABELS[row.state]
  const job = row.job?.job_number ? ' · ' + row.job.job_number : ''
  return row.clipStart + '–' + row.clipEnd + ' ' + what + job + ' (' + row.minutes + ' min)'
}

function Lane({ lane, showAll, onGap }) {
  return (
    <section className="ws-tl-lane" data-testid="ws-timeline-lane" aria-label={lane.name + ' ' + lane.startClock + '–' + lane.endClock}>
      <header className="ws-tl-lane-head">
        <strong>{lane.name}</strong>
        <span className="tabular-nums">{lane.startClock}–{lane.endClock}</span>
        <span className="ws-tl-lane-totals tabular-nums">
          <span className="ws-tl-run-text">Running {lane.totals.running}m</span>
          {' · '}
          <span className="ws-tl-stop-text">Not running {lane.totals.notRunning}m</span>
          {lane.totals.idle > 0 ? ' · Idle ' + lane.totals.idle + 'm' : ''}
        </span>
      </header>
      <div className="ws-tl-markers" aria-hidden="true">
        {lane.markers.map((marker) => (
          <span
            key={marker.id}
            className={'ws-tl-marker ws-tl-marker-' + marker.type.toLowerCase()}
            style={{ left: marker.left + '%' }}
            title={marker.clock + ' ' + MARKER_LABELS[marker.type] + (marker.job ? ' · ' + marker.job.job_number : '') + (marker.quantity ? ' · ' + marker.quantity : '')}
          >{markerGlyph(marker.type)}</span>
        ))}
      </div>
      <div className="ws-tl-track">
        {lane.segments.map((row) => (
          <span
            key={row.key}
            className={'ws-tl-seg ws-tl-' + row.state + (row.loss ? ' ws-tl-loss' : '') + (row.reason?.declared ? ' ws-tl-declared' : '')}
            style={{ left: row.left + '%', width: row.width + '%' }}
            title={segmentTitle(row)}
            onClick={row.state === 'idle' && row.loss && !row.declaration_id ? () => onGap?.(row) : undefined}
          />
        ))}
      </div>
      <div className="ws-tl-run-strip" aria-hidden="true">
        {lane.segments.filter((row) => row.state === 'running' || isNotRunning(row.state)).map((row) => (
          <span
            key={row.key}
            className={row.state === 'running' ? 'ws-tl-strip-run' : 'ws-tl-strip-stop'}
            style={{ left: row.left + '%', width: row.width + '%' }}
          />
        ))}
      </div>
      <div className="ws-tl-axis" aria-hidden="true">
        {lane.ticks.map((tick) => (
          <span key={tick.label + tick.left} style={{ left: tick.left + '%' }}>{tick.label}</span>
        ))}
      </div>
      <details className="ws-tl-details" open={showAll}>
        <summary>Events table</summary>
        <div className="ws-jobs-scroll">
          <table data-testid="ws-timeline-table">
            <caption className="visually-hidden">{lane.name} events</caption>
            <thead>
              <tr><th scope="col">From</th><th scope="col">To</th><th scope="col">State</th><th scope="col">Job</th><th scope="col" className="ws-num">Min</th></tr>
            </thead>
            <tbody>
              {lane.segments.filter((row) => row.state !== 'future').map((row) => (
                <tr key={row.key} className={isNotRunning(row.state) ? 'ws-tl-row-stop' : undefined}>
                  <td className="tabular-nums">{row.clipStart}</td>
                  <td className="tabular-nums">{row.clipEnd}</td>
                  <td>{STATE_LABELS[row.state]}{row.reason?.name ? ': ' + row.reason.name : ''}</td>
                  <td>
                    {row.job?.job_number || '—'}
                    {row.state === 'idle' && row.loss && !row.declaration_id && onGap && (
                      <Button size="sm" variant="link" className="ws-tl-declare" onClick={() => onGap(row)}>Declare reason</Button>
                    )}
                  </td>
                  <td className="ws-num tabular-nums">{row.minutes}</td>
                </tr>
              ))}
              {lane.markers.map((marker) => (
                <tr key={marker.id}>
                  <td className="tabular-nums">{marker.clock}</td>
                  <td />
                  <td>{MARKER_LABELS[marker.type]}{marker.quantity ? ' (' + marker.quantity + ')' : ''}{marker.reason?.name ? ': ' + marker.reason.name : ''}</td>
                  <td>{marker.job?.job_number || '—'}</td>
                  <td />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  )
}

export default function ShiftTimeline({ workstationId, initialDate = null, operatorOnly = true }) {
  const [gap, setGap] = useState(null)
  const [day, setDay] = useState(initialDate)
  const [shiftId, setShiftId] = useState('all')
  const timeline = useQuery({
    queryKey: ['workstation-analytics', 'timeline', workstationId, day],
    queryFn: ({ signal }) => api.workstationTimeline(workstationId, day, signal),
    enabled: Boolean(workstationId),
  })
  const body = timeline.data
  const shown = body?.date || day
  const lanes = timelineLanes(body)
  const visible = shiftId === 'all' ? lanes : lanes.filter((lane) => lane.id === shiftId)
  return (
    <section className="ws-timeline" data-testid="ws-timeline" aria-labelledby="ws-timeline-title">
      <div className="ws-split-head ws-tl-head">
        <div>
          <h3 id="ws-timeline-title">Shift timeline</h3>
          <p>Running and not-running time by shift. Idle is planned time with no job open.</p>
        </div>
        <div className="ws-tl-nav">
          <Button size="sm" variant="outline-secondary" aria-label="Previous day" disabled={!shown}
            onClick={() => { setDay(shiftDate(shown, -1)); setShiftId('all') }}>‹</Button>
          <span className="tabular-nums" data-testid="ws-timeline-date">{shown || 'Today'}</span>
          <Button size="sm" variant="outline-secondary" aria-label="Next day" disabled={!shown}
            onClick={() => { setDay(shiftDate(shown, 1)); setShiftId('all') }}>›</Button>
          {lanes.length > 1 && (
            <select className="form-select form-select-sm" aria-label="Shift" value={shiftId}
              onChange={(event) => setShiftId(event.target.value)}>
              <option value="all">All shifts</option>
              {lanes.map((lane) => <option key={lane.id} value={lane.id}>{lane.name}</option>)}
            </select>
          )}
        </div>
      </div>
      {timeline.isPending && <Loading label="Loading shift timeline" />}
      {timeline.error && <ErrorAlert error={timeline.error} onRetry={() => timeline.refetch()} />}
      {body && body.calendar_status !== 'ok' && (
        <p className="ws-empty">No shift calendar for this day, so idle time is not shown.</p>
      )}
      {body && visible.length === 0 && <p className="ws-empty">Nothing to show for this day.</p>}
      {visible.map((lane) => <Lane key={lane.id} lane={lane} showAll={false} onGap={(row) => setGap(gapFor(body, row))} />)}
      <GapDialog gap={gap} workstationId={workstationId} operatorOnly={operatorOnly} onClose={() => setGap(null)} />
      {body && (
        <ul className="ws-tl-legend" aria-label="Legend">
          {LEGEND.map((state) => (
            <li key={state}><span className={'ws-swatch ws-tl-' + state} aria-hidden="true" />{STATE_LABELS[state]}</li>
          ))}
        </ul>
      )}
    </section>
  )
}
