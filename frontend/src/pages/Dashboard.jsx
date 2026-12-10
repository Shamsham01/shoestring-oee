import { useState } from 'react'
import { Alert, Button, Form, Table } from 'react-bootstrap'
import { useQuery } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { hasAnyRole, ROLES } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { durationLabel, formatWhen } from '../operator/words'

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
  const [draft, setDraft] = useState({
    workstation: '', reason: '', jobNumber: '', from: '', to: '',
  })
  const [applied, setApplied] = useState({})
  const [filterError, setFilterError] = useState('')

  const stations = useQuery({
    queryKey: ['stations', 'summary'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
    enabled: canReview,
  })
  const reasons = useQuery({
    queryKey: ['reasons', 'PAUSE', 'summary'],
    queryFn: ({ signal }) => api.reasons(signal),
    enabled: canReview,
  })
  const summary = useQuery({
    queryKey: ['interruption-summary', applied],
    queryFn: ({ signal }) => api.interruptionSummary(applied, signal),
    enabled: canReview,
  })
  const list = useQuery({
    queryKey: ['interruptions', 'summary', applied],
    queryFn: ({ signal }) => api.interruptions({ ...applied, page_size: 20 }, signal),
    enabled: canReview,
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
        <h1>Recorded interruptions</h1>
        <p>A supervisor reviews recorded interruptions. This sign-in cannot open them.</p>
      </>
    )
  }

  const body = summary.data
  const rows = pageRows(list.data)
  const count = (body?.by_reason ?? []).reduce((total, row) => total + row.count, 0)
  const open = (body?.data_quality?.ONGOING ?? 0) + (body?.data_quality?.ONGOING_UNCLASSIFIED ?? 0)

  return (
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
                <td>{row.job_number}</td>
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
  )
}
