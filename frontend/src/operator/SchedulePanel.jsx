import { Button } from 'react-bootstrap'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import { statusLabel } from './words'

function scheduleDate(iso) {
  if (!iso) return ''
  const [year, month, day] = iso.split('-').map(Number)
  if (!year || !month || !day) return iso
  return new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  }).format(new Date(Date.UTC(year, month - 1, day)))
}

export function scheduleWhen(schedule) {
  const date = scheduleDate(schedule?.local_date)
  if (schedule?.period === 'shift' && schedule.shift?.name) {
    return `${schedule.shift.name} · ${date}`
  }
  return date ? `Today · ${date}` : 'Today'
}

export function nextRunnable(entries, station) {
  const session = station?.current_session
  const runningId = session && (session.state === 'ACTIVE' || session.state === 'PAUSED')
    ? session.job
    : null
  return (entries || []).find((entry) => (
    !entry.done && entry.job?.status !== 'COMPLETED' && entry.job?.id !== runningId
  )) || null
}

function ScheduleRow({ entry, index, count, busy, onOpen, onMove, onRemove }) {
  const number = entry.job.job_number
  return (
    <li className="op-schedule-row">
      <p className="op-schedule-title">
        <span className="ss-mono">{number}</span>
        {' '}
        <span>{entry.job.product_name}</span>
      </p>
      <p className="op-scan-note">{statusLabel(entry.job)} · {entry.job.operation_name}</p>
      <div className="op-schedule-actions">
        <Button type="button" variant="primary" disabled={busy} onClick={() => onOpen(entry)}>
          Open <span className="visually-hidden">{number}</span>
        </Button>
        <Button
          type="button"
          variant="outline-secondary"
          disabled={busy || index === 0}
          onClick={() => onMove(entry, -1)}
        >
          Move up <span className="visually-hidden">{number}</span>
        </Button>
        <Button
          type="button"
          variant="outline-secondary"
          disabled={busy || index === count - 1}
          onClick={() => onMove(entry, 1)}
        >
          Move down <span className="visually-hidden">{number}</span>
        </Button>
        <Button type="button" variant="outline-secondary" disabled={busy} onClick={() => onRemove(entry)}>
          Remove <span className="visually-hidden">{number} from my schedule</span>
        </Button>
      </div>
    </li>
  )
}

export default function SchedulePanel({
  schedule, loading, error, onRetry, busy, station,
  onOpen, onStartNext, onMove, onRemove,
}) {
  const entries = schedule?.entries || []
  const open = entries.filter((entry) => !entry.done && entry.job?.status !== 'COMPLETED')
  const done = entries.filter((entry) => entry.done || entry.job?.status === 'COMPLETED')
  const next = nextRunnable(entries, station)

  return (
    <section className="op-panel op-schedule" aria-labelledby="schedule-heading">
      <h2 id="schedule-heading">My schedule</h2>
      <p className="op-scan-lead">{scheduleWhen(schedule)}</p>
      <p className="op-scan-note">
        Your order for this workstation. Adding a job does not start it.
        Nothing changes until you open a job or start the next one.
      </p>
      {loading && <Loading label="Loading your schedule" />}
      {error && <ErrorAlert error={error} onRetry={onRetry} />}
      {!loading && !error && entries.length === 0 && <p>No jobs on this list yet.</p>}
      {!loading && !error && next && (
        <Button
          type="button"
          variant="success"
          className="op-schedule-next"
          disabled={busy}
          onClick={() => onStartNext(next)}
        >
          Start next {next.job.job_number}
        </Button>
      )}
      {!loading && !error && open.length > 0 && (
        <ol className="op-schedule-list" role="list">
          {open.map((entry, index) => (
            <ScheduleRow
              key={entry.id}
              entry={entry}
              index={index}
              count={open.length}
              busy={busy}
              onOpen={onOpen}
              onMove={onMove}
              onRemove={onRemove}
            />
          ))}
        </ol>
      )}
      {!loading && !error && done.length > 0 && (
        <>
          <h3>Done</h3>
          <ol className="op-schedule-list" role="list">
            {done.map((entry) => (
              <li key={entry.id} className="op-schedule-row is-done">
                <p className="op-schedule-title">
                  <span className="ss-mono">{entry.job.job_number}</span>
                  {' '}
                  <StatusBadge tone="good">Done</StatusBadge>
                </p>
                <p className="op-scan-note">{entry.job.product_name}</p>
                <div className="op-schedule-actions">
                  <Button
                    type="button"
                    variant="outline-secondary"
                    disabled={busy}
                    onClick={() => onRemove(entry)}
                  >
                    Remove <span className="visually-hidden">{entry.job.job_number} from my schedule</span>
                  </Button>
                </div>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  )
}
