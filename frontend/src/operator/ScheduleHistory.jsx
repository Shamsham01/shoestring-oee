import { Button } from 'react-bootstrap'
import StatusBadge from '../components/StatusBadge'
import { IconCheck } from '../components/icons'
import { statusLabel } from './words'

function finishedWhen(job) {
  if (!job?.completed_at) return ''
  const when = new Date(job.completed_at)
  if (Number.isNaN(when.getTime())) return ''
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  }).format(when)
}

export default function ScheduleHistory({ entries, busy, onOpen, showEmpty = false }) {
  const rows = entries || []
  if (!rows.length) {
    if (!showEmpty) return null
    return (
      <section className="op-schedule-history" aria-labelledby="schedule-history-heading">
        <h2 id="schedule-history-heading">History</h2>
        <div className="op-empty">
          <span className="op-empty-icon" aria-hidden="true"><IconCheck /></span>
          <p className="op-empty-title">No finished jobs today</p>
          <p className="op-empty-text">
            Jobs you finish from your schedule will appear here so you can review them.
          </p>
        </div>
      </section>
    )
  }
  return (
    <section className="op-schedule-history" aria-labelledby="schedule-history-heading">
      <h2 id="schedule-history-heading">History</h2>
      <p className="op-scan-note">
        Finished jobs from your schedule today. Open one to review output, scrap, and events.
      </p>
      <ol className="op-schedule-list" role="list">
        {rows.map((entry) => {
          const job = entry.job
          const number = job.job_number
          return (
            <li key={entry.id} className="op-schedule-row is-done">
              <p className="op-schedule-title">
                <span className="ss-mono">{number}</span>
                {' '}
                <StatusBadge tone="good">{statusLabel(job)}</StatusBadge>
              </p>
              <p className="op-scan-note">
                {job.product_name} · {job.operation_name}
                {finishedWhen(job) ? ` · Finished ${finishedWhen(job)}` : ''}
              </p>
              <p className="op-schedule-stats">
                Planned {job.planned_quantity} · Processed {job.processed_total}
              </p>
              <div className="op-schedule-actions">
                <Button type="button" variant="outline-primary" disabled={busy} onClick={() => onOpen(entry)}>
                  View <span className="visually-hidden">{number}</span>
                </Button>
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}