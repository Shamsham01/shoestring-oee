import { useEffect, useId, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Form } from 'react-bootstrap'
import { api, pageRows, request } from '../../api/client'
import ErrorAlert from '../ErrorAlert'
import Modal from '../../operator/Modal'
import { clock } from '../../operator/clock'
import { freeIntervals, localClock } from './shiftTimelineModel'

const MINUTE = 60000

/** "What happened in the last 58 min?" One idle gap, split across one or more reasons. */
export default function GapDialog({
  gap, workstationId, operatorOnly = true, past = false, onClose, onSaved, onDefer,
}) {
  const titleId = useId()
  const queryClient = useQueryClient()
  const free = useMemo(() => (gap ? freeIntervals(gap) : []), [gap])
  const target = free.reduce((best, row) => (!best || row.ms > best.ms ? row : best), null)
  const totalMinutes = target ? Math.max(1, Math.floor(target.ms / MINUTE)) : 0
  const [rows, setRows] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const reasonsQuery = useQuery({
    queryKey: ['reasons'],
    queryFn: ({ signal }) => api.reasons(signal),
    enabled: Boolean(gap),
  })
  useEffect(() => {
    setRows([{ reason: '', minutes: totalMinutes }])
    setError(null)
  }, [gap, totalMinutes])
  const reasons = pageRows(reasonsQuery.data).filter(
    (reason) => reason.classification && (!operatorOnly || reason.operator_selectable),
  )
  const used = rows.reduce((sum, row) => sum + (Number(row.minutes) || 0), 0)

  function update(index, field, value) {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, [field]: value } : row)))
  }

  function split() {
    setRows((current) => {
      const last = current[current.length - 1]
      const half = Math.floor((Number(last.minutes) || 0) / 2)
      if (half < 1) return current
      return [...current.slice(0, -1), { ...last, minutes: last.minutes - half },
        { reason: '', minutes: half }]
    })
  }

  async function save() {
    if (!target) return
    if (rows.some((row) => !row.reason || !(Number(row.minutes) > 0))) {
      setError(new Error('Choose a reason and minutes for each part.'))
      return
    }
    if (used > totalMinutes) {
      setError(new Error('The parts add up to more than ' + totalMinutes + ' min.'))
      return
    }
    let cursor = target.start
    const parts = rows.map((row, index) => {
      const start = cursor
      const last = index === rows.length - 1 && used === totalMinutes
      const end = last ? target.end : Math.min(target.end, start + Number(row.minutes) * MINUTE)
      cursor = end
      return { start: new Date(start).toISOString(), end: new Date(end).toISOString(), reason: row.reason }
    })
    setBusy(true)
    setError(null)
    try {
      await request('/production/idle-reason/', {
        method: 'POST',
        body: { workstation: workstationId, parts },
        headers: { 'Idempotency-Key': clock.key() },
      })
      queryClient.invalidateQueries({ queryKey: ['workstation-analytics'] })
      queryClient.invalidateQueries({ queryKey: ['unexplained-idle'] })
      queryClient.invalidateQueries({ queryKey: ['notifications'] })
      queryClient.invalidateQueries({ queryKey: ['notifications-attention'] })
      onSaved?.()
      onClose?.()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  if (!gap) return null
  const range = target ? localClock(target.localStart) + '–' + localClock(target.localEnd) : ''
  return (
    <Modal open={Boolean(gap)} labelledBy={titleId} onDismiss={onClose} className="op-dialog ws-gap-dialog">
      <div data-testid="gap-dialog">
        <h2 id={titleId} className="h5">
          {past ? 'What happened during these ' + totalMinutes + ' min?' : 'What happened in the last ' + totalMinutes + ' min?'}
        </h2>
        <p>The workstation had no job open{past && target ? ' on ' + target.localStart.slice(0, 10) : ''} from {range}. Choose what stopped it. You can split the time across reasons.</p>
        {reasonsQuery.error && <ErrorAlert error={reasonsQuery.error} />}
        {rows.map((row, index) => (
          <div className="ws-gap-row" key={index}>
            <Form.Select
              aria-label={'Reason for part ' + (index + 1)}
              data-testid="gap-reason"
              value={row.reason}
              onChange={(event) => update(index, 'reason', event.target.value)}
            >
              <option value="">Choose a reason</option>
              {reasons.map((reason) => <option key={reason.id} value={reason.id}>{reason.name}</option>)}
            </Form.Select>
            <Form.Control
              type="number"
              min="1"
              max={totalMinutes}
              inputMode="numeric"
              aria-label={'Minutes for part ' + (index + 1)}
              data-testid="gap-minutes"
              value={row.minutes}
              onChange={(event) => update(index, 'minutes', Number(event.target.value))}
            />
            <span>min</span>
          </div>
        ))}
        <p className="ws-gap-sum tabular-nums">{used} of {totalMinutes} min</p>
        {error && <ErrorAlert error={error} />}
        <div className="ws-gap-actions">
          <Button variant="outline-secondary" onClick={split} disabled={busy}>Split time</Button>
          <Button variant="outline-secondary" onClick={() => { onDefer?.(); onClose?.() }} disabled={busy}>Declare later</Button>
          <Button variant="primary" onClick={save} disabled={busy || !target}>Save reasons</Button>
        </div>
      </div>
    </Modal>
  )
}
