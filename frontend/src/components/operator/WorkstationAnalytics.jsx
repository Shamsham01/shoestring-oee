import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, pageRows } from '../../api/client'
import ErrorAlert from '../ErrorAlert'
import Loading from '../Loading'
import { factorPercent, percentLabel } from '../../dashboard/metrics'
import { statusLabel } from '../../operator/words'
import './workstation-shell.css'

const FACTORS = [
  ['oee', 'OEE', 'ws-oee'],
  ['availability', 'Availability', 'ws-availability'],
  ['performance', 'Performance', 'ws-performance'],
  ['quality', 'Quality', 'ws-quality'],
]

function minutes(seconds) {
  const value = Number(seconds) || 0
  return Math.max(0, Math.round(value / 60))
}

function BarList({ title, testId, rows, empty }) {
  const max = rows.reduce((peak, row) => Math.max(peak, row.value), 0) || 1
  return (
    <section className="ws-bars" data-testid={testId} aria-labelledby={`${testId}-title`}>
      <h3 id={`${testId}-title`}>{title}</h3>
      {rows.length === 0 ? <p className="ws-empty">{empty}</p> : (
        <ul className="ws-bar-list">
          {rows.map((row) => (
            <li key={row.key}>
              <span className="ws-bar-label">{row.name}</span>
              <span className="ws-bar-track" aria-hidden="true">
                <span className="ws-bar-fill" style={{ width: `${Math.max(4, (row.value / max) * 100)}%` }} />
              </span>
              <span className="ws-bar-value tabular-nums">{row.caption}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default function WorkstationAnalytics({
  workstationId, stationName, stationCode, jobs = [], canReview = false,
}) {
  const overview = useQuery({
    queryKey: ['workstation-analytics', workstationId],
    queryFn: ({ signal }) => api.dashboardOverview({ period: 'today' }, signal),
    enabled: Boolean(workstationId),
  })
  const downtime = useQuery({
    queryKey: ['workstation-analytics', 'downtime', workstationId],
    queryFn: ({ signal }) => api.interruptionSummary({ workstation: workstationId }, signal),
    enabled: Boolean(workstationId),
  })
  const scrap = useQuery({
    queryKey: ['workstation-analytics', 'scrap', workstationId],
    queryFn: ({ signal }) => api.qualitySummary({ workstation: workstationId }, signal),
    enabled: Boolean(workstationId) && canReview,
  })

  const station = (overview.data?.workstations || []).find((row) => row.id === workstationId)
  const downtimeRows = (downtime.data?.by_reason || []).map((row) => ({
    key: row.id || row.code || row.name,
    name: row.name || 'Uncoded',
    value: minutes(row.seconds),
    caption: `${minutes(row.seconds)}m (${row.count})`,
  })).filter((row) => row.value > 0 || row.caption)
  const scrapSource = scrap.data?.by_reason || pageRows(scrap.data)
  const scrapRows = (Array.isArray(scrapSource) ? scrapSource : []).map((row) => ({
    key: `${row.reason || row.code || row.name}-${row.disposition || ''}`,
    name: row.name || 'No reason',
    value: Number(row.quantity) || 0,
    caption: `${row.quantity}`,
  })).filter((row) => row.value > 0)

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
          const percent = factorPercent(station?.[key])
          return (
            <article key={key} className="ws-kpi-cell" data-testid={testId}>
              <span>{label}</span>
              <strong className="tabular-nums">{percentLabel(percent)}</strong>
            </article>
          )
        })}
      </div>
      <div className="ws-analytics-grid">
        <BarList
          title="Downtime by reason"
          testId="ws-downtime"
          rows={downtime.error ? [] : downtimeRows}
          empty={downtime.error ? 'Downtime reasons are not available.' : 'No downtime recorded today.'}
        />
        <BarList
          title="Scrap by reason"
          testId="ws-scrap"
          rows={scrapRows}
          empty={canReview ? 'No scrap recorded for this workstation.' : 'Open a job to code scrap on the live cockpit.'}
        />
        <section className="ws-jobs" aria-labelledby="ws-recent-jobs">
          <h3 id="ws-recent-jobs">Recent jobs</h3>
          <div className="ws-jobs-scroll">
            <table>
              <caption className="visually-hidden">Recent jobs at this workstation</caption>
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Status</th>
                  <th scope="col">Operation</th>
                </tr>
              </thead>
              <tbody>
                {jobs.length === 0 && (
                  <tr><td colSpan={3}>No recent jobs for this workstation.</td></tr>
                )}
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <td className="ss-mono">{job.job_number}</td>
                    <td>{statusLabel(job)}</td>
                    <td>{job.operation_name}</td>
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
