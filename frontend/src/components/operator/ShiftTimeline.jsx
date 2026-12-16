import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from 'react-bootstrap'
import { api } from '../../api/client'
import ErrorAlert from '../ErrorAlert'
import Loading from '../Loading'
import GapDialog from './GapDialog'
import './shift-timeline.css'
import {
  CATEGORY_LABELS,
  MARKER_LABELS,
  STATE_LABELS,
  describeSegment,
  downtimeKind,
  gapFor,
  isNotRunning,
  legendFor,
  markerClusters,
  shiftDate,
  timelineLanes,
} from './shiftTimelineModel'

const EMPTY_NOTE = {
  missing: 'No shift calendar covers this day, so planned time and idle time are not shown. Assign a shift in Administration → Calendar.',
  conflict: 'Two shifts overlap on this day, so planned time cannot be worked out. Fix the overlap in Administration → Calendar.',
}

const ICON_PATHS = {
  JOB_STARTED: <path d="M4.5 3.2v7.6L11 7z" fill="currentColor" />,
  JOB_COMPLETED: <path d="M3.2 7.4l2.6 2.6 5-5.4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />,
  SESSION_SUSPENDED: <path d="M4.6 3.6v6.8M9.4 3.6v6.8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />,
  SCRAP_RECORDED: <path d="M4 4l6 6M10 4l-6 6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />,
  REWORK: <path d="M10.6 5.2A3.8 3.8 0 1 0 10.8 9M10.6 2.6v2.8H7.8" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />,
}

function MarkerIcon({ type }) {
  return (
    <svg viewBox="0 0 14 14" width="12" height="12" aria-hidden="true" focusable="false">
      {ICON_PATHS[type] || ICON_PATHS.REWORK}
    </svg>
  )
}

function markerKind(type) {
  if (type === 'JOB_STARTED') return 'start'
  if (type === 'JOB_COMPLETED') return 'done'
  if (type === 'SESSION_SUSPENDED') return 'pause'
  if (type === 'SCRAP_RECORDED') return 'scrap'
  return 'rework'
}

function markerLine(marker) {
  return marker.clock + ' ' + MARKER_LABELS[marker.type]
    + (marker.job ? ' · ' + marker.job.job_number : '')
    + (marker.quantity ? ' · ' + marker.quantity : '')
    + (marker.reason?.name ? ' · ' + marker.reason.name : '')
}

function segmentClass(row) {
  const kind = row.category === 'downtime' ? ' ws-tl-dk-' + downtimeKind(row) : ''
  return 'ws-tl-seg ws-tl-c-' + row.category + kind
}

function Chips({ summary }) {
  return (
    <ul className="ws-tl-chips" aria-label="Summary">
      <li className="ws-tl-chip ws-tl-chip-run"><span>Running</span><strong className="tabular-nums">{summary.running}m</strong></li>
      <li className="ws-tl-chip ws-tl-chip-down"><span>Downtime</span><strong className="tabular-nums">{summary.downtime}m</strong></li>
      <li className="ws-tl-chip ws-tl-chip-idle">
        <span>Idle</span>
        <strong className="tabular-nums">{summary.idle}m</strong>
        {summary.unexplained > 0 && <em className="tabular-nums">{summary.unexplained}m unexplained</em>}
      </li>
      <li className="ws-tl-chip ws-tl-chip-avail" title="Planned time so far, less downtime and idle loss">
        <span>Availability</span>
        <strong className="tabular-nums">{summary.availability == null ? '—' : summary.availability + '%'}</strong>
      </li>
    </ul>
  )
}

function Tip({ tip, tipId }) {
  if (!tip) return null
  const side = tip.left < 22 ? ' ws-tl-tip-start' : tip.left > 78 ? ' ws-tl-tip-end' : ''
  return (
    <div id={tipId} role="tooltip" className={'ws-tl-tip' + side} style={{ left: tip.left + '%' }}>
      {tip.lines.map((line, index) => (
        index === 0
          ? <strong key={index} className="ws-tl-tip-title">{tip.swatch && <span className={'ws-tl-dot ' + tip.swatch} aria-hidden="true" />}{line}</strong>
          : <span key={index} className="ws-tl-tip-line">{line}</span>
      ))}
    </div>
  )
}

function segmentTip(row) {
  const name = row.reason?.name ? STATE_LABELS[row.state] + ': ' + row.reason.name : CATEGORY_LABELS[row.category]
  const lines = [name, row.clipStart + ' – ' + row.clipEnd + ' · ' + row.minutes + ' min']
  if (row.job?.job_number) {
    const product = row.job.product?.name || row.job.product?.code
    lines.push('Job ' + row.job.job_number + (product ? ' · ' + product : ''))
  }
  if (row.category === 'idle_unexplained') lines.push('Unexplained — select to declare a reason')
  if (row.category === 'idle_short') lines.push('Under the idle-gap threshold, not counted as loss')
  return { lines, swatch: segmentClass(row) }
}

