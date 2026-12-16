import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import ErrorAlert from '../ErrorAlert'
import Loading from '../Loading'
import StatusBadge from '../StatusBadge'
import ShiftTimeline from './ShiftTimeline'
import { factorPercent, factorTone, percentLabel } from '../../dashboard/metrics'
import { jobPlannedQuantity } from '../../lib/jobProgress'
import { statusLabel } from '../../operator/words'
import {
  downtimeRows,
  factorContext,
  percentText,
  qualityLossRows,
  shiftHourChart,
  shiftTimeBreakdown,
  timeBreakdown,
} from './workstationAnalyticsModel'
import './workstation-shell.css'

const FACTORS = [
  ['oee', 'OEE', 'ws-oee'],
  ['availability', 'Availability', 'ws-availability'],
  ['performance', 'Performance', 'ws-performance'],
  ['quality', 'Quality', 'ws-quality'],
]

function statusTone(job) {
  const label = statusLabel(job)
  if (label === 'Running' || label === 'Completed') return 'good'
  if (label === 'Downtime in progress') return 'error'
  if (label === 'Suspended' || label === 'Completed short') return 'warning'
  if (label === 'In progress' || label === 'Completed over plan') return 'info'
  return 'idle'
}

function Gauge({ percent, tone }) {
  const size = 68
  const stroke = 6.5
  const radius = (size - stroke) / 2
  const center = size / 2
  const circumference = 2 * Math.PI * radius
  const available = percent != null && !Number.isNaN(percent)
  const clamped = available ? Math.max(0, Math.min(100, percent)) : 0
  const length = available ? (clamped / 100) * circumference : 0
  return (
    <svg
      className={`ws-gauge is-${tone}`}
      width="68"
      height="68"
      viewBox={`0 0 ${size} ${size}`}
      aria-hidden="true"
      focusable="false"
    >
      <circle
        className="ws-gauge-track"
        cx={center}
        cy={center}
        r={radius}
        fill="none"
        strokeWidth={stroke}
      />
      {length > 0 && (
        <circle
          className="ws-gauge-value"
          cx={center}
          cy={center}
          r={radius}
          fill="none"
          strokeWidth={stroke}
          strokeLinecap={clamped >= 99.5 ? 'butt' : 'round'}
          strokeDasharray={`${length} ${Math.max(0, circumference - length)}`}
          transform={`rotate(-90 ${center} ${center})`}
        />
      )}
    </svg>
  )
}

