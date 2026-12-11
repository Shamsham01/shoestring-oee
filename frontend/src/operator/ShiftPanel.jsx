import { useEffect, useId, useRef, useState } from 'react'
import { Button } from 'react-bootstrap'
import ErrorAlert from '../components/ErrorAlert'

const SUGGESTION = {
  missing: 'This workstation has no shift calendar. A shift was not chosen.',
  conflict: 'The shift calendar is in conflict. No shift was chosen.',
  none: 'No shift is scheduled at this time. A shift was not chosen.',
}

export function openIntervalFor(coverage, username, jobId) {
  const rows = (coverage?.intervals || []).filter(
    (row) => row.operator?.username === username && !row.ended_at,
  )
  return rows.find((row) => row.job?.id === jobId)
    || rows.find((row) => !row.job)
    || rows[0]
    || null
}

function suggestionText(suggestion) {
  if (!suggestion) return ''
  if (suggestion.status === 'ok' && suggestion.shift?.name) {
    return `Suggested shift: ${suggestion.shift.name}.`
  }
  return SUGGESTION[suggestion.status] || 'No shift was chosen.'
}

export default function ShiftPanel({
  username,
  suggestion,
  suggestionLoading,
  suggestionError,
  coverage,
  coverageLoading,
  coverageError,
  busy,
  notice,
  error,
  onStart,
  onHandover,
  onRetrySuggestion,
  onRetryCoverage,
}) {
  const titleId = useId()
  const dialogRef = useRef(null)
  const [confirming, setConfirming] = useState(false)
  const mine = openIntervalFor(coverage, username)
  const onShift = Boolean(mine)
  const shiftName = mine?.scheduled_shift?.name || ''
  const checkingShift = !onShift && (
    (suggestionLoading && !suggestion && !suggestionError)
    || (coverageLoading && coverage === undefined && !coverageError)
  )
  const canStart = !checkingShift && !onShift && suggestion?.status === 'ok' && Boolean(suggestion.shift?.id)
  const uncertain = uniqueIntervals(coverage?.uncertain_intervals)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return undefined
    if (confirming && !dialog.open) dialog.showModal()
    else if (!confirming && dialog.open) dialog.close()
    return undefined
  }, [confirming])

  return (
    <section className="op-panel op-shift" aria-labelledby={titleId}>
      <h2 id={titleId}>Shift</h2>
      {suggestionError && <ErrorAlert error={suggestionError} onRetry={onRetrySuggestion} />}
      {coverageError && <ErrorAlert error={coverageError} onRetry={onRetryCoverage} />}
      {checkingShift && <p className="op-shift-note">Checking the shift calendar.</p>}
      {onShift && (
        <p className="op-shift-status" role="status">
          On shift: {shiftName || 'confirmed'}.
          {mine.job?.job_number ? ` Joined ${mine.job.job_number}.` : ' Not joined to a job yet.'}
        </p>
      )}
      {!checkingShift && !onShift && suggestion && (
        <p className="op-shift-status" role="status">{suggestionText(suggestion)}</p>
      )}
      {!onShift && canStart && (
        <p className="op-shift-note">Signing in does not start this shift.</p>
      )}
      {!checkingShift && !onShift && suggestion && suggestion.status !== 'ok' && (
        <p className="op-shift-note">Start my shift stays unavailable until the calendar names one shift.</p>
      )}
      {canStart && (
        <Button type="button" variant="primary" className="op-shift-start" onClick={onStart} disabled={busy}>
          Start my shift
        </Button>
      )}
      {onShift && (
        <Button
          type="button"
          variant="outline-primary"
          className="op-shift-end"
          onClick={() => setConfirming(true)}
          disabled={busy}
        >
          End my shift / Handover
        </Button>
      )}
      {coverage?.unattended && (
        <p className="op-unattended" role="status">
          Unattended production.
          {' '}
          {coverage.job?.job_number ? `${coverage.job.job_number} is running` : 'A job is running'}
          {' '}
          and no operator has joined it.
        </p>
      )}
      {uncertain.map((row) => (
        <p key={row.id} className="op-reconcile" role="status">
          Needs reconciliation.
          {row.scheduled_shift?.name ? ` ${row.scheduled_shift.name}.` : ''}
          {' '}
          This period was not filled in.
        </p>
      ))}
      {notice && <p className="op-shift-note" role="status">{notice}</p>}
      {error && <p className="op-shift-error" role="alert">{error}</p>}
      <dialog ref={dialogRef} className="op-dialog" aria-labelledby="handover-title" onClose={() => setConfirming(false)}>
        <h2 id="handover-title">End my shift / Handover</h2>
        <p>
          The job stays open for the next operator. They join the same job.
          This is not downtime. Signing out does not end the shift.
        </p>
        <div className="op-dialog-actions">
          <Button type="button" variant="outline-secondary" onClick={() => setConfirming(false)} disabled={busy}>
            Keep working
          </Button>
          <Button
            type="button"
            variant="primary"
            onClick={() => {
              setConfirming(false)
              onHandover()
            }}
            disabled={busy}
          >
            End my shift
          </Button>
        </div>
      </dialog>
    </section>
  )
}

function uniqueIntervals(rows) {
  const seen = new Set()
  const kept = []
  for (const row of rows || []) {
    if (!row?.id || seen.has(row.id)) continue
    if (row.reconciliation && row.reconciliation !== 'needs_reconciliation') continue
    seen.add(row.id)
    kept.push(row)
  }
  return kept
}