// Width in px of the chart, so markers can be merged when their icons would touch.
function useWidth(ref) {
  const [width, setWidth] = useState(720)
  useEffect(() => {
    const node = ref.current
    if (!node) return undefined
    setWidth(node.getBoundingClientRect().width || 720)
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width || 720))
    observer.observe(node)
    return () => observer.disconnect()
  }, [ref])
  return width
}

function Lane({ lane, onGap }) {
  const chartRef = useRef(null)
  const width = useWidth(chartRef)
  const clusters = useMemo(() => markerClusters(lane.markers, (100 * 26) / width), [lane.markers, width])
  const [tip, setTip] = useState(null)
  const tipId = useId()
  const show = (left, built) => setTip({ left, ...built })
  const hide = () => setTip(null)
  const label = lane.name + ' ' + lane.startClock + '–' + lane.endClock
  return (
    <section
      className={'ws-tl-lane' + (lane.wholeDay ? ' ws-tl-lane-day' : '')}
      data-testid="ws-timeline-lane"
      aria-label={label}
      onKeyDown={(event) => { if (event.key === 'Escape') hide() }}
    >
      <header className="ws-tl-lane-head">
        <div className="ws-tl-lane-title">
          <strong>{lane.name}</strong>
          <span className="ws-tl-lane-time tabular-nums">{lane.startClock}–{lane.endClock}</span>
        </div>
        <Chips summary={lane.summary} />
      </header>
      <div className="ws-tl-chart" ref={chartRef}>
        {lane.bands.length > 0 && (
          <div className="ws-tl-bands">
            {lane.bands.map((band) => (
              <span key={band.id} className="ws-tl-band" style={{ left: band.left + '%', width: band.width + '%' }} title={band.name + ' ' + band.startClock + '–' + band.endClock}>
                <b>{band.name}</b> <i className="tabular-nums">{band.startClock}–{band.endClock}</i>
              </span>
            ))}
          </div>
        )}
        <div className="ws-tl-markers">
          {clusters.map((cluster) => {
            const first = cluster.items[0]
            const kind = markerKind(first.type)
            const lines = cluster.items.map(markerLine)
            return (
              <span
                key={cluster.id}
                role="img"
                tabIndex={0}
                aria-label={lines.join('; ')}
                aria-describedby={tip?.id === cluster.id ? tipId : undefined}
                className={'ws-tl-marker ws-tl-marker-' + kind}
                style={{ left: cluster.left + '%' }}
                onMouseEnter={() => show(cluster.left, { id: cluster.id, lines, swatch: null })}
                onMouseLeave={hide}
                onFocus={() => show(cluster.left, { id: cluster.id, lines, swatch: null })}
                onBlur={hide}
              >
                <MarkerIcon type={first.type} />
                {cluster.items.length > 1 && <sup className="tabular-nums">{cluster.items.length}</sup>}
              </span>
            )
          })}
        </div>
        <div className="ws-tl-track" role="group" aria-label={lane.name + ' timeline'}>
          {lane.ticks.map((tick) => (
            <span key={tick.left} className={'ws-tl-grid' + (tick.major ? ' ws-tl-grid-major' : '')} style={{ left: tick.left + '%' }} aria-hidden="true" />
          ))}
          {lane.segments.map((row) => {
            const focusable = !['future', 'off_shift', 'holiday'].includes(row.state)
            const props = {
              className: segmentClass(row),
              style: { left: row.left + '%', width: row.width + '%' },
              'data-category': row.category,
              onMouseEnter: () => show(row.left + row.width / 2, { id: row.key, ...segmentTip(row) }),
              onMouseLeave: hide,
              onFocus: () => show(row.left + row.width / 2, { id: row.key, ...segmentTip(row) }),
              onBlur: hide,
              'aria-describedby': tip?.id === row.key ? tipId : undefined,
            }
            if (row.category === 'idle_unexplained' && !row.declaration_id) {
              return (
                <button
                  key={row.key}
                  type="button"
                  {...props}
                  aria-label={describeSegment(row) + ', unexplained. Declare reason'}
                  onClick={() => onGap?.(row)}
                />
              )
            }
            return (
              <span
                key={row.key}
                {...props}
                role={focusable ? 'img' : undefined}
                tabIndex={focusable ? 0 : undefined}
                aria-label={focusable ? describeSegment(row) : undefined}
                aria-hidden={focusable ? undefined : true}
              />
            )
          })}
          {lane.now && (
            <span className="ws-tl-now" style={{ left: lane.now.left + '%' }} aria-hidden="true" />
          )}
        </div>
        <div className="ws-tl-axis" aria-hidden="true">
          {lane.ticks.filter((tick) => tick.major).map((tick) => (
            <span key={tick.left} style={{ left: tick.left + '%' }}>{tick.label}</span>
          ))}
        </div>
        {lane.now && (
          <div className="ws-tl-now-row" aria-hidden="true">
            <span className="ws-tl-now-pill tabular-nums" style={{ left: 'clamp(2.4rem, ' + lane.now.left + '%, calc(100% - 2.4rem))' }}>Now {lane.now.clock}</span>
          </div>
        )}
        <Tip tip={tip} tipId={tipId} />
      </div>
      {lane.bands.length > 0 && (
        <ul className="ws-tl-band-cards" aria-label="Shift summaries">
          {lane.bands.map((band) => (
            <li key={band.id} className="ws-tl-band-card">
              <div className="ws-tl-band-card-head"><strong>{band.name}</strong><span className="tabular-nums">{band.startClock}–{band.endClock}</span></div>
              <Chips summary={band.summary} />
            </li>
          ))}
        </ul>
      )}
      <details className="ws-tl-details">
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

function Legend({ lanes }) {
  const rows = legendFor(lanes)
  return (
    <ul className="ws-tl-legend" aria-label="Legend">
      {rows.map((row) => (
        <li key={row.key}>
          <span className={'ws-tl-swatch ' + (row.key.startsWith('downtime_') && row.key !== 'downtime_uncoded'
            ? 'ws-tl-c-downtime ws-tl-dk-' + row.key.slice(9)
            : 'ws-tl-c-' + row.key)} aria-hidden="true" />
          <span className="ws-tl-legend-name">{row.label}</span>
          <span className="ws-tl-legend-num tabular-nums">{row.minutes}m{row.percent == null ? '' : ' · ' + row.percent + '%'}</span>
        </li>
      ))}
    </ul>
  )
}

export default function ShiftTimeline({
  workstationId, initialDate = null, operatorOnly = true, day: dayProp = null, onDayChange = null,
}) {
  const [gap, setGap] = useState(null)
  const [ownDay, setOwnDay] = useState(initialDate)
  const controlled = typeof onDayChange === 'function'
  const day = controlled ? dayProp : ownDay
  const setDay = controlled ? onDayChange : setOwnDay
  const [shiftId, setShiftId] = useState('all')
  const [zoom, setZoom] = useState('shift')
  const timeline = useQuery({
    queryKey: ['workstation-analytics', 'timeline', workstationId, day],
    queryFn: ({ signal }) => api.workstationTimeline(workstationId, day, signal),
    enabled: Boolean(workstationId),
  })
  const body = timeline.data
  const shown = body?.date || day
  const shiftLanes = timelineLanes(body, 'shift')
  const lanes = timelineLanes(body, zoom)
  const visible = zoom === 'day' || shiftId === 'all' ? lanes : lanes.filter((lane) => lane.id === shiftId)
  const note = body && body.calendar_status !== 'ok' ? EMPTY_NOTE[body.calendar_status] || EMPTY_NOTE.missing : null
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
          <span className="tabular-nums ws-tl-date" data-testid="ws-timeline-date">{shown || 'Today'}</span>
          <Button size="sm" variant="outline-secondary" aria-label="Next day" disabled={!shown}
            onClick={() => { setDay(shiftDate(shown, 1)); setShiftId('all') }}>›</Button>
          <div className="ws-tl-zoom" role="group" aria-label="Zoom">
            <button type="button" aria-pressed={zoom === 'shift'} onClick={() => setZoom('shift')}>Shift</button>
            <button type="button" aria-pressed={zoom === 'day'} onClick={() => setZoom('day')}>Whole day</button>
          </div>
          {zoom === 'shift' && shiftLanes.length > 1 && (
            <select className="form-select form-select-sm" aria-label="Shift" value={shiftId}
              onChange={(event) => setShiftId(event.target.value)}>
              <option value="all">All shifts</option>
              {shiftLanes.map((lane) => <option key={lane.id} value={lane.id}>{lane.name}</option>)}
            </select>
          )}
        </div>
      </div>
      {timeline.isPending && <Loading label="Loading shift timeline" />}
      {timeline.error && <ErrorAlert error={timeline.error} onRetry={() => timeline.refetch()} />}
      {note && <p className="ws-empty">{note}</p>}
      {body && visible.length === 0 && <p className="ws-empty">Nothing to show for this day.</p>}
      {visible.map((lane) => <Lane key={lane.id + zoom} lane={lane} onGap={(row) => setGap(gapFor(body, row))} />)}
      <GapDialog gap={gap} workstationId={workstationId} operatorOnly={operatorOnly} onClose={() => setGap(null)} />
      {body && visible.length > 0 && <Legend lanes={visible} />}
    </section>
  )
}