function CumulativeSpark({ rows }) {
  if (rows.length < 2) return null
  const width = 88
  const height = 22
  const points = rows.map((row, index) => {
    const x = (index / (rows.length - 1)) * width
    const y = height - 1 - (row.cumulative * (height - 2))
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
  return (
    <svg className="ws-cum-spark" viewBox={`0 0 ${width} ${height}`} width="88" height="22" aria-hidden="true" focusable="false">
      <polyline points={points} />
    </svg>
  )
}

function ParetoList({ title, testId, rows, empty, tone }) {
  const valueOf = (row) => (tone === 'scrap' || tone === 'rework' ? row.quantity : row.seconds)
  const peak = rows.reduce((highest, row) => Math.max(highest, valueOf(row)), 0) || 1
  return (
    <section className={`ws-bars ws-bars-${tone}`} data-testid={testId} aria-labelledby={`${testId}-title`}>
      <div className="ws-bars-head">
        <h3 id={`${testId}-title`}>{title}</h3>
        <CumulativeSpark rows={rows} />
      </div>
      {rows.length === 0 ? <p className="ws-empty">{empty}</p> : (
        <>
          <p className="visually-hidden">Sorted with the largest first. Each badge is the cumulative percent.</p>
          <ul className="ws-bar-list">
            {rows.map((row) => (
              <li key={row.key}>
                <span className="ws-bar-label">{row.name}</span>
                <span className="ws-bar-track" aria-hidden="true">
                  <span
                    className={`ws-bar-fill is-${tone}`}
                    style={{ width: `${Math.max(valueOf(row) > 0 ? 4 : 0, (valueOf(row) / peak) * 100)}%` }}
                  />
                </span>
                <span className="ws-bar-value tabular-nums">{row.caption}</span>
                <span className="ws-bar-share tabular-nums">{percentText(row.share)}</span>
                <span className="ws-bar-cum tabular-nums">{percentText(row.cumulative)} cum</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function TimeBreakdown({ split }) {
  if (!split) return null
  return (
    <section className="ws-split" data-testid="ws-time-split" aria-labelledby="ws-time-split-title">
      <div className="ws-split-head">
        <h3 id="ws-time-split-title">Time breakdown</h3>
        <p>
          <span className="ws-split-scope">{split.label}.</span>
          {' '}
          {split.label === 'Today'
            ? 'Running and verified downtime inside planned production.'
            : 'Running and verified downtime inside planned production for the current shift.'}
        </p>
      </div>
      <div className="ws-split-track" aria-hidden="true">
        <span className="ws-split-run" style={{ width: `${split.runningWidth}%` }} />
        <span className="ws-split-down" style={{ width: `${split.downtimeWidth}%` }} />
      </div>
      <ul className="ws-split-legend">
        <li><span className="ws-swatch ws-swatch-run" aria-hidden="true" />Running <strong className="tabular-nums">{split.running}m</strong> ({percentText(split.runningShare)})</li>
        <li><span className="ws-swatch ws-swatch-down" aria-hidden="true" />Downtime <strong className="tabular-nums">{split.downtime}m</strong> ({percentText(split.downtimeShare)})</li>
        <li>Planned <strong className="tabular-nums">{split.planned}m</strong></li>
      </ul>
    </section>
  )
}

function hourRows(point, minutes) {
  if (!minutes) {
    const fill = Math.max(0, Math.min(100, point.oeeHeight || 0))
    return `${100 - fill}% ${fill}%`
  }
  const downtime = Math.max(0, point.downtimeHeight || 0)
  const running = Math.max(0, point.runningHeight || 0)
  const gap = Math.max(0, 100 - downtime - running)
  return `${gap}% ${downtime}% ${running}%`
}

function HourChart({ chart }) {
  if (!chart) return null
  const minutes = chart.mode === 'minutes'
  return (
    <section className="ws-hours" data-testid="ws-shift-hours" aria-labelledby="ws-shift-hours-title">
      <div className="ws-split-head">
        <h3 id="ws-shift-hours-title">Shift hour by hour</h3>
        <p>{minutes
          ? 'Running and downtime minutes in each hour of the current shift.'
          : 'OEE for each hour of the current shift. A missing factor is left out, not drawn as 0%.'}</p>
      </div>
      {minutes && (
        <ul className="ws-legend" aria-hidden="true">
          <li><span className="ws-swatch ws-swatch-run" />Running</li>
          <li><span className="ws-swatch ws-swatch-down" />Downtime</li>
        </ul>
      )}
      <ol className="ws-hours-track">
        {chart.points.map((point) => {
          const detail = minutes
            ? `${point.label}: ${point.running} minutes running, ${point.downtime} minutes downtime`
            : `${point.label}: ${percentLabel(point.oee)}`
          return (
            <li key={point.key}>
              <span className="visually-hidden">{detail}</span>
              <span
                className="ws-hour-stack"
                style={{ gridTemplateRows: hourRows(point, minutes) }}
                aria-hidden="true"
              >
                <span className="ws-hour-gap" />
                {minutes ? <span className="ws-hour-down" /> : null}
                <span className={minutes ? 'ws-hour-run' : 'ws-hour-oee'} />
              </span>
              <span className="ws-hour-label tabular-nums">{point.label}</span>
              <span className="ws-hour-meta tabular-nums" aria-hidden="true">
                {minutes ? `${point.running}m` : percentLabel(point.oee)}
                {minutes && point.downtime > 0 ? ` +${point.downtime}m` : ''}
              </span>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

function recentNumber(value) {
  return Number.isInteger(value) ? value : '—'
}

export default function WorkstationAnalytics({
  workstationId, stationName, stationCode, canReview = false, jobId = null,
}) {
  // The page's single date control. It is the shift timeline's day navigator, so
  // the day lives here and both the timeline and the job list read it.
  const [day, setDay] = useState(null)
  const overview = useQuery({
    queryKey: ['workstation-analytics', workstationId],
    queryFn: ({ signal }) => api.dashboardOverview({ period: 'today' }, signal),
    enabled: Boolean(workstationId),
  })
  const shift = useQuery({
    queryKey: ['workstation-analytics', 'shift-hours', workstationId, jobId],
    queryFn: ({ signal }) => api.operatorPanel(jobId, workstationId, 'shift', signal),
    enabled: Boolean(workstationId) && Boolean(jobId),
  })
  // An empty date asks for the site's today, which is the day the page opens on.
  const dayRow = useQuery({
    queryKey: ['workstation-analytics', 'day-jobs', workstationId, day],
    queryFn: ({ signal }) => api.workstationDayJobs(workstationId, day, signal),
    enabled: Boolean(workstationId),
  })
  // The loss cards follow the page's date control, so they use the day window the
  // timeline and the job list use: the site-local day, widened to cover a shift
  // that started the day before. Without a window the summaries return every
  // pause and scrap the workstation ever recorded.
  const dayWindow = dayRow.data?.window || null
  const lossWindow = dayWindow?.start && dayWindow?.end
    ? { date_from: dayWindow.start, date_to: dayWindow.end }
    : null
  const lossFrom = lossWindow?.date_from || null
  const lossTo = lossWindow?.date_to || null
  const downtime = useQuery({
    queryKey: ['workstation-analytics', 'downtime', workstationId, lossFrom, lossTo],
    queryFn: ({ signal }) => api.interruptionSummary(
      { workstation: workstationId, ...lossWindow }, signal,
    ),
    enabled: Boolean(workstationId) && Boolean(lossWindow),
  })
  const scrap = useQuery({
    queryKey: ['workstation-analytics', 'scrap', workstationId, lossFrom, lossTo],
    queryFn: ({ signal }) => api.qualitySummary(
      { workstation: workstationId, ...lossWindow }, signal,
    ),
    enabled: Boolean(workstationId) && Boolean(canReview) && Boolean(lossWindow),
  })

  const station = (overview.data?.workstations || []).find((row) => row.id === workstationId)
  const reasons = downtime.error ? [] : downtimeRows(downtime.data?.by_reason)
  const losses = scrap.isError ? { scrap: [], rework: [] } : qualityLossRows(scrap.data)
  const todaySplit = timeBreakdown(station?.availability, 'Today')
  const split = todaySplit || (!shift.isError ? shiftTimeBreakdown(shift.data?.bars) : null)
  const hours = shift.isError ? null : shiftHourChart(shift.data?.hourly)
  const dayJobs = dayRow.data?.jobs || []
  const dayShown = dayRow.data?.date || day || ''

  return (
    <div className="ws-analytics" data-testid="workstation-analytics">
      <header className="ws-analytics-head">
        <div>
          <p className="op-kicker">Today</p>
          <h2>Workstation analytics</h2>
          <p className="ws-analytics-station">{stationName} ({stationCode})</p>
        </div>
        <Link className="btn btn-outline-secondary ws-history-link" to="/operator/history">
          Full history
        </Link>
      </header>
      {overview.isPending && <Loading label="Loading workstation analytics" />}
      {overview.error && <ErrorAlert error={overview.error} onRetry={() => overview.refetch()} />}
      <div className="ws-kpi" data-testid="ws-kpi">
        {FACTORS.map(([key, label, testId]) => {
          const factor = station?.[key]
          const percent = factorPercent(factor)
          const tone = factorTone(percent)
          const note = factorContext(key, factor)
          return (
            <article key={key} className={`ws-kpi-cell is-${tone}`} data-testid={testId}>
              <Gauge percent={percent} tone={tone} />
              <div className="ws-kpi-copy">
                <span>{label}</span>
                <strong className="tabular-nums">{percentLabel(percent)}</strong>
                {note ? <p className="ws-kpi-note">{note}</p> : null}
              </div>
            </article>
          )
        })}
      </div>
      <TimeBreakdown split={split} />
      <ShiftTimeline
        workstationId={workstationId}
        operatorOnly={!canReview}
        day={day}
        onDayChange={setDay}
      />
      <HourChart chart={hours} />
      <div className="ws-analytics-grid">
        <ParetoList
          title="Downtime by reason"
          testId="ws-downtime"
          rows={reasons}
          tone="downtime"
          empty={downtime.error ? 'Downtime reasons are not available.' : 'No downtime recorded on this day.'}
        />
        <ParetoList
          title="Scrap by reason"
          testId="ws-scrap"
          rows={losses.scrap}
          tone="scrap"
          empty={canReview ? 'No scrap recorded for this workstation on this day.' : 'Open a job to code scrap on the live cockpit.'}
        />
        {losses.rework.length > 0 && (
          <ParetoList
            title="Rework by reason"
            testId="ws-rework"
            rows={losses.rework}
            tone="rework"
            empty=""
          />
        )}
        <section className="ws-jobs" aria-labelledby="ws-day-jobs">
          <h3 id="ws-day-jobs">Jobs on this day</h3>
          <p className="ws-jobs-note">
            Jobs that ran on this day, or were on this workstation&apos;s schedule for it.
            Follow the day control in the shift timeline to see another day.
          </p>
          <div className="ws-jobs-scroll">
            <table>
              <caption className="visually-hidden">
                {dayShown ? `Jobs on ${dayShown}` : 'Jobs on this day'}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Status</th>
                  <th scope="col">Operation</th>
                  <th scope="col" className="ws-num">Planned</th>
                  <th scope="col" className="ws-num">Processed</th>
                </tr>
              </thead>
              <tbody>
                {dayRow.isPending && (
                  <tr><td colSpan={5}>Loading jobs for this day.</td></tr>
                )}
                {dayRow.error && (
                  <tr><td colSpan={5}><ErrorAlert error={dayRow.error} onRetry={() => dayRow.refetch()} /></td></tr>
                )}
                {!dayRow.isPending && !dayRow.error && dayJobs.length === 0 && (
                  <tr><td colSpan={5}>No jobs ran or were scheduled on this day.</td></tr>
                )}
                {dayJobs.map((job) => (
                  <tr key={job.id}>
                    <td className="ss-mono">{job.job_number}</td>
                    <td><StatusBadge tone={statusTone(job)}>{statusLabel(job)}</StatusBadge></td>
                    <td>{job.operation_name || '—'}</td>
                    <td className="ws-num tabular-nums">{recentNumber(jobPlannedQuantity(job))}</td>
                    <td className="ws-num tabular-nums">{recentNumber(job.processed_total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  )
}
