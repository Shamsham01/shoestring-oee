import { coverageJobLabel, coverageJobReference, itemIdentity } from './jobIdentity'
import { useEffect, useId, useRef, useState } from 'react'
import { Button, Form } from 'react-bootstrap'
import ErrorAlert from '../components/ErrorAlert'
import { formatWhen } from './words'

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
  if (suggestion.status === 'none' && suggestion.planned_without_shift) {
    return 'Overtime is planned now but no shift is attached to it. A shift was not chosen.'
  }
  if (suggestion.status === 'ok' && suggestion.shift?.name) {
    return `Suggested: ${suggestion.shift.name}.`
  }
  return SUGGESTION[suggestion.status] || 'No shift was chosen.'
}

export default function ShiftPanel({
  displayName,
  username,
  canReconcile,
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
  onReconcile,
  onRetrySuggestion,
  onRetryCoverage,
  compact = false,
  suppressUnattended = false,
}) {
  const titleId = useId()
  const dialogRef = useRef(null)
  const reconcileDialogRef = useRef(null)
  const [confirming, setConfirming] = useState(false)
  const [reconciling, setReconciling] = useState(null)
  const [reconcileEndLocal, setReconcileEndLocal] = useState('')
  const [reconcileError, setReconcileError] = useState('')
  const mine = openIntervalFor(coverage, username)
  const onShift = Boolean(mine)
  const shiftName = mine?.scheduled_shift?.name || ''
  const shiftOperator = mine?.operator?.display_name || displayName || ''
  const checkingShift = !onShift && (
    (suggestionLoading && !suggestion && !suggestionError)
    || (coverageLoading && coverage === undefined && !coverageError)
  )
  const canStart = !checkingShift && !onShift && suggestion?.status === 'ok' && Boolean(suggestion.shift?.id)
  const uncertain = uniqueIntervals(coverage?.uncertain_intervals)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!confirming || !dialog || dialog.open) return undefined
    dialog.showModal()
    return undefined
  }, [confirming])

  useEffect(() => {
    const dialog = reconcileDialogRef.current
    if (!reconciling || !dialog || dialog.open) return undefined
    dialog.showModal()
    return undefined
  }, [reconciling])

  function openReconcile(row) {
    const iso = row.ended_at || row.suggested_end_at
    setReconcileEndLocal(isoToDatetimeLocal(iso))
    setReconcileError('')
    setReconciling(row)
  }

  function closeReconcile() {
    reconcileDialogRef.current?.close()
    setReconciling(null)
    setReconcileError('')
  }

  async function submitReconcile() {
    if (!reconciling || !onReconcile) return
    const endedAt = datetimeLocalToIso(reconcileEndLocal)
    if (!endedAt) {
      setReconcileError('Choose an end time.')
      return
    }
    setReconcileError('')
    try {
      await onReconcile({ interval_id: reconciling.id, ended_at: endedAt })
      closeReconcile()
    } catch (err) {
      setReconcileError(err.message || 'The interval was not reconciled.')
    }
  }

  const dialogBlocks = (
    <>
      {confirming && (
        <dialog ref={dialogRef} className="op-dialog" aria-labelledby="handover-title" onClose={() => setConfirming(false)}>
          <h2 id="handover-title">End my shift / Handover</h2>
          <p>
            The job stays open for the next operator. They join the same job.
            This is not downtime. Signing out does not end the shift.
          </p>
          <div className="op-dialog-actions">
            <Button type="button" variant="outline-secondary" onClick={() => dialogRef.current?.close()} disabled={busy}>
              Keep working
            </Button>
            <Button
              type="button"
              variant="primary"
              onClick={() => {
                dialogRef.current?.close()
                onHandover()
              }}
              disabled={busy}
            >
              End my shift
            </Button>
          </div>
        </dialog>
      )}
      {reconciling && (
        <dialog
          ref={reconcileDialogRef}
          className="op-dialog"
          aria-labelledby="reconcile-title"
          onClose={() => {
            setReconciling(null)
            setReconcileError('')
          }}
        >
          <h2 id="reconcile-title">Reconcile participation</h2>
          <p>
            <strong>{reconciling.operator?.display_name || reconciling.operator?.username}</strong>
            {' · '}
            {reconciling.scheduled_shift?.name || 'Shift'}
            {' · '}
            Started {formatWhen(reconciling.started_at)}
          </p>
          <Form.Group controlId="reconcile-ended-at" className="mb-3">
            <Form.Label>End time</Form.Label>
            <Form.Control
              type="datetime-local"
              value={reconcileEndLocal}
              onChange={(event) => setReconcileEndLocal(event.target.value)}
              disabled={busy}
            />
          </Form.Group>
          {reconcileError && <p className="op-shift-error" role="alert">{reconcileError}</p>}
          <div className="op-dialog-actions">
            <Button type="button" variant="outline-secondary" onClick={closeReconcile} disabled={busy}>
              Cancel
            </Button>
            <Button type="button" variant="primary" onClick={submitReconcile} disabled={busy}>
              Confirm &amp; clear
            </Button>
          </div>
        </dialog>
      )}
    </>
  )

  if (compact) {
    const needsReconcile = uncertain.length > 0
    const shiftLabel = onShift ? (shiftName || 'On shift') : (canStart ? 'Start shift' : 'Shift')
    return (
      <div className="op-shift-pill" data-testid="shift-command-pill">
        {suggestionError && <ErrorAlert error={suggestionError} onRetry={onRetrySuggestion} />}
        {coverageError && <ErrorAlert error={coverageError} onRetry={onRetryCoverage} />}
        {canStart && (
          <Button type="button" variant="outline-primary" size="sm" className="op-cockpit-pill" onClick={onStart} disabled={busy}>
            {shiftLabel}
          </Button>
        )}
        {onShift && (
          <Button
            type="button"
            variant="outline-primary"
            size="sm"
            className="op-cockpit-pill"
            onClick={() => setConfirming(true)}
            disabled={busy}
          >
            End shift / Handover
          </Button>
        )}
        {!canStart && !onShift && !checkingShift && (
          <span className="op-cockpit-pill op-cockpit-pill-muted" role="status">{shiftLabel}</span>
        )}
        {needsReconcile && canReconcile && (
          <Button
            type="button"
            variant="outline-warning"
            size="sm"
            className="op-cockpit-pill op-cockpit-pill-warn"
            onClick={() => openReconcile(uncertain[0])}
            disabled={busy}
            data-testid="shift-reconcile-pill"
          >
            Reconcile
          </Button>
        )}
        {dialogBlocks}
      </div>
    )
  }

  const showUnattended = Boolean(
    coverage?.unattended && !suppressUnattended && coverage.job?.status !== 'COMPLETED',
  )
  const calendarBlocked = Boolean(
    !checkingShift && !onShift && suggestion && suggestion.status !== 'ok',
  )
  const showBanner = Boolean(
    suggestionError || coverageError || notice || error || calendarBlocked
    || (!onShift && canStart) || showUnattended || uncertain.length,
  )

  return (
    <>
      <section className="op-shift-bar" aria-labelledby={titleId} data-testid="shift-command-pill">
        <h2 id={titleId} className="visually-hidden">Shift</h2>
        <div className="op-shift-bar-row">
          <div className="op-shift-bar-main">
            {checkingShift && <p className="op-shift-bar-text">Checking shift calendar…</p>}
            {onShift && (
              <p className="op-shift-bar-text op-shift-compact" role="status">
                <span className="visually-hidden">{shiftOperator}</span>
                <span>{shiftName || 'Shift'} · On shift</span>
                <span className="visually-hidden">On shift: {shiftName || 'confirmed'}</span>
                {mine.job?.job_number ? (
                  <span className="visually-hidden">Joined {itemIdentity(mine.job)}</span>
                ) : (
                  <span className="visually-hidden">Not on a job</span>
                )}
              </p>
            )}
            {!checkingShift && !onShift && suggestion && (
              <p className="op-shift-bar-text" role="status">{suggestionText(suggestion)}</p>
            )}
          </div>
          <div className="op-shift-bar-actions">
            {canStart && (
              <Button type="button" variant="primary" size="sm" className="op-shift-start" onClick={onStart} disabled={busy}>
                Start my shift
              </Button>
            )}
            {onShift && (
              <Button
                type="button"
                variant="outline-primary"
                size="sm"
                className="op-shift-end"
                aria-label="End shift / Handover"
                onClick={() => setConfirming(true)}
                disabled={busy}
              >
                Handover
              </Button>
            )}
          </div>
        </div>
        {dialogBlocks}
      </section>
      {showBanner && (
        <div className="op-ws-banners">
          {suggestionError && <ErrorAlert error={suggestionError} onRetry={onRetrySuggestion} />}
          {coverageError && <ErrorAlert error={coverageError} onRetry={onRetryCoverage} />}
          {!onShift && canStart && (
            <p className="op-shift-bar-hint">Signing in does not start this shift.</p>
          )}
          {calendarBlocked && (
            <p className="op-shift-bar-hint">Start my shift stays unavailable until the calendar names one shift.</p>
          )}
          {showUnattended && (
            <p className="op-unattended op-shift-alert" role="status">
              Unattended production. No operator has joined
              {' '}
              {coverageJobLabel(coverage.job)}
              .
              {coverageJobReference(coverage.job) !== coverageJobLabel(coverage.job)
                && coverageJobReference(coverage.job) && (
                  <small className="ms-2 text-body-secondary ss-mono">
                    {coverageJobReference(coverage.job)}
                  </small>
                )}
            </p>
          )}
          {uncertain.map((row) => (
            <p key={row.id} className="op-reconcile op-shift-alert" role="status">
              Needs reconciliation.
              {row.scheduled_shift?.name ? ` ${row.scheduled_shift.name}.` : ''}
              {' '}
              This period was not filled in.
              {canReconcile && (
                <Button
                  type="button"
                  variant="outline-dark"
                  size="sm"
                  className="ms-2 op-reconcile-action"
                  onClick={() => openReconcile(row)}
                  disabled={busy}
                >
                  Reconcile
                </Button>
              )}
            </p>
          ))}
          {notice && <p className="op-shift-bar-hint" role="status">{notice}</p>}
          {error && <p className="op-shift-error" role="alert">{error}</p>}
        </div>
      )}
    </>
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

function isoToDatetimeLocal(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (value) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function datetimeLocalToIso(local) {
  if (!local) return null
  const date = new Date(local)
  if (Number.isNaN(date.getTime())) return null
  return date.toISOString()
}