import { useRef, useState } from 'react'
import { Alert } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { IconInfo } from '../components/icons'
import { randomId } from '../lib/uuid'

const COUNTS = [
  ['errors', 'Errors', 'error'],
  ['warnings', 'Warnings', 'warning'],
  ['created', 'New orders', 'good'],
  ['updated', 'Updates', 'info'],
  ['unchanged', 'Unchanged', 'idle'],
  ['jobs_created', 'Jobs planned', 'info'],
  ['jobs_updated', 'Jobs updated', 'info'],
  ['cancelled', 'Cancelled', 'warning'],
]

const ROW_KINDS = [
  ['errors', 'Error'],
  ['warnings', 'Warning'],
  ['new', 'New'],
  ['updates', 'Update'],
  ['unchanged', 'Unchanged'],
]

function fileIdentity(file) {
  return `${file.name}\0${file.size}\0${file.lastModified}`
}

function formatSize(bytes) {
  if (!Number.isFinite(bytes)) return ''
  if (bytes < 1024) return `${bytes} B`
  const kb = bytes / 1024
  if (kb < 1024) return `${Math.max(1, Math.round(kb))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function stepState(n, { file, preview, outcome }) {
  if (outcome) return 'done'
  if (preview) {
    if (n < 3) return 'done'
    if (n === 3) return 'current'
    return 'todo'
  }
  if (file) {
    if (n === 1) return 'done'
    if (n === 2) return 'current'
    return 'todo'
  }
  return n === 1 ? 'current' : 'todo'
}

function StepMark({ n, state }) {
  return (
    <span className={`adm-step-mark is-${state}`} aria-hidden="true">
      {state === 'done' ? (
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="M5 12.5l4.2 4.2L19 7.5" />
        </svg>
      ) : n}
    </span>
  )
}

function Counts({ preview }) {
  return (
    <div className="adm-counts" data-testid="schedule-counts">
      {COUNTS.map(([key, label, tone]) => (
        <table key={key} className={`adm-count is-${tone}`}>
          <tbody>
            <tr>
              <th scope="row">{label}</th>
              <td>{preview[key] ?? 0}</td>
            </tr>
          </tbody>
        </table>
      ))}
    </div>
  )
}

function previewRows(preview) {
  const samples = preview.samples || {}
  const rows = []
  ROW_KINDS.forEach(([kind, status]) => {
    ;(samples[kind] || []).forEach((item, index) => {
      rows.push({
        ...item,
        status,
        key: `${kind}-${item.row ?? 'file'}-${index}`,
      })
    })
  })
  return rows
}

function cell(value) {
  if (value == null || value === '') return '—'
  return String(value)
}

function jobLabel(action) {
  if (action === 'create') return 'Plan a job'
  if (action === 'update') return 'Update job'
  if (action === 'none') return 'Leave jobs'
  return '—'
}

function detail(row) {
  if (row.message) return row.message
  if (Array.isArray(row.changes) && row.changes.length > 0) return row.changes.join(', ')
  return '—'
}

function PreviewResult({ preview }) {
  const rows = previewRows(preview)
  return (
    <section className="adm-card adm-preview" aria-labelledby="schedule-preview-title" data-testid="schedule-preview">
      <h2 id="schedule-preview-title">Preview result</h2>
      <Counts preview={preview} />
      {!preview.committable && (
        <p className="adm-note">This file will not be imported. Fix every error, then preview again.</p>
      )}
      {rows.length > 0 && (
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="schedule-preview-title">
          <table className="adm-table" data-testid="schedule-preview-table">
            <caption className="visually-hidden">Schedule preview rows</caption>
            <thead>
              <tr>
                <th scope="col">Row</th>
                <th scope="col">Status</th>
                <th scope="col">Order</th>
                <th scope="col">Item</th>
                <th scope="col">Quantity</th>
                <th scope="col">Operation</th>
                <th scope="col">Workstation</th>
                <th scope="col">Job</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td className="ss-mono">{row.row ?? '—'}</td>
                  <th scope="row">{row.status}</th>
                  <td className="ss-mono">{cell(row.order_number)}</td>
                  <td className="ss-mono">{cell(row.item_number)}</td>
                  <td className="ss-mono">{cell(row.planned_quantity)}</td>
                  <td className="ss-mono">{cell(row.operation)}</td>
                  <td className="ss-mono">{cell(row.workstation)}</td>
                  <td>{jobLabel(row.job)}</td>
                  <td>{detail(row)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function statusLabel(status) {
  if (status === 'completed') return 'Completed'
  if (status === 'rejected') return 'Rejected'
  return status
}

function historyTone(status) {
  if (status === 'completed') return 'good'
  if (status === 'rejected') return 'error'
  return 'idle'
}

function History({ history }) {
  const rows = pageRows(history.data)
  return (
    <section className="adm-card" aria-labelledby="schedule-history-title">
      <div className="adm-section-head">
        <h2 id="schedule-history-title">Schedule import history</h2>
        <a href="/django-admin/orders/scheduleimport/">Open in Django admin</a>
      </div>
      {history.isPending && <Loading label="Loading schedule import history" />}
      {history.error && <ErrorAlert error={history.error} onRetry={history.refetch} />}
      {history.data && (
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="schedule-history-title">
          <table className="adm-table" data-testid="schedule-history">
            <caption>
              {history.data.count} import{history.data.count === 1 ? '' : 's'}. The file itself is not stored.
            </caption>
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col">Status</th>
                <th scope="col">New</th>
                <th scope="col">Updated</th>
                <th scope="col">Errors</th>
                <th scope="col">By</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={6}>No schedule imports yet.</td></tr>
              )}
              {rows.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className="ss-mono">{row.file_name}</th>
                  <td>
                    <span className={`ss-badge ss-badge-${historyTone(row.status)}`}>{statusLabel(row.status)}</span>
                  </td>
                  <td>{row.created}</td>
                  <td>{row.updated}</td>
                  <td>{row.errors}</td>
                  <td>{row.imported_by}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export default function ScheduleImport({ onImported }) {
  const confirmKey = useRef({ identity: '', key: '' })
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [outcome, setOutcome] = useState(null)
  const client = useQueryClient()
  const history = useQuery({
    queryKey: ['schedule-imports'],
    queryFn: ({ signal }) => api.scheduleImports(signal),
  })

  function selectFile(event) {
    const next = event.target.files?.[0] ?? null
    setFile(next)
    setPreview(null)
    setOutcome(null)
  }

  function keyFor(selected) {
    const identity = fileIdentity(selected)
    if (confirmKey.current.identity !== identity) {
      confirmKey.current = { identity, key: randomId() }
    }
    return confirmKey.current.key
  }

  const previewFile = useMutation({
    mutationFn: (selected) => api.schedulePreview(selected),
    onSuccess: (data) => {
      setPreview(data)
      setOutcome(null)
    },
  })

  const commitFile = useMutation({
    mutationFn: (selected) => api.scheduleCommit(selected, keyFor(selected)),
    onSuccess: (data) => {
      setPreview(data)
      setOutcome(data.replayed ? 'already' : 'imported')
      client.invalidateQueries({ queryKey: ['schedule-imports'] })
      client.invalidateQueries({ queryKey: ['orders'] })
      client.invalidateQueries({ queryKey: ['order'] })
      onImported?.()
    },
    onError: (error) => {
      if (error?.details?.samples) setPreview(error.details)
    },
  })

  const steps = [1, 2, 3, 4].map((n) => stepState(n, { file, preview, outcome }))

  return (
    <div data-testid="schedule-import">
      <section className="adm-card" aria-labelledby="schedule-import-title">
        <h2 id="schedule-import-title">Import schedule CSV</h2>
        <p className="adm-lead">Follow the four steps. Nothing is saved until you import.</p>
        <ol className="adm-steps" role="list">
          <li className={`adm-step is-${steps[0]}`} aria-current={steps[0] === 'current' ? 'step' : undefined}>
            <StepMark n={1} state={steps[0]} />
            <h3>{steps[0] === 'done' && <span className="visually-hidden">Done: </span>}Download template</h3>
            <p>Get the CSV template with the correct columns.</p>
            <a className="btn btn-outline-secondary" href="/api/v1/orders/schedule/template/" data-testid="schedule-template">
              Download template
            </a>
          </li>
          <li className={`adm-step is-${steps[1]}`} aria-current={steps[1] === 'current' ? 'step' : undefined}>
            <StepMark n={2} state={steps[1]} />
            <h3>{steps[1] === 'done' && <span className="visually-hidden">Done: </span>}Choose file</h3>
            <label htmlFor="schedule-file">Schedule file</label>
            <input
              id="schedule-file"
              data-testid="schedule-file"
              type="file"
              accept=".csv,text/csv"
              onChange={selectFile}
              aria-describedby="schedule-file-help"
            />
            <p id="schedule-file-help">
              {file ? <span className="ss-mono">{file.name}</span> : 'Choose a .csv schedule file.'}
              {file ? ` · ${formatSize(file.size)}` : ''}
            </p>
          </li>
          <li className={`adm-step is-${steps[2]}`} aria-current={steps[2] === 'current' ? 'step' : undefined}>
            <StepMark n={3} state={steps[2]} />
            <h3>{steps[2] === 'done' && <span className="visually-hidden">Done: </span>}Preview</h3>
            <p>Check each row before anything is saved.</p>
            <button
              type="button"
              className="btn btn-outline-secondary"
              data-testid="schedule-preview-button"
              disabled={!file || previewFile.isPending}
              onClick={() => previewFile.mutate(file)}
            >
              {preview ? 'Preview again' : 'Preview'}
            </button>
          </li>
          <li className={`adm-step is-${steps[3]}`} aria-current={steps[3] === 'current' ? 'step' : undefined}>
            <StepMark n={4} state={steps[3]} />
            <h3>{steps[3] === 'done' && <span className="visually-hidden">Done: </span>}Import</h3>
            <p>Save the previewed orders. A file with an error is not imported.</p>
            <button
              type="button"
              className="btn btn-primary"
              data-testid="schedule-commit"
              disabled={!preview?.committable || commitFile.isPending || !file}
              onClick={() => commitFile.mutate(file)}
            >
              Import this file
            </button>
          </li>
        </ol>
        {previewFile.isPending && <Loading label="Previewing the schedule" />}
        {commitFile.isPending && <Loading label="Importing the schedule" />}
        {previewFile.error && <ErrorAlert error={previewFile.error} title="Preview failed" />}
        {commitFile.error && <ErrorAlert error={commitFile.error} title="Import failed" />}
        {outcome === 'imported' && <Alert variant="success">Imported.</Alert>}
        {outcome === 'already' && <Alert variant="success">This file was already imported.</Alert>}
      </section>
      <div className="adm-rules">
        <span className="adm-rules-icon" aria-hidden="true"><IconInfo /></span>
        <p>
          <strong>Schedule columns.</strong> Required: <code>order_number</code>, <code>item_number</code>,{' '}
          <code>planned_quantity</code>. Optional: <code>operation</code>, <code>workstation</code>,{' '}
          <code>planned_start</code>, <code>due_date</code>, <code>priority</code>, <code>cancelled</code>.
          Name both operation and workstation to plan one job, or leave both blank.
          A blank optional cell on an existing order leaves the stored value.
          <code>cancelled</code> is <code>true</code> or <code>false</code>. Cancelling an order does not delete its jobs.
          The order number is the key. The same file does not create a second order.
          Unknown item, operation, or workstation codes are errors.
          A file with any error is rejected and nothing is saved.
          Import does not start a job and does not rewrite a job that already has production history.
          Excel workbooks are not part of this release.
        </p>
      </div>
      {preview && <PreviewResult preview={preview} />}
      <History history={history} />
    </div>
  )
}
