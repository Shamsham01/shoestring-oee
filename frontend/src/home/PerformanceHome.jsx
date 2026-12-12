import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import { saveStation } from '../operator/queue'
import FilterBar from '../dashboard/FilterBar'
import { LossChart, TrendChart } from './Charts'
import Figure from './Figure'
import { countWithUnit } from '../lib/uom'
import { costText, durationText, ratioText } from './format'
import { formatWhen } from '../operator/words'
import './home.css'

const PERIODS = [
  ['today', 'Today'],
  ['current_shift', 'Current shift'],
  ['last_7_days', 'Last 7 days'],
  ['last_30_days', 'Last 30 days'],
  ['custom', 'Custom range'],
]
const DEFAULT_PERIOD = 'today'
const MEASURES = [
  ['units', 'Units'],
  ['percent', '%'],
  ['cost', 'Cost'],
]

function readWindow(params) {
  const start = params.get('start') || ''
  const end = params.get('end') || ''
  const asked = params.get('period')
  const custom = asked === 'custom' || Boolean(start || end)
  const period = custom
    ? 'custom'
    : (PERIODS.some(([key]) => key === asked) ? asked : DEFAULT_PERIOD)
  return { period, start, end }
}

export default function PerformanceHome() {
  const [params, setParams] = useSearchParams()
  const [filtersOpen, setFiltersOpen] = useState(true)
  const { period, start, end } = readWindow(params)
  const measure = MEASURES.some(([key]) => key === params.get('measure')) ? params.get('measure') : 'units'
  const department = params.get('department') || ''
  const area = params.get('area') || ''
  const focus = params.get('workstation') || ''
  const familyId = params.get('product_family_id') || ''
  const productId = params.get('product_id') || ''
  const operationId = params.get('operation_id') || ''
  const customReady = period !== 'custom' || (Boolean(start) && Boolean(end))
  const catalogue = { product_id: productId, product_family_id: familyId, operation_id: operationId }
  const windowQuery = {
    period,
    start: period === 'custom' ? start : '',
    end: period === 'custom' ? end : '',
    ...catalogue,
  }

  const home = useQuery({
    queryKey: ['dashboard-home', period, start, end, department, area, familyId, productId, operationId],
    queryFn: ({ signal }) => api.dashboardHome({
      ...windowQuery, department, area,
    }, signal),
    enabled: customReady,
  })
  const chart = useQuery({
    queryKey: ['dashboard-charts', period, start, end, department, area, focus, familyId, productId, operationId],
    queryFn: ({ signal }) => api.dashboardCharts({
      ...windowQuery, department, area, workstation: focus,
    }, signal),
    enabled: customReady,
  })
  const live = useQuery({
    queryKey: ['dashboard-live', familyId, productId, operationId],
    queryFn: ({ signal }) => api.dashboardLive(catalogue, signal),
    refetchInterval: 30_000,
  })

  function setParam(name, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'workstation') next.delete('workstation')
    setParams(next)
  }

  function setPeriod(next) {
    const search = new URLSearchParams(params)
    if (next === DEFAULT_PERIOD) search.delete('period')
    else search.set('period', next)
    if (next !== 'custom') {
      search.delete('start')
      search.delete('end')
    }
    setParams(search)
  }

  function setDate(name, value) {
    const search = new URLSearchParams(params)
    search.set('period', 'custom')
    if (value) search.set(name, value)
    else search.delete(name)
    setParams(search)
  }

  function applyFilters(updates) {
    const search = new URLSearchParams(params)
    for (const [key, value] of Object.entries(updates)) {
      if (value) search.set(key, value)
      else search.delete(key)
    }
    setParams(search)
  }

  function clearFilter(key) {
    const search = new URLSearchParams(params)
    if (key === 'period') {
      search.delete('period')
      search.delete('start')
      search.delete('end')
    } else {
      search.delete(key)
      if ((key === 'start' || key === 'end') && !search.get('start') && !search.get('end')) {
        search.delete('period')
      }
    }
    setParams(search)
  }

  function resetFilters() {
    const search = new URLSearchParams()
    if (measure !== 'units') search.set('measure', measure)
    if (department) search.set('department', department)
    if (area) search.set('area', area)
    if (focus) search.set('workstation', focus)
    setParams(search)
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
  const updatedAt = body?.period?.as_of || (home.dataUpdatedAt ? new Date(home.dataUpdatedAt).toISOString() : '')
  return (
    <div className="home-page">
      <header className="ss-page-head">
        <div className="ss-page-head-title">
          <h1>Site performance</h1>
          <p className="ss-page-live">
            <span className="ov-live-dot" aria-hidden="true" />
            <span>Live</span>
            {updatedAt ? (
              <time dateTime={updatedAt}>· Updated {formatWhen(updatedAt)}</time>
            ) : (
              <span>· Waiting for the latest figures</span>
            )}
          </p>
        </div>
        <div className="ss-page-head-actions">
          <button
            type="button"
            aria-expanded={filtersOpen}
            aria-controls="home-filters"
            aria-label={filtersOpen ? 'Hide filters' : 'Show filters'}
            onClick={() => setFiltersOpen((current) => !current)}
          >
            Filters
            <span aria-hidden="true">{filtersOpen ? ' ▴' : ' ▾'}</span>
          </button>
          <button type="button" aria-label="Reset filters" onClick={resetFilters}>Reset</button>
          <a href={api.exportPath('home', {
            ...windowQuery, department, area,
          })} download>
            Download CSV
          </a>
        </div>
      </header>
      <p className="visually-hidden">
        Output, scrap, downtime, and OEE for this site.
        A missing input is shown as not available. It is not shown as 0%.
        The CSV uses the same filter and the same OEE definition as the table.
      </p>
      <FilterBar
        idPrefix="home"
        periodName="period"
        periods={PERIODS}
        period={period}
        defaultPeriod={DEFAULT_PERIOD}
        start={start}
        end={end}
        familyId={familyId}
        productId={productId}
        operationId={operationId}
        onPeriod={setPeriod}
        onDate={setDate}
        onChange={applyFilters}
        onReset={resetFilters}
        onClear={clearFilter}
        open={filtersOpen}
        onOpenChange={setFiltersOpen}
        showTools={false}
        trailing={(
          <div className="df-trailing">
            <span id="home-show-label">Show</span>
            <div className="home-switch" role="radiogroup" aria-labelledby="home-show-label">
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
          </div>
        )}
      />
      <div className="home-fit-body">
      <nav className="home-crumb" aria-label="Drill down">
        <button type="button" onClick={() => {
          const next = new URLSearchParams()
          if (period !== DEFAULT_PERIOD) next.set('period', period)
          if (start) next.set('start', start)
          if (end) next.set('end', end)
          if (familyId) next.set('product_family_id', familyId)
          if (productId) next.set('product_id', productId)
          if (operationId) next.set('operation_id', operationId)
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
      {period === 'custom' && !customReady && <p>Choose a start and end date.</p>}
      {home.isPending && customReady && <Loading label="Loading site performance" />}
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
      <section className="home-card home-charts" aria-labelledby="home-charts">
        <h2 id="home-charts">Trend and losses</h2>
        {chart.isPending && customReady && <Loading label="Loading charts" />}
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
