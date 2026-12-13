import { useMemo, useRef, useState } from 'react'
import {
  Alert, Button, Form, Modal, Offcanvas,
} from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { ROLES, hasAnyRole } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import { quantityWithUnit, unitLabel } from '../lib/uom'
import { randomId } from '../lib/uuid'
import ScheduleImport from './ScheduleImport'
import SplitJobModal from './SplitJobModal'
import TransferJobModal from './TransferJobModal'
import '../styles/admin.css'

function statusTone(status) {
  if (status === 'OPEN') return 'info'
  if (status === 'CANCELLED') return 'warning'
  return 'idle'
}

function formatProduct(order) {
  return `${order.product_code} — ${order.product_name}`
}

function splitEligible(job) {
  const planned = Number(job.current_planned_quantity)
  const processed = Number(job.processed_total)
  const remaining = planned - processed
  if (!Number.isFinite(remaining) || remaining <= 0 || job.status === 'COMPLETED') return false
  if (job.status === 'NOT_STARTED') return processed === 0 && planned > 1
  if (job.status === 'SUSPENDED' || job.status === 'IN_PROGRESS') return processed > 0
  return false
}

function CreateOrderModal({ show, onHide, products, onCreated }) {
  const [form, setForm] = useState({
    order_number: '', product: '', planned_quantity: '', due_date: '', priority: '0',
    external_reference: '',
  })
  const [error, setError] = useState('')
  const idemKey = useRef(null)

  const reset = () => {
    setForm({
      order_number: '', product: '', planned_quantity: '', due_date: '', priority: '0',
      external_reference: '',
    })
    setError('')
    idemKey.current = null
  }

  const create = useMutation({
    mutationFn: () => {
      if (!idemKey.current) idemKey.current = randomId()
      const planned = Number.parseInt(form.planned_quantity, 10)
      const priority = Number.parseInt(form.priority, 10)
      return api.createOrder({
        order_number: form.order_number.trim(),
        product: form.product,
        planned_quantity: planned,
        due_date: form.due_date || null,
        priority: Number.isNaN(priority) ? 0 : priority,
        external_reference: form.external_reference.trim(),
      }, idemKey.current)
    },
    onSuccess: (order) => {
      onCreated(order)
      reset()
      onHide()
    },
    onError: (err) => setError(err.message || 'Could not create the order.'),
  })

  function submit(event) {
    event.preventDefault()
    setError('')
    const planned = Number.parseInt(form.planned_quantity, 10)
    if (!form.order_number.trim()) {
      setError('Order number is required.')
      return
    }
    if (!form.product) {
      setError('Choose a product.')
      return
    }
    if (!Number.isInteger(planned) || planned < 1) {
      setError('Planned quantity must be a whole number of at least 1.')
      return
    }
    create.mutate()
  }

  return (
    <Modal show={show} onHide={() => { reset(); onHide() }} onExited={reset} size="lg"
      aria-labelledby="create-order-title">
      <Modal.Header closeButton>
        <Modal.Title id="create-order-title">New production order</Modal.Title>
      </Modal.Header>
      <Form onSubmit={submit}>
        <Modal.Body className="d-grid gap-3">
          {error && <Alert variant="danger">{error}</Alert>}
          <Form.Group controlId="create-order-number">
            <Form.Label>Order number</Form.Label>
            <Form.Control
              value={form.order_number}
              onChange={(event) => setForm((current) => (
                { ...current, order_number: event.target.value }
              ))}
              autoComplete="off"
              required
            />
          </Form.Group>
          <Form.Group controlId="create-order-product">
            <Form.Label>Product</Form.Label>
            <Form.Select
              value={form.product}
              onChange={(event) => setForm((current) => (
                { ...current, product: event.target.value }
              ))}
              required
            >
              <option value="">Select a product</option>
              {products.map((row) => (
                <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
              ))}
            </Form.Select>
          </Form.Group>
          <Form.Group controlId="create-order-planned">
            <Form.Label>Planned quantity</Form.Label>
            <Form.Control
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              value={form.planned_quantity}
              onChange={(event) => setForm((current) => (
                { ...current, planned_quantity: event.target.value }
              ))}
              required
            />
          </Form.Group>
          <div className="row g-3">
            <Form.Group className="col-md-6" controlId="create-order-due">
              <Form.Label>Due date</Form.Label>
              <Form.Control
                type="date"
                value={form.due_date}
                onChange={(event) => setForm((current) => (
                  { ...current, due_date: event.target.value }
                ))}
              />
            </Form.Group>
            <Form.Group className="col-md-6" controlId="create-order-priority">
              <Form.Label>Priority</Form.Label>
              <Form.Control
                type="number"
                step={1}
                value={form.priority}
                onChange={(event) => setForm((current) => (
                  { ...current, priority: event.target.value }
                ))}
              />
            </Form.Group>
          </div>
          <Form.Group controlId="create-order-reference">
            <Form.Label>External reference</Form.Label>
            <Form.Control
              value={form.external_reference}
              onChange={(event) => setForm((current) => (
                { ...current, external_reference: event.target.value }
              ))}
              autoComplete="off"
            />
          </Form.Group>
        </Modal.Body>
        <Modal.Footer>
          <Button variant="outline-secondary" type="button" onClick={() => { reset(); onHide() }}>
            Cancel
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? 'Creating…' : 'Create order'}
          </Button>
        </Modal.Footer>
      </Form>
    </Modal>
  )
}

