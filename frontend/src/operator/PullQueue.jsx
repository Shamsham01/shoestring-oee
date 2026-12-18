import { identityDetails, itemIdentity, readableReference } from './jobIdentity'
import { useRef, useState } from 'react'
import { Alert, Badge, Button, Form } from 'react-bootstrap'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { randomId } from '../lib/uuid'
import './pullQueue.css'

export function CellFlow({ links }) {
  if (!links.length) return null
  return (
    <section aria-label="Cell Flow & WIP" className="op-cell-flow">
      <h3>Cell Flow &amp; WIP</h3>
      <ol>
        {links.map(({ from, to, available_quantity: count }) => (
          <li key={from.id}>
            <span>{from.code} → {to.code}</span>
            <strong>{count} {count === 1 ? 'unit' : 'units'} waiting</strong>
          </li>
        ))}
      </ol>
    </section>
  )
}

function LiveCellRoute({ steps, links, stationId }) {
  if (!steps.length) return null
  const nextByStation = new Map(links.map((link) => [link.from.id, link]))
  return (
    <section aria-label="Cell Flow & WIP" className="op-live-cell-route">
      <h3>Cell Flow &amp; WIP</h3>
      <ol>
        {steps.map((step) => {
          const next = nextByStation.get(step.id)
          return (
            <li key={step.id}>
              {step.id === stationId
                ? <strong aria-current="step">{step.code} (You)</strong>
                : <span>{step.code}</span>}
              {next && (
                <span className="op-live-route-link">
                  <span aria-hidden="true">→ </span>
                  {next.available_quantity} {next.available_quantity === 1 ? 'unit' : 'units'} waiting
                  <span className="visually-hidden"> for {next.to.code}</span>
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

export function usePullQueue(stationId, enabled = true) {
  return useQuery({
    queryKey: ['pull-queue', stationId],
    queryFn: ({ signal }) => api.pullQueue(stationId, signal),
    enabled: Boolean(stationId) && enabled,
    refetchInterval: enabled ? 3000 : false,
    refetchIntervalInBackground: false,
  })
}

export function LivePullStatus({ query, stationId, job }) {
  if (!query.data) {
    return <p className="op-live-pull-status" role="status">
      {query.error ? 'Cell flow is unavailable.' : 'Loading live cell flow…'}
    </p>
  }
  const { station, upstream, items, links, steps } = query.data
  const entry = Number(station.step_sequence) === 1
  const item = job && items.find((row) => row.job_id === job.id || (
    job.order && String(row.id) === String(job.order)
  ))
  return (
    <section className="op-live-pull-status" aria-label="Live cell flow">
      {job && (
        <p>
          <strong>{entry ? 'Remaining scheduled' : `Available WIP from ${upstream?.code || 'the prior step'}`}:</strong>
          {' '}
          {item ? <span>{item.available_quantity} {item.available_quantity === 1 ? 'unit' : 'units'}</span>
            : <span>No live queue entry for this job.</span>}
          {query.error && <small className="ms-2 text-body-secondary">Last available update.</small>}
        </p>
      )}
      <LiveCellRoute steps={steps} links={links} stationId={stationId} />
    </section>
  )
}

export default function PullQueue(props) {
  const query = usePullQueue(props.stationId)
  return <PullQueuePanel {...props} query={query} />
}

export function PullQueuePanel({ query, stationId, canSchedule, blocked, stationBusy, onOpenCurrent, onPulled }) {
  const [scan, setScan] = useState('')
  const [quantity, setQuantity] = useState('1')
  const [operationId, setOperationId] = useState('')
  const inFlight = useRef(false)
  const retry = useRef(null)
  const scheduleRetry = useRef(null)
  const scheduling = useRef(false)
  const operations = useQuery({
    queryKey: ['pull-schedule-operations'],
    queryFn: ({ signal }) => api.operations({ page_size: 100 }, signal),
    enabled: Boolean(canSchedule) && Number(query.data?.station?.step_sequence) === 1,
  })
  const pull = useMutation({
    mutationFn: ({ orderId, key }) => api.pullOrder(stationId, orderId, key),
    onSuccess: (result) => {
      retry.current = null
      onPulled(result.job_id)
      query.refetch()
    },
    onError: () => query.refetch(),
    onSettled: () => { inFlight.current = false },
  })
  const schedule = useMutation({
    mutationFn: ({ cellId, code, amount, operation, key }) => (
      api.scanCellSchedule(cellId, code, amount, operation, key)
    ),
    onSuccess: () => {
      scheduleRetry.current = null
      setScan('')
      setQuantity('1')
      query.refetch()
    },
    onSettled: () => { scheduling.current = false },
  })

  function pullOrder(orderId) {
    if (inFlight.current || blocked || stationBusy) return
    inFlight.current = true
    if (retry.current?.orderId !== orderId) retry.current = { orderId, key: randomId() }
    pull.mutate(retry.current)
  }

  if (!query.data) {
    return query.error
      ? <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      : <Loading label="Loading Pull Queue" />
  }

  const { production_cell: cell, station, upstream, items, links } = query.data
  const entry = Number(station.step_sequence) === 1
  const heading = entry ? 'Cell Schedule' : 'Available WIP'
  return (
    <section className="op-pull-queue" aria-label="Pull Queue">
      <header>
        <div>
          <p className="op-pull-eyebrow">{cell.name} · Step {station.step_sequence}</p>
          <h2>Pull Queue</h2>
        </div>
        <Button variant="outline-secondary" size="sm" onClick={() => query.refetch()}
          disabled={query.isFetching}>Refresh queue</Button>
      </header>
      <CellFlow links={links} />
      <h3>{heading}{upstream ? ` from ${upstream.code}` : ''}</h3>
      {query.error && <ErrorAlert error={query.error} />}
      {pull.error && <ErrorAlert error={pull.error} title="Could not start this step" />}
      {stationBusy && (
        <Alert variant="info">
          Finish or suspend this workstation’s current job before pulling another.
          {' '}
          <Button size="sm" variant="outline-primary" onClick={onOpenCurrent}>Open current job</Button>
        </Alert>
      )}
      {!stationBusy && blocked && <Alert variant="info">Start or claim your shift before pulling work.</Alert>}
      {!items.length && (
        <p role="status">{entry ? 'No orders are waiting in this cell’s schedule.' : 'No upstream units are ready yet.'}</p>
      )}
      <ul className="op-pull-orders">
        {items.map((item) => {
          const action = item.can_resume ? 'Resume' : item.can_make_up ? 'Make up shortage'
            : item.can_reopen_to_close ? 'Reopen to close' : entry ? 'Pull & Start' : 'Work on WIP'
          return (
            <li key={item.id}>
              <div>
                <strong>{itemIdentity(item, 'Scheduled item')}</strong>
                {item.can_resume && <Badge bg="warning" text="dark" className="ms-2">Suspended</Badge>}
                <div className="small">{identityDetails(item, item.step_sequence ?? station.step_sequence)}</div>
                <div>{entry
                  ? `${item.planned_quantity} planned · ${item.step_processed} processed · ${item.available_quantity} remaining`
                  : `${item.available_quantity} ${item.available_quantity === 1 ? 'unit' : 'units'} ready`}</div>
              </div>
              <Button type="button" variant="success" onClick={() => pullOrder(item.id)}
                aria-label={`${action} ${readableReference(item.order_number) || itemIdentity(item, 'scheduled item')}`}
                disabled={blocked || stationBusy || pull.isPending || (!item.available_quantity && !item.can_resume && !item.can_reopen_to_close)}>
                {pull.isPending && pull.variables?.orderId === item.id
                  ? (item.can_resume ? 'Resuming…' : 'Starting…') : action}
              </Button>
            </li>
          )
        })}
      </ul>
      {entry && canSchedule && (
        <Form className="op-pull-scan" onSubmit={(event) => {
          event.preventDefault()
          if (scheduling.current || schedule.isPending || !scan.trim()
              || !Number.isSafeInteger(Number(quantity)) || Number(quantity) < 1) return
          const payload = { cellId: cell.id, code: scan.trim(), amount: Number(quantity), operation: operationId }
          const fingerprint = JSON.stringify(payload)
          if (scheduleRetry.current?.fingerprint !== fingerprint) {
            scheduleRetry.current = { key: randomId(), fingerprint }
          }
          scheduling.current = true
          schedule.mutate({ ...payload, key: scheduleRetry.current.key })
        }}>
          <Form.Group controlId="pull-scan">
            <Form.Label>Scan to cell schedule</Form.Label>
            <Form.Control required autoComplete="off" value={scan} onChange={(event) => setScan(event.target.value)} />
          </Form.Group>
          <Form.Group controlId="pull-planned">
            <Form.Label>Planned quantity</Form.Label>
            <Form.Control required type="number" min="1" step="1" value={quantity}
              onChange={(event) => setQuantity(event.target.value)} />
          </Form.Group>
          {operations.data && pageRows(operations.data).length > 0 && (
            <Form.Group controlId="pull-operation">
              <Form.Label>Operation</Form.Label>
              <Form.Select value={operationId} onChange={(event) => setOperationId(event.target.value)}>
                <option value="">Use default operation</option>
                {pageRows(operations.data).filter((operation) => operation.is_active !== false).map((operation) => (
                  <option key={operation.id} value={operation.id}>{operation.name}</option>
                ))}
              </Form.Select>
            </Form.Group>
          )}
          <Button type="submit" variant="outline-primary" disabled={schedule.isPending || !scan.trim()}>
            {schedule.isPending ? 'Adding…' : 'Add to schedule'}
          </Button>
          {schedule.error && <ErrorAlert error={schedule.error} title="Could not schedule this order" />}
          {schedule.isSuccess && <p role="status">Added to the cell schedule.</p>}
        </Form>
      )}
    </section>
  )
}
