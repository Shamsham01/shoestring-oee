import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import { saveStation } from '../operator/queue'
import { LossChart, TrendChart } from './Charts'
import Figure from './Figure'
import { countWithUnit } from '../lib/uom'
import { costText, durationText, ratioText } from './format'
import './home.css'

const PERIODS = [
  ['today', 'Today'],
  ['current_shift', 'Current shift'],
  ['last_7_days', 'Last 7 days'],
]
const MEASURES = [
  ['units', 'Units'],
  ['percent', '%'],
  ['cost', 'Cost'],
]

export default function PerformanceHome() {
  const [params, setParams] = useSearchParams()
  const period = PERIODS.some(([key]) => key === params.get('period')) ? params.get('period') : 'today'
  const measure = MEASURES.some(([key]) => key === params.get('measure')) ? params.get('measure') : 'units'
  const department = params.get('department') || ''
  const area = params.get('area') || ''
  const focus = params.get('workstation') || ''

  const home = useQuery({
    queryKey: ['dashboard-home', period, department, area],
    queryFn: ({ signal }) => api.dashboardHome({ period, department, area }, signal),
  })
  const chart = useQuery({
    queryKey: ['dashboard-charts', period, department, area, focus],
    queryFn: ({ signal }) => api.dashboardCharts({
      period, department, area, workstation: focus,
    }, signal),
  })
  const live = useQuery({
    queryKey: ['dashboard-live'],
    queryFn: ({ signal }) => api.dashboardLive(signal),
    refetchInterval: 30_000,
  })

  function setParam(name, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'workstation') next.delete('workstation')
    setParams(next)
  }

  function drill(row) {
    const next = new URLSearchParams(params)
    next.delete('workstation')
    if (row.kind === 'department') {
      next.set('department', row.unassigned ? 'none' : row.id)
      next.delete('area')
    } else if (row.kind === 'area') {
      next.set('area', row.unassigned ? 'none' : row.id)
    }
    setParams(next)
  }

  const body = home.data
  return (
    <div className="home-page">
      <header className="home-intro">
        <h1>Site performance</h1>
        <p>
          Output, scrap, downtime, and OEE for this site.
          A missing input is shown as not available. It is not shown as 0%.
        </p>
      </header>
      <div className="home-controls">
        <fieldset>
          <legend>Period</legend>
          <div className="home-switch">
            {PERIODS.map(([key, label]) => (
              <label key={key}>
                <input
                  type="radio"
                  name="period"
                  value={key}
                  checked={period === key}
                  onChange={() => setParam('period', key === 'today' ? '' : key)}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend>Show</legend>
          <div className="home-switch" aria-label="Units, percent, or cost">
            {MEASURES.map(([key, label]) => (
              <label key={key}>
                <input
                  type="radio"
                  name="measure"
                  value={key}
                  checked={measure === key}
                  onChange={() => setParam('measure', key === 'units' ? '' : key)}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="home-export">
          <a className="home-download" href={api.exportPath('home', { period, department, area })} download>
            Download CSV
          </a>
          <p className="home-note">Same filter and the same OEE definition as the table.</p>
        </div>
      </div>
      <div className="home-fit-body">
      <nav className="home-crumb" aria-label="Drill down">
        <button type="button" onClick={() => {
          const next = new URLSearchParams()
          if (period !== 'today') next.set('period', period)
          if (measure !== 'units') next.set('measure', measure)
          setParams(next)
        }}>
          Site
        </button>
        {body?.drill?.department && (
          <>
            <span aria-hidden="true">/</span>
            <button type="button" onClick={() => {
              const next = new URLSearchParams(params)
              next.delete('area')
              next.delete('workstation')
              setParams(next)
            }}>
              {body.drill.department.name}
            </button>
          </>
        )}
        {body?.drill?.area && (
          <>
            <span aria-hidden="true">/</span>
            <span>{body.drill.area.name}</span>
          </>
        )}
      </nav>
      {home.isPending && <Loading label="Loading site performance" />}
      {home.error && <ErrorAlert error={home.error} onRetry={() => home.refetch()} />}
      {body?.empty_reason && (
        <p className="home-missing" role="status">
          <span className="home-missing-primary">Not available</span>
          <span className="home-missing-detail">{body.empty_reason_label}</span>
        </p>
      )}
      {body && !body.empty_reason && (
        <PerformanceTable body={body} measure={measure} onDrill={drill} />
      )}
      <section className="home-card" aria-labelledby="home-charts">
        <h2 id="home-charts">Trend and losses</h2>
        {chart.isPending && <Loading label="Loading charts" />}
        {chart.error && <ErrorAlert error={chart.error} onRetry={() => chart.refetch()} />}
        {chart.data && (
          <>
            <p className="home-note">
              {chart.data.scope?.name}. Each point is the OEE engine for that slice of {chart.data.period?.label?.toLowerCase()}.
            </p>
            {body?.level === 'workstation' && (body.rows || []).some((row) => row.workstation) && (
              <label className="home-focus">
                Workstation
                <select value={focus} onChange={(event) => setParam('workstation', event.target.value)}>
                  <option value="">This assembly area</option>
                  {body.rows.filter((row) => row.workstation).map((row) => (
                    <option key={row.workstation.id} value={row.workstation.id}>{row.name}</option>
                  ))}
                </select>
              </label>
            )}
            <TrendChart points={chart.data.trend || []} />
            <LossChart losses={chart.data.losses} />
          </>
        )}
      </section>
      <LivePanel live={live} />
      </div>
    </div>
  )
}

function PerformanceTable({ body, measure, onDrill }) {
  const columns = columnsFor(measure)
  const rows = body.rows || []
  return (
    <div className="home-table-wrap" tabIndex={0} role="region" aria-labelledby="home-caption">
      <table className="home-table">
        <caption id="home-caption">
          {body.period?.label} by {body.level === 'workstation' ? 'workstation' : body.level === 'area' ? 'assembly area' : 'department'}.
          {measure === 'cost' ? ' Costs are blank when a price is not set.' : ''}
        </caption>
        <thead>
          <tr>
            <th scope="col">Name</th>
            {columns.map((column) => <th scope="col" key={column.key}>{column.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr><td colSpan={columns.length + 1}>Nothing is recorded in this group.</td></tr>
          )}
          {rows.map((row) => (
            <tr key={`${row.kind}-${row.id || row.name}`}>
              <th scope="row" data-label="Name">
                <RowName row={row} onDrill={onDrill} />
              </th>
              {columns.map((column) => (
                <td key={column.key} data-label={column.label}>
                  <Figure figure={column.figure(row)} />
                </td>
              ))}
            </tr>
          ))}
          {body.totals && (
            <tr className="home-total">
              <th scope="row" data-label="Name">Total</th>
              {columns.map((column) => (
                <td key={column.key} data-label={column.label}>
                  <Figure figure={column.figure(body.totals)} />
                </td>
              ))}
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}

function RowName({ row, onDrill }) {
  if (row.kind === 'workstation' && row.workstation) {
    return (
      <Link
        to="/operator"
        className="ss-mono"
        onClick={() => saveStation(localStorage, row.workstation)}
      >
        {row.name}
      </Link>
    )
  }
  if (row.kind === 'department' || row.kind === 'area') {
    return (
      <button type="button" className="home-drill" onClick={() => onDrill(row)}>
        {row.name}
      </button>
    )
  }
  return row.name
}

function columnsFor(measure) {
  if (measure === 'percent') {
    return [
      ['oee', 'OEE', (row) => ratioText(row.oee)],
      ['availability', 'Availability', (row) => ratioText(row.availability)],
      ['performance', 'Performance', (row) => ratioText(row.performance)],
      ['quality', 'Quality', (row) => ratioText(row.quality)],
      ['scrap_percent', 'Scrap', (row) => ratioText(row.scrap_percent)],
    ].map(([key, label, figure]) => ({ key, label, figure }))
  }
  if (measure === 'cost') {
    return [
      ['output_value', 'Output value', (row) => costText(row.costs?.output_value)],
      ['potential_sales', 'Potential sales', (row) => costText(row.costs?.potential_sales)],
      ['scrap_cost', 'Scrap cost', (row) => costText(row.costs?.scrap_cost)],
      ['downtime_cost', 'Downtime cost', (row) => costText(row.costs?.downtime_cost)],
    ].map(([key, label, figure]) => ({ key, label, figure }))
  }
  return [
    ['output', 'Output', (row) => countWithUnit(row.counts, 'output')],
    ['scrap', 'Scrap', (row) => countWithUnit(row.counts, 'scrap')],
    ['downtime', 'Downtime', (row) => durationText(row.counts?.downtime_seconds, row.counts?.reason_label)],
  ].map(([key, label, figure]) => ({ key, label, figure }))
}

export function LivePanel({ live }) {
  return (
    <section className="home-card" aria-labelledby="live-now">
      <h2 id="live-now">Recorded now</h2>
      <p className="home-note">Job and interruption state only. This panel does not show OEE.</p>
      {live.isPending && <Loading label="Loading recorded state" />}
      {live.error && <ErrorAlert error={live.error} onRetry={() => live.refetch()} />}
      {live.data && (
        <ul className="home-live">
          {(live.data.rows || []).length === 0 && <li>No workstations are active.</li>}
          {(live.data.rows || []).map((row) => (
            <li key={row.workstation.id}>
              <span className="ss-mono">{row.workstation.code}</span>
              <span>{row.workstation.name}</span>
              <LiveState row={row} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function LiveState({ row }) {
  if (!row.job_number) return <StatusBadge tone="idle">Idle</StatusBadge>
  if (row.session_state === 'PAUSED') {
    return (
      <span className="home-live-state">
        <StatusBadge tone="warning">Paused</StatusBadge>
        <span className="ss-mono">{row.job_number}</span>
        <span>{row.open_interruption?.reason_name || 'No reason recorded'}</span>
      </span>
    )
  }
  return (
    <span className="home-live-state">
      <StatusBadge tone="good">Running</StatusBadge>
      <span className="ss-mono">{row.job_number}</span>
      <span>
        {row.processed == null
          ? 'Quantity not recorded'
          : `${row.processed} ${row.unit_of_measure || 'pcs'} processed`}
      </span>
    </span>
  )
}
