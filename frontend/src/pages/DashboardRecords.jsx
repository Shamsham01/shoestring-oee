import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Button, Form, Table } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { hasAnyRole, ROLES } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { LossChart, TrendChart } from '../home/Charts'
import { LivePanel } from '../home/PerformanceHome'
import '../home/home.css'
import { dispositionLabel, durationLabel, formatWhen, goodByDefault, ratioLabel } from '../operator/words'
import { randomId } from '../lib/uuid'

const REVIEWERS = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]

function localToIso(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toISOString()
}

export default function DashboardRecords() {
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
    <div className="screen-fit records-page" data-testid="screen-fit">
      <p className="mb-0">
        <Link to="/dashboard">Live overview</Link>
        {canReview && <> · <Link to="/interruptions/unexplained">Unexplained idle time</Link></>}
      </p>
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
        <Button
          type="button"
          role="tab"
          className="ss-touch"
          aria-selected={view === 'learning'}
          variant={view === 'learning' ? 'primary' : 'outline-primary'}
          onClick={() => setView('learning')}
        >
          Target Learning
        </Button>
        <Button
          type="button"
          role="tab"
          className="ss-touch"
          aria-selected={view === 'trends'}
          variant={view === 'trends' ? 'primary' : 'outline-primary'}
          onClick={() => setView('trends')}
        >
          Trends and losses
        </Button>
      </div>
      <div className="records-scroll">
      {view === 'trends' ? <TrendsBoard /> : view === 'learning' ? <LearningBoard /> : view === 'quality' ? <QualityBoard /> : (
    <>
      <h1>Recorded interruptions</h1>
      <p>
        Operator-coded unplanned downtime counts against availability immediately.
        Uncoded pauses and planned reasons stay unverified until confirmed; a planned reason does not remove time by itself.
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
      </div>
    </div>
  )
}

function TrendsBoard() {
  const [period, setPeriod] = useState('today')
  const [station, setStation] = useState('')
  const stations = useQuery({
    queryKey: ['stations', 'trends'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
  })
  const chart = useQuery({
    queryKey: ['dashboard-charts', 'tab', period, station],
    queryFn: ({ signal }) => api.dashboardCharts({ period, workstation: station }, signal),
  })
  const recorded = useQuery({
    queryKey: ['dashboard-live', 'tab'],
    queryFn: ({ signal }) => api.dashboardLive(signal),
  })
  return (
    <>
      <h1>Trends and losses</h1>
      <p>OEE for each slice comes from the engine. Recorded downtime and scrap are counts, not an Availability figure.</p>
      <div className="home-controls">
        <fieldset>
          <legend>Period</legend>
          <div className="home-switch">
            {[['today', 'Today'], ['current_shift', 'Current shift'], ['last_7_days', 'Last 7 days']].map(([key, label]) => (
              <label key={key}>
                <input type="radio" name="dash-period" value={key} checked={period === key} onChange={() => setPeriod(key)} />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="home-export">
          <a className="home-download" href={api.exportPath('charts', { period, workstation: station })} download>
            Download CSV
          </a>
          <p className="home-note">Same filter. Each row is the OEE engine for that slice.</p>
        </div>
      </div>
      <label className="home-focus">
        Workstation
        <select value={station} onChange={(event) => setStation(event.target.value)}>
          <option value="">Whole site</option>
          {pageRows(stations.data).map((row) => (
            <option key={row.id} value={row.id}>{row.name}</option>
          ))}
        </select>
      </label>
      {chart.isPending && <Loading label="Loading trends" />}
      {chart.error && <ErrorAlert error={chart.error} onRetry={() => chart.refetch()} />}
      {chart.data && (
        <>
          <TrendChart points={chart.data.trend || []} />
          <LossChart losses={chart.data.losses} />
        </>
      )}
      <LivePanel live={recorded} />
    </>
  )
}

const INFO_FLAGS = new Set([
  'no_calendar_exclusion', 'uncertain_shift_attribution', 'crosses_shift',
  'unclosed_rework', 'staffing_split',
])

function staffingLabel(value) {
  if (value === 'ONE') return 'One operator'
  if (value === 'TWO_OR_MORE') return 'Two or more operators'
  if (value === 'UNSTAFFED') return 'No operator recorded'
  return value
}

function cycleLabel(seconds) {
  if (seconds === null || seconds === undefined || seconds === '') return 'No rolling value'
  return `${seconds} s`
}

function LearningBoard() {
  const client = useQueryClient()
  const review = useQuery({
    queryKey: ['learning-review'],
    queryFn: ({ signal }) => api.learningReview(signal),
  })
  const approve = useMutation({
    mutationFn: (proposalId) => api.approveProposal(proposalId, randomId()),
    onSuccess: () => client.invalidateQueries({ queryKey: ['learning-review'] }),
  })
  const reviewFlag = useMutation({
    mutationFn: ({ id, flag, decision }) => api.reviewObservation(
      id, { flag, decision, reason: '' }, randomId()),
    onSuccess: () => client.invalidateQueries({ queryKey: ['learning-review'] }),
  })
  if (review.isPending) return <Loading label="Loading Target Learning" />
  if (review.error) return <ErrorAlert error={review.error} onRetry={() => review.refetch()} />
  const body = review.data
  return (
    <>
      <h1>Target Learning</h1>
      <p>
        The first standard for an article activates automatically once there are
        {' '}{body.min_observations} valid observations for that staffing arrangement.
        A supervisor still approves later recalibration proposals. The numbers below are cycle
        times for that article.
      </p>
      <ul className="learn-bars" aria-label="Articles in learning">
        {(body.standards || []).map((row) => (
          <li key={`${row.product_code}-${row.operation_name}-${row.assembly_area}-${row.staffing_arrangement}-bar`}>
            <span className="ss-mono">{row.product_code}</span>
            <span>{row.operation_name}</span>
            <progress
              value={Math.min(row.valid_observations, row.min_observations)}
              max={row.min_observations || 1}
              aria-label={`${row.product_code} ${row.valid_observations} valid of ${row.min_observations} required`}
            />
            <span>{row.valid_observations} valid, {row.min_observations} required</span>
            <span>
              {row.approved_cycle_seconds
                ? 'Approved'
                : row.proposal_id
                  ? 'Awaiting recalibration approval'
                  : 'In learning'}
            </span>
          </li>
        ))}
      </ul>
      {approve.error && <ErrorAlert error={approve.error} />}
      {reviewFlag.error && <ErrorAlert error={reviewFlag.error} />}
      <Table responsive bordered>
        <caption className="visually-hidden">Proposed and approved cycle times</caption>
        <thead>
          <tr>
            <th>Article</th>
            <th>Staffing</th>
            <th>Valid observations</th>
            <th>Rolling cycle time</th>
            <th>Approved cycle time</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {(body.standards || []).map((row) => (
            <tr key={`${row.product_code}-${row.operation_name}-${row.assembly_area}-${row.staffing_arrangement}`}>
              <td>
                {row.product_code} · {row.operation_name}
                {row.assembly_area ? ` · ${row.assembly_area}` : ''}
                {row.learning_mode && <div>Learning mode</div>}
              </td>
              <td>{staffingLabel(row.staffing_arrangement)}</td>
              <td>{row.valid_observations} of {row.min_observations}</td>
              <td>{row.rolling_cycle_seconds == null ? 'No rolling value' : cycleLabel(row.rolling_cycle_seconds)}</td>
              <td>
                {row.approved_cycle_seconds == null
                  ? (row.valid_observations >= row.min_observations
                    ? 'Activates automatically at threshold'
                    : 'None approved')
                  : cycleLabel(row.approved_cycle_seconds)}
              </td>
              <td>
                {row.proposal_id ? (
                  <Button
                    type="button"
                    className="ss-touch"
                    onClick={() => approve.mutate(row.proposal_id)}
                    disabled={approve.isPending}
                  >
                    Approve recalibration
                  </Button>
                ) : row.approved_cycle_seconds
                  ? 'Standard active'
                  : 'Collecting observations'}
              </td>
            </tr>
          ))}
          {(body.standards || []).length === 0 && (
            <tr><td colSpan={6}>No observations have been stored yet.</td></tr>
          )}
        </tbody>
      </Table>
      <h2>Recent observations</h2>
      <Table responsive bordered>
        <thead>
          <tr>
            <th>When</th>
            <th>Job</th>
            <th>Quantity</th>
            <th>Productive seconds</th>
            <th>Flags</th>
          </tr>
        </thead>
        <tbody>
          {(body.observations || []).map((row) => (
            <tr key={row.id}>
              <td>{formatWhen(row.occurred_at)}</td>
              <td>{row.job_number}</td>
              <td>{row.completed_quantity}</td>
              <td>{row.productive_seconds}</td>
              <td>
                {(row.flags || []).length === 0 && 'None'}
                {(row.flags || []).map((flag) => (
                  <div key={flag}>
                    <span>{flag}</span>
                    {!INFO_FLAGS.has(flag) && (
                      <>
                        <Button type="button" className="ss-touch ms-2" variant="outline-primary" onClick={() => reviewFlag.mutate({ id: row.id, flag, decision: 'ACCEPTED' })}>
                          Accept {flag}
                        </Button>
                        <Button type="button" className="ss-touch ms-2" variant="outline-secondary" onClick={() => reviewFlag.mutate({ id: row.id, flag, decision: 'REJECTED' })}>
                          Reject {flag}
                        </Button>
                      </>
                    )}
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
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
