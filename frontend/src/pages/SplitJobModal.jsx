import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Form, Modal } from 'react-bootstrap'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import Loading from '../components/Loading'
import { quantityWithUnit, unitLabel } from '../lib/uom'
import { randomId } from '../lib/uuid'

function whereId(job) {
  return job?.station || job?.workstation || ''
}

function whole(value) {
  if (!/^\d+$/.test(String(value).trim())) return null
  const parsed = Number.parseInt(String(value).trim(), 10)
  return Number.isFinite(parsed) ? parsed : null
}

export default function SplitJobModal({ job, show, onHide, onSplit }) {
  const [quantity, setQuantity] = useState('')
  const [workstation, setWorkstation] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const idemKey = useRef(null)
  const currentId = whereId(job)
  const planned = Number(job?.current_planned_quantity ?? 0)
  const processed = Number(job?.processed_total ?? 0)
  const remaining = planned - processed
  const unit = unitLabel(job)
  const splitQuantity = whole(quantity)
  const sourcePlan = splitQuantity == null ? null : planned - splitQuantity
  const notStarted = job?.status === 'NOT_STARTED'

  const stations = useQuery({
    queryKey: ['stations', 'split'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
    enabled: show,
  })

  const choices = pageRows(stations.data).filter((row) => row.id !== currentId)
  const chosen = choices.find((row) => row.id === workstation)
  const workstationLabel = chosen
    ? `${chosen.code} — ${chosen.name}`
    : (job?.station_code || job?.workstation_code || 'the same workstation')

  useEffect(() => {
    if (!show || !job) return
    const nextRemaining = Number(job.current_planned_quantity) - Number(job.processed_total)
    const initial = job.status === 'NOT_STARTED'
      ? Math.max(1, nextRemaining - 1)
      : nextRemaining
    setQuantity(String(initial))
    setWorkstation('')
    setReason('')
    setError('')
    setConfirm(false)
    idemKey.current = null
  }, [show, job])

  const split = useMutation({
    mutationFn: () => {
      if (!idemKey.current) idemKey.current = randomId()
      const body = {
        reason: reason.trim(),
        split_quantity: splitQuantity,
      }
      if (workstation) body.target_workstation_id = workstation
      return api.splitJob(job.id, body, idemKey.current)
    },
    onSuccess: (result) => {
      idemKey.current = null
      setConfirm(false)
      setError('')
      onSplit(result)
      onHide()
    },
    onError: (err) => setError(err.message || 'The job was not split.'),
  })

  function reset() {
    setQuantity('')
    setWorkstation('')
    setReason('')
    setError('')
    setConfirm(false)
    idemKey.current = null
  }

  function invalidateKey() {
    idemKey.current = null
    setError('')
    setConfirm(false)
  }

  function quantityError() {
    if (splitQuantity == null || splitQuantity < 1) {
      return 'Enter a split quantity of at least 1.'
    }
    if (splitQuantity > remaining) {
      return 'The split cannot be more than the remaining planned quantity.'
    }
    if (notStarted && splitQuantity >= remaining) {
      return 'A job that has not started must keep at least 1 on the source job.'
    }
    if (!reason.trim()) return 'A reason is required.'
    return ''
  }

  function review(event) {
    event.preventDefault()
    const problem = quantityError()
    setError(problem)
    if (!problem) setConfirm(true)
  }

  function submit() {
    setError('')
    split.mutate()
  }

  const title = confirm ? 'Confirm split' : 'Split remaining plan'

  return (
    <Modal
      show={show}
      onHide={() => { reset(); onHide() }}
      onExited={reset}
      aria-labelledby="split-job-title"
    >
      <Modal.Header closeButton>
        <Modal.Title id="split-job-title">{title}</Modal.Title>
      </Modal.Header>
      {confirm ? (
        <>
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <p>
              {job?.job_number} plan becomes <strong>{quantityWithUnit(sourcePlan, unit)}</strong>.
              Processed stays <strong>{quantityWithUnit(processed, unit)}</strong>.
            </p>
            <p>
              The new job is planned for <strong>{quantityWithUnit(splitQuantity, unit)}</strong>,
              with processed quantity <strong>{quantityWithUnit(0, unit)}</strong>,
              at {workstationLabel}.
            </p>
            <p className="mb-0"><strong>Reason:</strong> {reason.trim()}</p>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => setConfirm(false)}>
              Back
            </Button>
            <Button
              type="button"
              onClick={submit}
              disabled={split.isPending}
              data-testid="confirm-split"
            >
              {split.isPending ? 'Splitting…' : 'Split remaining plan'}
            </Button>
          </Modal.Footer>
        </>
      ) : (
        <Form onSubmit={review}>
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            {job && (
              <p className="mb-0">
                <strong className="ss-mono">{job.job_number}</strong> has processed{' '}
                <strong>{quantityWithUnit(processed, unit)}</strong> of{' '}
                <strong>{quantityWithUnit(planned, unit)}</strong> planned.
                Remaining planned quantity is{' '}
                <strong data-testid="split-remaining">{quantityWithUnit(remaining, unit)}</strong>.
                Scrap, rework, and production time stay on this job.
              </p>
            )}
            <Form.Group controlId="split-quantity">
              <Form.Label>Quantity for the new job</Form.Label>
              <Form.Control
                type="number"
                min={1}
                max={notStarted ? Math.max(1, remaining - 1) : remaining}
                step={1}
                inputMode="numeric"
                value={quantity}
                onChange={(event) => { setQuantity(event.target.value); invalidateKey() }}
                data-testid="split-quantity"
                required
              />
            </Form.Group>
            {stations.isPending && <Loading label="Loading workstations" />}
            {stations.error && (
              <Alert variant="danger">
                {stations.error.message || 'Workstations could not be loaded.'}
              </Alert>
            )}
            <Form.Group controlId="split-workstation">
              <Form.Label>Workstation for the new job</Form.Label>
              <Form.Select
                value={workstation}
                onChange={(event) => { setWorkstation(event.target.value); invalidateKey() }}
                data-testid="split-workstation"
              >
                <option value="">
                  Same workstation
                  {job?.station_code || job?.workstation_code
                    ? ` (${job.station_code || job.workstation_code})`
                    : ''}
                </option>
                {choices.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.code} — {row.name}
                  </option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="split-reason">
              <Form.Label>Reason</Form.Label>
              <Form.Control
                as="textarea"
                rows={2}
                maxLength={200}
                value={reason}
                onChange={(event) => { setReason(event.target.value); invalidateKey() }}
                data-testid="split-reason"
                required
              />
            </Form.Group>
            {splitQuantity != null && sourcePlan != null && sourcePlan >= 1 && (
              <div data-testid="split-preview">
                <p className="mb-1">
                  {job?.job_number} plan becomes{' '}
                  <strong>{quantityWithUnit(sourcePlan, unit)}</strong>.
                  Processed stays <strong>{quantityWithUnit(processed, unit)}</strong>.
                </p>
                <p className="mb-0">
                  New job plan <strong>{quantityWithUnit(splitQuantity, unit)}</strong>,
                  processed <strong>{quantityWithUnit(0, unit)}</strong>, not started,
                  at {workstationLabel}.
                </p>
              </div>
            )}
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => { reset(); onHide() }}>
              Cancel
            </Button>
            <Button type="submit" data-testid="review-split">Review split</Button>
          </Modal.Footer>
        </Form>
      )}
    </Modal>
  )
}