function RevisePlanForm({ order, onRevised }) {
  const [quantity, setQuantity] = useState(String(order.current_planned_quantity ?? ''))
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const idemKey = useRef(null)
  const processed = order.quantity?.processed ?? 0
  const allocated = order.quantity?.allocated ?? 0

  const revise = useMutation({
    mutationFn: () => {
      if (!idemKey.current) idemKey.current = randomId()
      return api.reviseOrderPlan(order.id, {
        quantity: Number.parseInt(quantity, 10),
        reason: reason.trim(),
      }, idemKey.current)
    },
    onSuccess: (body) => {
      setConfirm(false)
      setReason('')
      idemKey.current = null
      onRevised(body.order)
    },
    onError: (err) => {
      setConfirm(false)
      setError(err.message || 'Could not revise the plan.')
    },
  })

  function validate() {
    const value = Number.parseInt(quantity, 10)
    if (!Number.isInteger(value) || value < 1) {
      setError('Quantity must be a whole number of at least 1.')
      return null
    }
    if (value === order.current_planned_quantity) {
      setError('Enter a quantity different from the current planned quantity.')
      return null
    }
    if (value < processed) {
      setError(`The planned quantity cannot be below ${processed}, which is already processed on linked jobs.`)
      return null
    }
    if (value < allocated) {
      setError(`The planned quantity cannot be below ${allocated}, which is already allocated to linked jobs.`)
      return null
    }
    const why = reason.trim()
    if (!why) {
      setError('A reason is required for every plan revision.')
      return null
    }
    if (why.length > 200) {
      setError('Reason is too long (200 characters maximum).')
      return null
    }
    return value
  }

  function requestConfirm(event) {
    event.preventDefault()
    setError('')
    if (validate() === null) return
    setConfirm(true)
  }

  function submitRevision() {
    setError('')
    if (validate() === null) return
    revise.mutate()
  }

  return (
    <section className="adm-card" aria-labelledby="revise-plan-title" data-testid="revise-plan">
      <h3 id="revise-plan-title">Revise plan</h3>
      <p className="adm-lead">
        Authorised revisions update the current planned quantity. The original ordered quantity
        stays unchanged. Processed on linked jobs: {processed}. Allocated to jobs: {allocated}.
      </p>
      {error && <Alert variant="danger">{error}</Alert>}
      <Form onSubmit={requestConfirm} className="row g-3">
        <Form.Group className="col-md-4" controlId="revise-quantity">
          <Form.Label>New planned quantity</Form.Label>
          <Form.Control
            type="number"
            min={1}
            step={1}
            inputMode="numeric"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
            data-testid="revise-quantity"
            required
          />
        </Form.Group>
        <Form.Group className="col-md-8" controlId="revise-reason">
          <Form.Label>Reason</Form.Label>
          <Form.Control
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            data-testid="revise-reason"
            maxLength={200}
            required
          />
        </Form.Group>
        <div className="col-12">
          <Button type="submit" disabled={revise.isPending}>Review revision</Button>
        </div>
      </Form>
      <Modal show={confirm} onHide={() => setConfirm(false)} aria-labelledby="confirm-revision-title">
        <Modal.Header closeButton>
          <Modal.Title id="confirm-revision-title">Confirm plan revision</Modal.Title>
        </Modal.Header>
        <Modal.Body>
          <p>
            Change planned quantity for <strong>{order.order_number}</strong> from{' '}
            <strong>{order.current_planned_quantity}</strong> to{' '}
            <strong>{quantity}</strong>?
          </p>
          <p className="mb-0"><strong>Reason:</strong> {reason.trim()}</p>
        </Modal.Body>
        <Modal.Footer>
          <Button variant="outline-secondary" onClick={() => setConfirm(false)}>Back</Button>
          <Button onClick={submitRevision} disabled={revise.isPending} data-testid="confirm-revision">
            {revise.isPending ? 'Saving…' : 'Revise plan'}
          </Button>
        </Modal.Footer>
      </Modal>
    </section>
  )
}

