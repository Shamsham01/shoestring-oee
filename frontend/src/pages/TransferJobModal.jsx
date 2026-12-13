import { useRef, useState } from 'react'
import { Alert, Button, Form, Modal } from 'react-bootstrap'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import Loading from '../components/Loading'
import { quantityWithUnit, unitLabel } from '../lib/uom'
import { randomId } from '../lib/uuid'

function whereId(job) {
  return job?.workstation || job?.station || ''
}

export default function TransferJobModal({ job, show, onHide, onTransferred }) {
  const [workstation, setWorkstation] = useState('')
  const [error, setError] = useState('')
  const idemKey = useRef(null)
  const currentId = whereId(job)

  const stations = useQuery({
    queryKey: ['stations', 'transfer'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
    enabled: show,
  })

  const choices = pageRows(stations.data).filter((row) => row.id !== currentId)

  const transfer = useMutation({
    mutationFn: () => {
      if (!idemKey.current) idemKey.current = randomId()
      return api.command({
        path: '/production/start/',
        key: idemKey.current,
        body: {
          job: job.id,
          workstation_id: workstation,
          trigger: 'MANUAL',
        },
      })
    },
    onSuccess: (result) => {
      idemKey.current = null
      setWorkstation('')
      setError('')
      onTransferred(result)
      onHide()
    },
    onError: (err) => setError(err.message || 'The job was not transferred.'),
  })

  function reset() {
    setWorkstation('')
    setError('')
    idemKey.current = null
  }

  function choose(next) {
    setWorkstation(next)
    idemKey.current = null
    setError('')
  }

  function submit(event) {
    event.preventDefault()
    setError('')
    if (!workstation) {
      setError('Choose the workstation that will resume this job.')
      return
    }
    transfer.mutate()
  }

  const where = job?.workstation_code || job?.station_code || 'its last workstation'

  return (
    <Modal
      show={show}
      onHide={() => { reset(); onHide() }}
      onExited={reset}
      aria-labelledby="transfer-job-title"
    >
      <Modal.Header closeButton>
        <Modal.Title id="transfer-job-title">Transfer / Resume at workstation</Modal.Title>
      </Modal.Header>
      <Form onSubmit={submit}>
        <Modal.Body className="d-grid gap-3">
          {error && <Alert variant="danger">{error}</Alert>}
          {job && (
            <p className="mb-0">
              Resume <strong className="ss-mono">{job.job_number}</strong> at another workstation
              on this site. Processed quantity stays{' '}
              <strong>{quantityWithUnit(job.processed_total, unitLabel(job))}</strong>.
              Scrap, rework, and the session at {where} stay on this job.
            </p>
          )}
          {stations.isPending && <Loading label="Loading workstations" />}
          {stations.error && (
            <Alert variant="danger">
              {stations.error.message || 'Workstations could not be loaded.'}
            </Alert>
          )}
          {!stations.isPending && !stations.error && choices.length === 0 && (
            <p className="adm-note mb-0">No other active workstation is available.</p>
          )}
          {choices.length > 0 && (
            <Form.Group controlId="transfer-workstation">
              <Form.Label>Workstation</Form.Label>
              <Form.Select
                value={workstation}
                onChange={(event) => choose(event.target.value)}
                data-testid="transfer-workstation"
                required
              >
                <option value="">Select a workstation</option>
                {choices.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.code} — {row.name}
                  </option>
                ))}
              </Form.Select>
            </Form.Group>
          )}
        </Modal.Body>
        <Modal.Footer>
          <Button variant="outline-secondary" type="button" onClick={() => { reset(); onHide() }}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={transfer.isPending || !workstation}
            data-testid="confirm-transfer"
          >
            {transfer.isPending ? 'Transferring…' : 'Transfer / Resume at workstation'}
          </Button>
        </Modal.Footer>
      </Form>
    </Modal>
  )
}
