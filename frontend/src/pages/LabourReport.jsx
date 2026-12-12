import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button } from 'react-bootstrap'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'

const TABS = [
  { id: 'workstation', label: 'By workstation' },
  { id: 'product', label: 'By product' },
  { id: 'job', label: 'By job' },
]

function localDate(offsetDays) {
  const date = new Date()
  date.setDate(date.getDate() + offsetDays)
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

function defaultFilters() {
  return {
    from: localDate(-6),
    to: localDate(0),
    workstation_id: '',
    product_family_id: '',
    product_id: '',
  }
}

function figure(field) {
  if (!field) return '—'
  if (field.available) return field.amount ?? field.value
  if (field.reason === 'no_cost_set') return 'No cost set'
  if (field.reason === 'quality_incomplete') return 'Incomplete'
  if (field.reason === 'no_labour') return 'No labour'
  if (field.reason === 'no_good_units') return 'No good units'
  return field.reason_label || '—'
}

function count(value) {
  return value === null || value === undefined ? 'Incomplete' : String(value)
}

function MetricCells({ metrics }) {
  return (
    <>
      <td data-label="Labour minutes">{metrics.labour_minutes}</td>
      <td data-label="Good units">{count(metrics.good_units)}</td>
      <td data-label="Scrap and rework">{metrics.scrap_rework_units}</td>
      <td data-label="Units per labour hour">{figure(metrics.units_per_labour_hour)}</td>
      <td data-label="Labour cost">{figure(metrics.labour_cost)}</td>
      <td data-label="Total unit cost">{figure(metrics.total_unit_cost)}</td>
    </>
  )
}

function BreakdownTable({ captionId, caption, headers, rows, empty }) {
  return (
    <div className="adm-table-wrap" role="region" tabIndex={0} aria-labelledby={captionId}>
      <table className="adm-table">
        <caption id={captionId} className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            {headers.map((header) => <th key={header} scope="col">{header}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={headers.length}>{empty}</td>
            </tr>
          )}
          {rows}
        </tbody>
      </table>
    </div>
  )
}

export default function LabourReport() {
  const [draft, setDraft] = useState(defaultFilters)
  const [applied, setApplied] = useState(draft)
  const [rangeError, setRangeError] = useState('')
  const [tab, setTab] = useState('workstation')
  const report = useQuery({
    queryKey: ['labour-report', applied],
    queryFn: ({ signal }) => api.labourReport(applied, signal),
  })

  const options = report.data?.options
  const products = useMemo(() => {
    const rows = options?.products ?? []
    if (!draft.product_family_id) return rows
    return rows.filter((product) => product.family_id === draft.product_family_id)
  }, [options, draft.product_family_id])

  function update(field, value) {
    setDraft((current) => {
      const next = { ...current, [field]: value }
      if (field === 'product_family_id' && value) {
        const product = (options?.products ?? []).find((row) => row.id === current.product_id)
        if (product && product.family_id !== value) next.product_id = ''
      }
      return next
    })
  }

  function apply(event) {
    event.preventDefault()
    if (draft.from && draft.to && draft.to < draft.from) {
      setRangeError('The end date must be on or after the start date.')
      return
    }
    setRangeError('')
    setApplied(draft)
  }

  function clearFilters() {
    const next = defaultFilters()
    setDraft(next)
    setApplied(next)
    setRangeError('')
  }

  const summary = report.data?.summary
  const exportHref = api.labourExportPath(applied)

  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Labour productivity</h1>
        <p>
          Labour minutes are who was on the job. One person&apos;s overlapping time counts once.
          Two people on the same stretch both count. This is separate from OEE.
        </p>
      </header>

      <div className="adm-card" role="search">
        <form className="adm-filters" onSubmit={apply} noValidate>
          <label>
            From
            <input
              type="date"
              name="from"
              value={draft.from}
              onChange={(event) => update('from', event.target.value)}
            />
          </label>
          <label>
            To
            <input
              type="date"
              name="to"
              value={draft.to}
              aria-invalid={rangeError ? 'true' : undefined}
              aria-describedby={rangeError ? 'labour-range-error' : undefined}
              onChange={(event) => update('to', event.target.value)}
            />
          </label>
          <label>
            Workstation
            <select
              name="workstation_id"
              value={draft.workstation_id}
              onChange={(event) => update('workstation_id', event.target.value)}
            >
              <option value="">All workstations</option>
              {(options?.workstations ?? []).map((station) => (
                <option key={station.id} value={station.id}>{station.code} — {station.name}</option>
              ))}
            </select>
          </label>
          <label>
            Product family
            <select
              name="product_family_id"
              value={draft.product_family_id}
              onChange={(event) => update('product_family_id', event.target.value)}
            >
              <option value="">All families</option>
              {(options?.families ?? []).map((family) => (
                <option key={family.id} value={family.id}>{family.code} — {family.name}</option>
              ))}
            </select>
          </label>
          <label>
            Product
            <select
              name="product_id"
              value={draft.product_id}
              onChange={(event) => update('product_id', event.target.value)}
            >
              <option value="">All products</option>
              {products.map((product) => (
                <option key={product.id} value={product.id}>{product.code} — {product.name}</option>
              ))}
            </select>
          </label>
          <div className="adm-filter-actions">
            <Button type="submit">Apply</Button>
            <Button type="button" variant="outline-secondary" onClick={clearFilters}>Clear</Button>
          </div>
        </form>
        <div className="adm-filter-actions">
          <a className="btn btn-outline-primary" href={exportHref}>Export CSV</a>
        </div>
        {rangeError && <p id="labour-range-error" role="alert">{rangeError}</p>}
        {options?.products_truncated && (
          <p className="adm-lead">The product list shows the first 200 active products.</p>
        )}
      </div>

      {report.isPending && <Loading label="Loading labour report" />}
      <ErrorAlert error={report.error} onRetry={() => report.refetch()} title="Labour report failed" />

      {summary && (
        <>
          {report.data.scope_reason && (
            <Alert variant="warning">{report.data.scope_reason_label}</Alert>
          )}
          {summary.open_intervals > 0 && (
            <p className="adm-lead">
              {summary.open_intervals}
              {' '}
              open participation
              {' '}
              {summary.open_intervals === 1 ? 'interval is' : 'intervals are'}
              {' '}
              counted up to now.
            </p>
          )}
          <dl className="adm-kpis">
            <div className="adm-kpi">
              <dt>Labour minutes</dt>
              <dd>
                {summary.labour_minutes}
                <small>{summary.elapsed_minutes} elapsed</small>
              </dd>
            </div>
            <div className="adm-kpi">
              <dt>Good units</dt>
              <dd>{count(summary.good_units)}</dd>
            </div>
            <div className="adm-kpi">
              <dt>Scrap and rework</dt>
              <dd>
                {summary.scrap_rework_units}
                <small>{summary.scrap_units} scrap, {summary.rework_units} rework</small>
              </dd>
            </div>
            <div className="adm-kpi">
              <dt>Units per labour hour</dt>
              <dd>{figure(summary.units_per_labour_hour)}</dd>
            </div>
            <div className="adm-kpi">
              <dt>Minutes per good unit</dt>
              <dd>{figure(summary.labour_minutes_per_good_unit)}</dd>
            </div>
            <div className="adm-kpi">
              <dt>Labour cost</dt>
              <dd>{figure(summary.labour_cost)}</dd>
            </div>
            <div className="adm-kpi">
              <dt>Material cost</dt>
              <dd>{figure(summary.material_cost)}</dd>
            </div>
            <div className="adm-kpi">
              <dt>Total unit cost</dt>
              <dd>{figure(summary.total_unit_cost)}</dd>
            </div>
          </dl>

          <section className="adm-card" aria-labelledby="labour-breakdowns">
            <h2 id="labour-breakdowns">Breakdowns</h2>
            <div className="adm-tabs" role="tablist" aria-label="Labour breakdowns">
              {TABS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  id={`labour-tab-${item.id}`}
                  aria-selected={tab === item.id}
                  aria-controls={`labour-panel-${item.id}`}
                  className={tab === item.id ? 'btn btn-primary' : 'btn btn-outline-secondary'}
                  onClick={() => setTab(item.id)}
                >
                  {item.label}
                </button>
              ))}
            </div>

            {tab === 'workstation' && (
              <div role="tabpanel" id="labour-panel-workstation" aria-labelledby="labour-tab-workstation">
                <BreakdownTable
                  captionId="labour-workstation-caption"
                  caption="Labour by workstation"
                  headers={['Workstation', 'Labour minutes', 'Good units', 'Scrap and rework', 'Units per labour hour', 'Labour cost', 'Total unit cost']}
                  empty="No labour or quantities in this range."
                  rows={report.data.by_workstation.map((row) => (
                    <tr key={row.workstation.id}>
                      <th scope="row" data-label="Workstation">{row.workstation.code}</th>
                      <MetricCells metrics={row.metrics} />
                    </tr>
                  ))}
                />
              </div>
            )}

            {tab === 'product' && (
              <div role="tabpanel" id="labour-panel-product" aria-labelledby="labour-tab-product">
                <BreakdownTable
                  captionId="labour-product-caption"
                  caption="Labour by product and operation"
                  headers={['Product', 'Operation', 'Labour minutes', 'Good units', 'Scrap and rework', 'Units per labour hour', 'Labour cost', 'Total unit cost']}
                  empty="No labour or quantities in this range."
                  rows={report.data.by_product_operation.map((row) => (
                    <tr key={`${row.product.id}-${row.operation.id}`}>
                      <th scope="row" data-label="Product">{row.product.code}</th>
                      <td data-label="Operation">{row.operation.code}</td>
                      <MetricCells metrics={row.metrics} />
                    </tr>
                  ))}
                />
              </div>
            )}

            {tab === 'job' && (
              <div role="tabpanel" id="labour-panel-job" aria-labelledby="labour-tab-job">
                <BreakdownTable
                  captionId="labour-job-caption"
                  caption="Labour by job"
                  headers={['Job', 'Order', 'Product', 'Labour minutes', 'Good units', 'Scrap and rework', 'Units per labour hour', 'Labour cost', 'Total unit cost']}
                  empty="No labour or quantities in this range."
                  rows={report.data.by_job.map((row) => (
                    <tr key={row.job.id}>
                      <th scope="row" data-label="Job">{row.job.job_number}</th>
                      <td data-label="Order">{row.order?.order_number || '—'}</td>
                      <td data-label="Product">{row.product?.code || '—'}</td>
                      <MetricCells metrics={row.metrics} />
                    </tr>
                  ))}
                />
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