function OrderDetail({ orderId, onClose, onUpdated }) {
  const client = useQueryClient()
  const { user } = useAuth()
  const canTransfer = hasAnyRole(user, [
    ROLES.OPERATOR, ROLES.SUPERVISOR, ROLES.ADMINISTRATOR,
  ])
  const canSplit = hasAnyRole(user, [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR])
  const [transferJob, setTransferJob] = useState(null)
  const [splitJob, setSplitJob] = useState(null)
  const detail = useQuery({
    queryKey: ['order', orderId],
    queryFn: ({ signal }) => api.order(orderId, signal),
    enabled: Boolean(orderId),
  })
  const jobs = useQuery({
    queryKey: ['order-jobs', orderId],
    queryFn: ({ signal }) => api.orderJobs(orderId, signal),
    enabled: Boolean(orderId),
  })

  const order = detail.data
  const jobRows = jobs.data?.jobs ?? []

  return (
    <Offcanvas show={Boolean(orderId)} onHide={onClose} placement="end" className="adm-drawer"
      aria-labelledby="order-detail-title">
      <Offcanvas.Header closeButton>
        <Offcanvas.Title id="order-detail-title">
          {order ? order.order_number : 'Production order'}
        </Offcanvas.Title>
      </Offcanvas.Header>
      <Offcanvas.Body>
        {detail.isPending && <Loading label="Loading order" />}
        {detail.error && <ErrorAlert error={detail.error} onRetry={detail.refetch} />}
        {order && (
          <div className="d-grid gap-3">
            <section className="adm-status" data-testid="order-detail-header">
              <dl className="adm-status-list">
                <div>
                  <dt>Status</dt>
                  <dd><StatusBadge tone={statusTone(order.status)}>{order.status}</StatusBadge></dd>
                </div>
                <div>
                  <dt>Product</dt>
                  <dd>{formatProduct(order)}</dd>
                </div>
                <div>
                  <dt>Original planned</dt>
                  <dd className="ss-mono">
                    {quantityWithUnit(order.planned_quantity, unitLabel(order))}
                  </dd>
                </div>
                <div>
                  <dt>Current planned</dt>
                  <dd className="ss-mono" data-testid="order-current-planned">
                    {quantityWithUnit(order.current_planned_quantity, unitLabel(order))}
                  </dd>
                </div>
                {order.quantity && (
                  <>
                    <div>
                      <dt>Processed</dt>
                      <dd className="ss-mono" data-testid="order-processed">
                        {quantityWithUnit(order.quantity.processed, unitLabel(order))}
                      </dd>
                    </div>
                    <div>
                      <dt>Outstanding</dt>
                      <dd className="ss-mono" data-testid="order-outstanding">
                        {quantityWithUnit(order.quantity.outstanding, unitLabel(order))}
                      </dd>
                    </div>
                  </>
                )}
              </dl>
            </section>
            <section aria-labelledby="order-jobs-title">
              <h3 id="order-jobs-title">Linked jobs</h3>
              {jobs.isPending && <Loading label="Loading jobs" />}
              {jobs.error && <ErrorAlert error={jobs.error} onRetry={jobs.refetch} />}
              {!jobs.isPending && !jobs.error && (
                jobRows.length === 0
                  ? <p className="adm-note">No jobs are linked to this order yet.</p>
                  : (
                    <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="order-jobs-title">
                      <table className="adm-table" data-testid="order-jobs-table">
                        <thead>
                          <tr>
                            <th scope="col">Job</th>
                            <th scope="col">Status</th>
                            <th scope="col">Workstation</th>
                            <th scope="col">Planned</th>
                            <th scope="col">Processed</th>
                            {(canTransfer || canSplit) && (
                              <th scope="col"><span className="visually-hidden">Actions</span></th>
                            )}
                          </tr>
                        </thead>
                        <tbody>
                          {jobRows.map((job) => (
                            <tr key={job.id}>
                              <th scope="row" className="ss-mono">{job.job_number}</th>
                              <td><StatusBadge tone="info">{job.status}</StatusBadge></td>
                              <td>{job.workstation_code || job.station_code || '—'}</td>
                              <td className="ss-mono">
                                {quantityWithUnit(job.current_planned_quantity, unitLabel(job))}
                              </td>
                              <td className="ss-mono">
                                {quantityWithUnit(job.processed_total, unitLabel(job))}
                              </td>
                              {(canTransfer || canSplit) && (
                                <td>
                                  <div className="d-flex flex-column gap-2">
                                    {canTransfer && job.status === 'SUSPENDED' && (
                                      <Button
                                        type="button"
                                        size="sm"
                                        variant="outline-primary"
                                        onClick={() => setTransferJob(job)}
                                      >
                                        Transfer / Resume at workstation
                                      </Button>
                                    )}
                                    {canSplit && splitEligible(job) && (
                                      <Button
                                        type="button"
                                        size="sm"
                                        variant="outline-primary"
                                        onClick={() => setSplitJob(job)}
                                      >
                                        Split remaining plan
                                      </Button>
                                    )}
                                  </div>
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
              )}
            </section>
            <RevisePlanForm order={order} onRevised={(next) => onUpdated(next)} />
          </div>
        )}
        <TransferJobModal
          job={transferJob}
          show={Boolean(transferJob)}
          onHide={() => setTransferJob(null)}
          onTransferred={() => {
            client.invalidateQueries({ queryKey: ['order-jobs', orderId] })
            client.invalidateQueries({ queryKey: ['order', orderId] })
          }}
        />
        <SplitJobModal
          job={splitJob}
          show={Boolean(splitJob)}
          onHide={() => setSplitJob(null)}
          onSplit={() => {
            client.invalidateQueries({ queryKey: ['order-jobs', orderId] })
            client.invalidateQueries({ queryKey: ['order', orderId] })
          }}
        />
      </Offcanvas.Body>
    </Offcanvas>
  )
}

export default function Orders() {
  const client = useQueryClient()
  const [searchDraft, setSearchDraft] = useState('')
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [showCreate, setShowCreate] = useState(false)

  const list = useQuery({
    queryKey: ['orders', search],
    queryFn: ({ signal }) => api.orders({ search, page_size: 50 }, signal),
  })
  const products = useQuery({
    queryKey: ['products', 'orders-create'],
    queryFn: ({ signal }) => api.products({ page_size: 100, active: true }, signal),
    enabled: showCreate,
  })

  const rows = useMemo(() => pageRows(list.data), [list.data])
  const productRows = pageRows(products.data)

  function applySearch(event) {
    event.preventDefault()
    setSearch(searchDraft.trim())
  }

  function handleCreated(order) {
    client.invalidateQueries({ queryKey: ['orders'] })
    setSelectedId(order.id)
  }

  function handleUpdated(order) {
    client.setQueryData(['order', order.id], order)
    client.invalidateQueries({ queryKey: ['orders'] })
  }

  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Production orders</h1>
        <p>Commercial quantities for products. Jobs on the floor fulfil the current planned quantity.</p>
      </header>
      <ScheduleImport onImported={() => client.invalidateQueries({ queryKey: ['orders'] })} />
      <div className="adm-card">
        <div className="d-flex flex-wrap gap-2 justify-content-between align-items-center mb-3">
          <Form onSubmit={applySearch} className="d-flex flex-wrap gap-2 flex-grow-1">
            <Form.Group className="flex-grow-1" style={{ minWidth: '12rem' }} controlId="orders-search">
              <Form.Label className="visually-hidden">Search orders</Form.Label>
              <Form.Control
                type="search"
                placeholder="Search order or external reference"
                value={searchDraft}
                onChange={(event) => setSearchDraft(event.target.value)}
                data-testid="orders-search"
              />
            </Form.Group>
            <Button type="submit" variant="outline-primary">Search</Button>
          </Form>
          <Button type="button" onClick={() => setShowCreate(true)} data-testid="create-order-open">
            New order
          </Button>
        </div>
        {list.isPending && <Loading label="Loading orders" />}
        {list.error && <ErrorAlert error={list.error} onRetry={list.refetch} />}
        {!list.isPending && !list.error && (
          rows.length === 0
            ? <p className="adm-note">No production orders match this search.</p>
            : (
              <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="orders-table-title">
                <h2 id="orders-table-title" className="visually-hidden">Production orders</h2>
                <table className="adm-table" data-testid="orders-table">
                  <thead>
                    <tr>
                      <th scope="col">Status</th>
                      <th scope="col">Order</th>
                      <th scope="col">Product</th>
                      <th scope="col">Planned</th>
                      <th scope="col">Processed</th>
                      <th scope="col">Outstanding</th>
                      <th scope="col"><span className="visually-hidden">Open</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((order) => (
                      <tr key={order.id}>
                        <td><StatusBadge tone={statusTone(order.status)}>{order.status}</StatusBadge></td>
                        <th scope="row" className="ss-mono">{order.order_number}</th>
                        <td>{formatProduct(order)}</td>
                        <td className="ss-mono">
                          {quantityWithUnit(order.current_planned_quantity, unitLabel(order))}
                        </td>
                        <td className="ss-mono">
                          {order.quantity?.processed == null
                            ? '—'
                            : quantityWithUnit(order.quantity.processed, unitLabel(order))}
                        </td>
                        <td className="ss-mono" data-testid={`outstanding-${order.id}`}>
                          {order.quantity?.outstanding == null
                            ? '—'
                            : quantityWithUnit(order.quantity.outstanding, unitLabel(order))}
                        </td>
                        <td>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline-primary"
                            onClick={() => setSelectedId(order.id)}
                          >
                            Open
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
        )}
      </div>
      <OrderDetail
        orderId={selectedId}
        onClose={() => setSelectedId(null)}
        onUpdated={handleUpdated}
      />
      <CreateOrderModal
        show={showCreate}
        onHide={() => setShowCreate(false)}
        products={productRows}
        onCreated={handleCreated}
      />
    </div>
  )
}