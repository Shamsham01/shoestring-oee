import { useEffect, useId, useState } from 'react'
import { Button, Form } from 'react-bootstrap'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import Modal from './Modal'
import { durationLabel } from './words'

function formatStopRange(stop) {
  const start = new Date(stop.started_at)
  const end = stop.ended_at ? new Date(stop.ended_at) : null
  const startText = Number.isNaN(start.getTime()) ? '—' : start.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  if (!end || Number.isNaN(end.getTime())) {
    return `${startText} · open · ${stop.minutes}m`
  }
  const endText = end.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  return `${startText}–${endText} · ${stop.minutes ?? Math.max(1, Math.floor((stop.seconds || 0) / 60))}m`
}

function formatScrapLine(event, uom) {
  const when = new Date(event.occurred_at)
  const time = Number.isNaN(when.getTime()) ? '—' : when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  return `${time} · ${event.quantity} ${uom}`
}

export default function LossReasonDialog({
  dialog,
  reasons,
  reasonsLoading,
  reasonsError,
  busy,
  uom,
  onDismiss,
  onSavePause,
  onSaveScrap,
}) {
  const titleId = useId()
  const [selectedPause, setSelectedPause] = useState('')
  const [selectedScrap, setSelectedScrap] = useState('')
  const [reasonId, setReasonId] = useState('')
  const [localError, setLocalError] = useState('')

  const pauseStops = dialog?.stops || []
  const scrapEvents = dialog?.events || []

  useEffect(() => {
    if (!dialog) return
    const stops = dialog.stops || []
    const events = dialog.events || []
    setReasonId('')
    setLocalError('')
    if (dialog.kind === 'downtime') {
      const initial = stops.length === 1 ? stops[0].pause_event_id : ''
      setSelectedPause(initial)
      setSelectedScrap('')
    } else {
      const initial = events.length === 1 ? events[0].event_id : ''
      setSelectedScrap(initial)
      setSelectedPause('')
    }
    // Reset only when the dialog itself opens or is replaced. Derived
    // `stops || []` / `events || []` are new arrays every render and would
    // wipe a reason the operator just picked.
  }, [dialog])

  if (!dialog) return null

  const isDowntime = dialog.kind === 'downtime'
  const title = isDowntime
    ? (dialog.mode === 'correct' ? 'Correct downtime reason' : 'Assign downtime reason')
    : (dialog.mode === 'correct' ? 'Correct scrap reason' : 'Assign scrap reason')

  async function submit() {
    setLocalError('')
    if (!reasonId) {
      setLocalError('Choose a reason.')
      return
    }
    if (isDowntime) {
      if (!selectedPause) {
        setLocalError('Choose which stop to code.')
        return
      }
      const stop = pauseStops.find((row) => row.pause_event_id === selectedPause)
      if (!stop) {
        setLocalError('That stop is no longer available. Refresh and try again.')
        return
      }
      const outcome = await onSavePause({
        session: stop.session_id,
        pause_event: stop.pause_event_id,
        reason: reasonId,
      })
      if (outcome?.ok) onDismiss()
      else if (outcome?.message) setLocalError(outcome.message)
      return
    }
    if (!selectedScrap) {
      setLocalError('Choose which scrap entry to update.')
      return
    }
    const outcome = await onSaveScrap({ eventId: selectedScrap, reason: reasonId })
    if (outcome?.ok) onDismiss()
    else if (outcome?.message) setLocalError(outcome.message)
  }

  return (
    <Modal open labelledBy={titleId} className="op-dialog op-dialog-compact" onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">{title}</h1>
      <p className="op-dialog-hint">
        {isDowntime
          ? 'Pick the stop, then the reason. The Pareto chart updates as soon as this saves.'
          : 'Supervisors can correct scrap reasons here. Quantities stay the same.'}
      </p>
      {reasonsLoading && <Loading label="Loading reasons" />}
      {reasonsError && <ErrorAlert error={reasonsError} />}
      {localError && <p className="text-danger">{localError}</p>}
      {!reasonsLoading && isDowntime && pauseStops.length > 1 && (
        <Form.Group className="mb-2">
          <Form.Label className="form-label">Stop</Form.Label>
          <Form.Select
            value={selectedPause}
            onChange={(event) => setSelectedPause(event.target.value)}
            data-testid="loss-stop-select"
          >
            <option value="">Select a stop…</option>
            {pauseStops.map((stop) => (
              <option key={stop.pause_event_id} value={stop.pause_event_id}>
                {formatStopRange(stop)}
                {stop.open ? ` · live ${durationLabel(stop.seconds)}` : ''}
              </option>
            ))}
          </Form.Select>
        </Form.Group>
      )}
      {!reasonsLoading && !isDowntime && scrapEvents.length > 1 && (
        <Form.Group className="mb-2">
          <Form.Label className="form-label">Scrap entry</Form.Label>
          <Form.Select
            value={selectedScrap}
            onChange={(event) => setSelectedScrap(event.target.value)}
            data-testid="loss-scrap-select"
          >
            <option value="">Select an entry…</option>
            {scrapEvents.map((event) => (
              <option key={event.event_id} value={event.event_id}>
                {formatScrapLine(event, uom)}
                {event.reason?.name ? ` · ${event.reason.name}` : ' · Uncoded'}
              </option>
            ))}
          </Form.Select>
        </Form.Group>
      )}
      {!reasonsLoading && isDowntime && pauseStops.length === 1 && (
        <p className="op-dialog-hint tabular-nums">{formatStopRange(pauseStops[0])}</p>
      )}
      {!reasonsLoading && !isDowntime && scrapEvents.length === 1 && (
        <p className="op-dialog-hint tabular-nums">{formatScrapLine(scrapEvents[0], uom)}</p>
      )}
      {!reasonsLoading && (
        <Form.Group className="mb-2 op-dialog-reason">
          <Form.Label className="form-label">Reason</Form.Label>
          <Form.Select
            value={reasonId}
            onChange={(event) => setReasonId(event.target.value)}
            data-testid="loss-reason-select"
          >
            <option value="">Select a reason…</option>
            {reasons.map((reason) => (
              <option key={reason.id} value={reason.id}>{reason.name}</option>
            ))}
          </Form.Select>
        </Form.Group>
      )}
      <div className="op-dialog-actions">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} disabled={busy}>
          Cancel
        </Button>
        <Button type="button" variant="primary" disabled={busy || reasonsLoading} onClick={submit}>
          Save reason
        </Button>
      </div>
    </Modal>
  )
}