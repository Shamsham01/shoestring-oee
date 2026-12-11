import { useState } from 'react'
import { Alert, Button, Form, Table } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { hasAnyRole, ROLES } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { dispositionLabel, durationLabel, formatWhen, goodByDefault, ratioLabel } from '../operator/words'

const REVIEWERS = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]

function localToIso(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toISOString()
}

export default function Dashboard() {
  const { user } = useAuth()
  const canReview = hasAnyRole(user, REVIEWERS)
  const [view, setView] = useState('interruptions')
  const [draft, setDraft] = useState({
    workstation: '', reason: '', jobNumber: '', from: '', to: '',
  })
  const [applied, setApplied] = useState({})
  const [filterError, setFilterError] = useState('')

  const stations = useQuery({
    queryKey: ['stations', 'summary'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
    enabled: canReview && view === 'interruptions',
  })
  const reasons = useQuery({
    queryKey: ['reasons', 'PAUSE', 'summary'],
    queryFn: ({ signal }) => api.reasons(signal),
    enabled: canReview && view === 'interruptions',
  })
  const summary = useQuery({
    queryKey: ['interruption-summary', applied],
    queryFn: ({ signal }) => api.interruptionSummary(applied, signal),
    enabled: canReview && view === 'interruptions',
  })
  const list = useQuery({
    queryKey: ['interruptions', 'summary', applied],
    queryFn: ({ signal }) => api.interruptions({ ...applied, page_size: 20 }, signal),
    enabled: canReview && view === 'interruptions',
  })

  async function applyFilters(event) {
    event.preventDefault()
    setFilterError('')
    let job = ''
    const number = draft.jobNumber.trim()
    if (number) {
      try {
        job = (await api.jobByCode(number)).id
      } catch (error) {
        setFilterError(error.message || 'That job was not found.')
        return
      }
    }
    setApplied({
      workstation: draft.workstation,
      reason: draft.reason,
      job,
      from: localToIso(draft.from),
      to: localToIso(draft.to),
    })
  }

  if (!user) return <Loading label="Checking your session" />
  if (!canReview) {
    return (
      <>
        <h1>Dashboard</h1>
        <p>A supervisor reviews recorded interruptions and quality records. This sign-in cannot open them.</p>
      </>
    )
  }

  const body = summary.data
  const rows = pageRows(list.data)
  const count = (body?.by_reason ?? []).reduce((total, row) => total + row.count, 0)
  const open = (body?.data_quality?.ONGOING ?? 0) + (body?.data_quality?.ONGOING_UNCLASSIFIED ?? 0)

  return (
    <>
      <div className="d-flex gap-2 mb-3" role="tablist" aria-label="Dashboard">
        <Button
          type="button"
          role="tab"
          aria-selected={view === 'interruptions'}
          variant={view === 'interruptions' ? 'primary' : 'outline-primary'}
          onClick={() => setView('interruptions')}
        >
          Recorded interruptions
        </Button>
        <Button
          type="button"
          role="tab"
          aria-selected={view === 'quality'}
          variant={view === 'quality' ? 'primary' : 'outline-primary'}
          onClick={() => setView('quality')}
        >
          Quality
        </Button>
      </div>
      {view === 'quality' ? <QualityBoard /> : (
    <>
      <h1>Recorded interruptions</h1>
      <p>
        These are pauses recorded with pause and resume. They are not confirmed availability losses.
        Classification stays unverified until a calendar exists. Choosing a planned reason does not remove the time.
      </p>
      <Form onSubmit={applyFilters} className="row g-3 mb-4">
        <Form.Group className="col-md-4" controlId="filter-workstation">
          <Form.Label>Workstation</Form.Label>
          <Form.Select value={draft.workstation} onChange={(event) => setDraft((current) => ({
            ...current, workstation: event.target.value,
          }))}>
            <option value="">All workstations</option>
            {pageRows(stations.data).map((station) => (
              <option key={station.id} value={station.id}>{station.name} ({station.code})</option>
            ))}
          </Form.Select>
        </Form.Group>
        <Form.Group className="col-md-4" controlId="filter-job">
          <Form.Label>Job number</Form.Label>
          <Form.Control value={draft.jobNumber} onChange={(event) => setDraft((current) => ({
            ...current, jobNumber: event.target.value,
          }))} />
        </Form.Group>
        <Form.Group className="col-md-4" controlId="filter-reason">
          <Form.Label>Reason</Form.Label>
          <Form.Select value={draft.reason} onChange={(event) => setDraft((current) => ({
            ...current, reason: event.target.value,
          }))}>
            <option value="">All reasons</option>
            {pageRows(reasons.data).map((reason) => (
              <option key={reason.id} value={reason.id}>{reason.name}</option>
            ))}
          </Form.Select>
        </Form.Group>
        <Form.Group className="col-md-4" controlId="filter-from">
          <Form.Label>From</Form.Label>
          <Form.Control type="datetime-local" value={draft.from} onChange={(event) => setDraft((current) => ({
            ...current, from: event.target.value,
          }))} />
        </Form.Group>
        <Form.Group className="col-md-4" controlId="filter-to">
          <Form.Label>To</Form.Label>
          <Form.Control type="datetime-local" value={draft.to} onChange={(event) => setDraft((current) => ({
            ...current, to: event.target.value,
          }))} />
        </Form.Group>
        <div className="col-12">
          <Button type="submit">Apply filters</Button>
        </div>
      </Form>
      {filterError && <Alert variant="danger">{filterError}</Alert>}
      {summary.isPending && <Loading label="Loading recorded interruptions" />}
      {summary.error && <ErrorAlert error={summary.error} onRetry={() => summary.refetch()} />}
      {body && (
        <section aria-labelledby="recorded-totals" className="mb-4">
          <h2 id="recorded-totals" className="h4">Totals for this filter</h2>
          <p data-testid="summary-duration">Total recorded interruption: {durationLabel(body.interruption_seconds)}</p>
          <p data-testid="summary-count">{count} {count === 1 ? 'interruption' : 'interruptions'}</p>
          <p data-testid="summary-unclassified">{body.unclassified_count} without a reason</p>
          <p data-testid="summary-open">{open} still open</p>
          <h3 className="h5">Duration by reason</h3>
          {body.by_reason.length === 0 ? <p>No recorded interruptions match these filters.</p> : (
            <Table responsive>
              <caption className="visually-hidden">Recorded interruption time by reason</caption>
              <thead>
                <tr><th>Reason</th><th>Interruptions</th><th>Recorded time</th></tr>
              </thead>
              <tbody>
                {body.by_reason.map((row) => (
                  <tr key={row.code || 'unclassified'}>
                    <td>{row.name || 'Unclassified'}</td>
                    <td>{row.count}</td>
                    <td>{durationLabel(row.seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </section>
      )}
      {list.error && <ErrorAlert error={list.error} onRetry={() => list.refetch()} />}
      {rows.length > 0 && (
        <Table responsive>
          <caption>Recorded interruptions, newest first. Not confirmed availability losses.</caption>
          <thead>
            <tr>
              <th>Job</th><th>Workstation</th><th>Started</th><th>Ended</th>
              <th>Duration</th><th>Reason</th><th>Data quality</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td className="ss-mono">{row.job_number}</td>
                <td>{row.workstation_code}</td>
                <td>{formatWhen(row.started_at)}</td>
                <td>{row.ended_at ? formatWhen(row.ended_at) : 'Open'}</td>
                <td>{durationLabel(row.duration_seconds)}</td>
                <td>{row.reason?.name || 'No reason recorded'}</td>
                <td>{row.data_quality}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </>
      )}
    </>
  )
}

function QualityBoard() {
  const [draft, setDraft] = useState({
    workstation: '', jobNumber: '', product: '', operation: '', reason: '', from: '', to: '',
  })
  const [applied, setApplied] = useState({})
  const [filterError, setFilterError] = useState('')
  const stations = useQuery({
    queryKey: ['stations', 'quality'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
  })
  const products = useQuery({
    queryKey: ['products', 'quality'],
    queryFn: ({ signal }) => api.products({ page_size: 100 }, signal),
  })
  const operations = useQuery({
    queryKey: ['operations', 'quality'],
    queryFn: ({ signal }) => api.operations({ page_size: 100 }, signal),
  })
  const reasons = useQuery({
    queryKey: ['quality-reasons', 'summary'],
    queryFn: ({ signal }) => api.qualityReasons({}, signal),
  })
  const summary = useQuery({
    queryKey: ['quality-summary', applied],
    queryFn: ({ signal }) => api.qualitySummary(applied, signal),
  })
  const policy = useQuery({
    queryKey: ['quality-policy'],
    queryFn: ({ signal }) => api.qualityPolicy(signal),
  })

  async function applyFilters(event) {
    event.preventDefault()
    setFilterError('')
    let job = ''
    const number = draft.jobNumber.trim()
    if (number) {
      try {
        job = (await api.jobByCode(number)).id
      } catch (error) {
        setFilterError(error.message || 'That job was not found.')
        return
      }
    }
    setApplied({
      workstation: draft.workstation,
      job,
      product: draft.product,
      operation: draft.operation,
      reason: draft.reason,
      from: localToIso(draft.from),
      to: localToIso(draft.to),
    })
  }

  function setField(name) {
    return (event) => setDraft((current) => ({ ...current, [name]: event.target.value }))
  }

  const body = summary.data
  return (
    <>
      <h1>Quality</h1>
      <p>
        These figures are the quality records the server returned.
        {body?.mixed_policies
          ? ' This filter includes more than one quality policy. Each policy is shown on its own.'
          : goodByDefault(body)
            ? ' Recorded output is good unless scrap or successfully completed rework is reported.'
            : ' Unclassified units are not good. Rework still waiting is not accepted and is not scrap.'}
        {' '}There is no correction workflow: these records cannot be edited or deleted.
      </p>
      <PolicyChoice policy={policy} />
      <Form onSubmit={applyFilters} className="row g-3 mb-4">
        <SelectField id="quality-workstation" label="Workstation" value={draft.workstation} onChange={setField('workstation')} blank="All workstations" rows={pageRows(stations.data)} />
        <Form.Group className="col-md-4" controlId="quality-job">
          <Form.Label>Job number</Form.Label>
          <Form.Control value={draft.jobNumber} onChange={setField('jobNumber')} />
        </Form.Group>
        <SelectField id="quality-product" label="Product" value={draft.product} onChange={setField('product')} blank="All products" rows={pageRows(products.data)} />
        <SelectField id="quality-operation" label="Operation" value={draft.operation} onChange={setField('operation')} blank="All operations" rows={pageRows(operations.data)} />
        <SelectField id="quality-reason" label="Reason" value={draft.reason} onChange={setField('reason')} blank="All reasons" rows={pageRows(reasons.data)} />
        <Form.Group className="col-md-4" controlId="quality-from">
          <Form.Label>From</Form.Label>
          <Form.Control type="datetime-local" value={draft.from} onChange={setField('from')} />
        </Form.Group>
        <Form.Group className="col-md-4" controlId="quality-to">
          <Form.Label>To</Form.Label>
          <Form.Control type="datetime-local" value={draft.to} onChange={setField('to')} />
        </Form.Group>
        <div className="col-12">
          <Button type="submit">Apply filters</Button>
        </div>
      </Form>
      {filterError && <Alert variant="danger">{filterError}</Alert>}
      {summary.isPending && <Loading label="Loading quality" />}
      {summary.error && <ErrorAlert error={summary.error} onRetry={() => summary.refetch()} />}
      {body?.mixed_policies
        ? body.policies.map((section) => (
          <QualityFigures key={`${section.quality_policy}-${section.quality_policy_version}`} body={section} />
        ))
        : body && <QualityFigures body={body} />}
    </>
  )
}

function SelectField({ id, label, value, onChange, blank, rows }) {
  return (
    <Form.Group className="col-md-4" controlId={id}>
      <Form.Label>{label}</Form.Label>
      <Form.Select value={value} onChange={onChange}>
        <option value="">{blank}</option>
        {rows.map((row) => (
          <option key={row.id} value={row.id}>{row.name}{row.code ? ` (${row.code})` : ''}</option>
        ))}
      </Form.Select>
    </Form.Group>
  )
}

function PolicyChoice({ policy }) {
  const client = useQueryClient()
  const current = policy.data?.current
  const select = useMutation({
    mutationFn: (code) => api.selectQualityPolicy(code),
    onSuccess: () => client.invalidateQueries({ queryKey: ['quality-policy'] }),
  })
  if (!current) return null
  const next = current.code === 'GOOD_BY_DEFAULT' ? 'EXPLICIT_CONFIRMATION' : 'GOOD_BY_DEFAULT'
  const nextLabel = next === 'GOOD_BY_DEFAULT' ? 'Good by Default' : 'Explicit confirmation'
  return (
    <section className="mb-4" aria-labelledby="quality-policy-heading">
      <h2 id="quality-policy-heading" className="h5">Policy for new jobs</h2>
      <p data-testid="quality-policy-current">
        {current.code === 'GOOD_BY_DEFAULT' ? 'Good by Default' : 'Explicit confirmation'}
        {' '}({current.version}). Jobs already created keep the policy they were stamped with.
      </p>
      {select.error && <ErrorAlert error={select.error} />}
      <Button
        type="button"
        variant="outline-primary"
        disabled={select.isPending}
        onClick={() => select.mutate(next)}
      >
        Use {nextLabel} for new jobs
      </Button>
    </section>
  )
}

function QualityFigures({ body }) {
  const reported = goodByDefault(body)
  const version = body.quality_policy_version || body.quality_definition
  const figures = reported
    ? [
      ['Processed', body.processed, 'quality-processed'],
      ['First-pass good', body.first_pass_good, 'quality-first-pass'],
      ['Scrap', body.scrap, 'quality-scrap-total'],
      ['Successfully reworked', body.successfully_reworked ?? body.rework_accepted, 'quality-reworked'],
      ['Final good', body.final_good ?? body.final_accepted, 'quality-final'],
    ]
    : [
      ['Processed', body.processed, 'quality-processed'],
      ['First-pass accepted', body.first_pass_good, 'quality-first-pass'],
      ['Scrap', body.scrap, 'quality-scrap-total'],
      ['Rework required', body.rework_required, 'quality-rework-required'],
      ['Rework accepted', body.rework_accepted, 'quality-rework-accepted'],
      ['Final accepted', body.final_accepted, 'quality-final'],
      ['Unresolved', body.unresolved, 'quality-unresolved'],
    ]
  return (
    <section aria-labelledby="quality-totals">
      <h2 id="quality-totals" className="h4">Totals for this filter</h2>
      {version ? (
        <p data-testid="quality-definition">
          {reported ? 'Good by Default' : 'Explicit confirmation'} ({version}).
        </p>
      ) : null}
      {figures.map(([label, value, testId]) => (
        <p key={testId} data-testid={testId}>{label}: {value}</p>
      ))}
      <p data-testid="quality-rates">
        First-pass yield {ratioLabel(body.first_pass_yield)}.
        Final yield {ratioLabel(body.final_yield)}.
        Scrap rate {ratioLabel(body.scrap_rate)}.
        Rework rate {ratioLabel(body.rework_rate)}.
      </p>
      {body.flags?.includes('dispositions_exceed_processed') && (
        <p role="status">The quality records do not fit the processed total, so the rates are not shown.</p>
      )}
      <h3 className="h5">Quantity by reason</h3>
      {(body.by_reason ?? []).length === 0 ? <p>No quality records match these filters.</p> : (
        <Table responsive>
          <caption>Quality quantity by reason and disposition</caption>
          <thead>
            <tr><th>Reason</th><th>Disposition</th><th>Quantity</th></tr>
          </thead>
          <tbody>
            {body.by_reason.map((row) => (
              <tr key={`${row.reason || 'none'}-${row.disposition}`}>
                <td>{row.name || 'No reason'}</td>
                <td>{dispositionLabel(row.disposition)}</td>
                <td>{row.quantity}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </section>
  )
}
