import { useRef, useState } from 'react'
import { Alert } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { IconInfo } from '../components/icons'

const COUNTS = [
  ['created', 'New products', 'good'],
  ['updated', 'Updates', 'info'],
  ['unchanged', 'Unchanged', 'idle'],
  ['families_created', 'New families', 'info'],
  ['errors', 'Errors', 'error'],
  ['warnings', 'Warnings', 'warning'],
]

const SAMPLE_NOTES = [
  ['errors', 'errors', 'errors'],
  ['warnings', 'warnings', 'warnings'],
  ['new', 'created', 'new products'],
  ['updates', 'updated', 'updates'],
  ['unchanged', 'unchanged', 'unchanged products'],
  ['new_families', 'families_created', 'new families'],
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

function formatWhen(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value ?? ''
  const formatted = new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone: 'UTC',
  }).format(date)
  return `${formatted} UTC`
}

function legacyLine(row, detail) {
  const item = row.item_number || '(blank)'
  const where = row.row == null ? 'File' : `Row ${row.row}`
  return `${where}: ${item} — ${detail}`
}

function updateLabel(changes) {
  const words = changes ?? []
  if (words.length === 0) return 'Update'
  return `Update ${words.join(', ')}`
}

function previewRows(preview) {
  const samples = preview.samples ?? {}
  const map = new Map()

  function take(sample, fill) {
    const key = sample.row == null
      ? `file:${sample.item_number ?? ''}:${sample.message ?? ''}`
      : `line:${sample.row}:${sample.item_number ?? ''}`
    let item = map.get(key)
    if (!item) {
      item = {
        key,
        row: sample.row,
        itemNumber: sample.item_number ?? '',
        descriptionKnown: false,
        description: '',
        familyKnown: false,
        family: null,
        results: [],
        legacy: [],
      }
      map.set(key, item)
    }
    fill(item)
  }

  for (const sample of samples.new ?? []) {
    take(sample, (item) => {
      item.descriptionKnown = true
      item.description = sample.description ?? ''
      item.familyKnown = true
      item.family = sample.family ?? null
      item.results.push({ tone: 'good', label: 'New product' })
      if (sample.active === false) item.results.push({ tone: 'idle', label: 'Inactive' })
      item.legacy.push(legacyLine(sample, sample.description ?? ''))
    })
  }
  for (const sample of samples.updates ?? []) {
    take(sample, (item) => {
      item.results.push({ tone: 'info', label: updateLabel(sample.changes) })
      item.legacy.push(legacyLine(sample, (sample.changes ?? []).join(', ')))
    })
  }
  for (const sample of samples.unchanged ?? []) {
    take(sample, (item) => {
      item.results.push({ tone: 'idle', label: 'No change' })
    })
  }
  for (const sample of samples.errors ?? []) {
    take(sample, (item) => {
      item.results.push({ tone: 'error', label: sample.message })
      item.legacy.push(legacyLine(sample, sample.message))
    })
  }
  for (const sample of samples.warnings ?? []) {
    take(sample, (item) => {
      item.results.push({ tone: 'warning', label: sample.message })
      item.legacy.push(legacyLine(sample, sample.message))
    })
  }

  return [...map.values()].sort((a, b) => {
    if (a.row == null && b.row == null) return a.key.localeCompare(b.key)
    if (a.row == null) return -1
    if (b.row == null) return 1
    if (a.row !== b.row) return a.row - b.row
    return String(a.itemNumber).localeCompare(String(b.itemNumber))
  })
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

function Missing() {
  return (
    <span className="adm-missing">
      <span aria-hidden="true">—</span>
      <span className="visually-hidden"> Not included in this preview</span>
    </span>
  )
}

function Counts({ preview }) {
  return (
    <div className="adm-counts" data-testid="import-counts">
      {COUNTS.map(([key, label, tone]) => (
        <table key={key} className={`adm-count is-${tone}`}>
          <tbody>
            <tr>
              <th scope="row">{label}</th>
              <td>{preview[key]}</td>
            </tr>
          </tbody>
        </table>
      ))}
    </div>
  )
}

function PreviewResult({ preview }) {
  const samples = preview.samples ?? {}
  const rows = previewRows(preview)
  const families = samples.new_families ?? []
  return (
    <section className="adm-card adm-preview" aria-labelledby="preview-title" data-testid="import-preview">
      <h2 id="preview-title">Preview result</h2>
      <Counts preview={preview} />
      {!preview.committable && (
        <Alert variant="warning">This file was not imported. Fix the errors and preview it again.</Alert>
      )}
      {SAMPLE_NOTES.map(([sampleKey, countKey, label]) => {
        const sampleRows = samples[sampleKey] ?? []
        const total = preview[countKey] ?? 0
        if (!sampleRows.length || total <= sampleRows.length) return null
        return <p key={sampleKey} className="adm-note">Showing {sampleRows.length} of {total} {label}.</p>
      })}
      {rows.length > 0 && (
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="preview-title">
          <table className="adm-table">
            <caption className="visually-hidden">Preview result</caption>
            <thead>
              <tr>
                <th scope="col">Row</th>
                <th scope="col">Item number</th>
                <th scope="col">Description</th>
                <th scope="col">Family</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.key}>
                  <th scope="row" data-label="Row">{item.row == null ? 'File' : item.row}</th>
                  <td className="ss-mono" data-label="Item number">{item.itemNumber || '(blank)'}</td>
                  <td data-label="Description">
                    {item.descriptionKnown ? (item.description || '—') : <Missing />}
                  </td>
                  <td data-label="Family">
                    {!item.familyKnown && <Missing />}
                    {item.familyKnown && !item.family && 'Unassigned'}
                    {item.familyKnown && item.family && <span className="ss-mono">{item.family}</span>}
                  </td>
                  <td data-label="Result">
                    <div className="adm-results">
                      {item.results.filter((result) => result.tone !== 'error' && result.tone !== 'warning').map((result, index) => (
                        <span key={`${result.tone}-${index}`} className={`ss-badge ss-badge-${result.tone}`}>
                          {result.label}
                        </span>
                      ))}
                      {item.legacy.map((line) => (
                        <span key={line} className="adm-legacy">{line}</span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length === 0 && <p className="adm-note">This preview did not return any row details.</p>}
      {families.length > 0 && (
        <>
          <h3>New families</h3>
          <ul className="adm-families">
            {families.map((row) => (
              <li key={row.code}>{row.code} — {row.description}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function statusLabel(status) {
  if (status === 'completed') return 'Completed'
  if (status === 'rejected') return 'Rejected'
  return status
}

function statusTone(status) {
  if (status === 'completed') return 'good'
  if (status === 'rejected') return 'error'
  return 'idle'
}

function History({ history }) {
  const rows = pageRows(history.data)
  return (
    <section className="adm-card" aria-labelledby="import-history-title">
      <div className="adm-section-head">
        <h2 id="import-history-title">Import history</h2>
        <a href="/django-admin/catalogue/catalogueimport/">Open in Django admin</a>
      </div>
      {history.isPending && <Loading label="Loading import history" />}
      {history.error && <ErrorAlert error={history.error} onRetry={history.refetch} />}
      {history.data && (
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="import-history-title">
          <table className="adm-table" data-testid="import-history">
            <caption>
              {history.data.count} import{history.data.count === 1 ? '' : 's'}. The file itself is not stored.
              {history.data.next && rows.length < history.data.count ? ` Showing ${rows.length} on this page.` : ''}
            </caption>
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col">Status</th>
                <th scope="col">New</th>
                <th scope="col">Updated</th>
                <th scope="col">Unchanged</th>
                <th scope="col">When</th>
                <th scope="col">By</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr><td colSpan={7}>No imports yet.</td></tr>
              )}
              {rows.map((row) => (
                <tr key={row.id}>
                  <th scope="row" className="ss-mono" data-label="File">{row.file_name}</th>
                  <td data-label="Status">
                    <span className={`ss-badge ss-badge-${statusTone(row.status)}`} aria-hidden="true">{statusLabel(row.status)}</span>
                    <span className="visually-hidden">{row.status}</span>
                  </td>
                  <td data-label="New">{row.created}</td>
                  <td data-label="Updated">{row.updated}</td>
                  <td data-label="Unchanged">{row.unchanged}</td>
                  <td data-label="When">
                    <time dateTime={row.finished_at}>{formatWhen(row.finished_at)}</time>
                  </td>
                  <td data-label="By">{row.imported_by}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export default function CatalogueImport() {
  const confirmKey = useRef({ identity: '', key: '' })
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [outcome, setOutcome] = useState(null)
  const client = useQueryClient()
  const history = useQuery({
    queryKey: ['catalogue-imports'],
    queryFn: ({ signal }) => api.catalogueImports(signal),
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
      confirmKey.current = { identity, key: crypto.randomUUID() }
    }
    return confirmKey.current.key
  }

  const previewFile = useMutation({
    mutationFn: (selected) => api.cataloguePreview(selected),
    onSuccess: (data) => {
      setPreview(data)
      setOutcome(null)
    },
  })

  const commitFile = useMutation({
    mutationFn: (selected) => api.catalogueCommit(selected, keyFor(selected)),
    onSuccess: (data) => {
      setPreview(data)
      setOutcome(data.replayed ? 'already' : 'imported')
      client.invalidateQueries({ queryKey: ['catalogue-imports'] })
    },
    onError: (error) => {
      if (error?.details?.samples) setPreview(error.details)
    },
  })

  const flow = { file, preview, outcome }
  const steps = [1, 2, 3, 4].map((n) => stepState(n, flow))

  return (
    <>
      <section className="adm-card" aria-labelledby="import-products-title">
        <h2 id="import-products-title">Import products</h2>
        <p className="adm-lead">Follow the four steps. Nothing is saved until you import.</p>
        <ol className="adm-steps" role="list">
          <li className={`adm-step is-${steps[0]}`} aria-current={steps[0] === 'current' ? 'step' : undefined}>
            <StepMark n={1} state={steps[0]} />
            <h3>{steps[0] === 'done' && <span className="visually-hidden">Done: </span>}Download template</h3>
            <p>Get the spreadsheet template with the correct columns.</p>
            <a className="btn btn-outline-secondary" href="/api/v1/catalogue/template/">Download template</a>
          </li>
          <li className={`adm-step is-${steps[1]}`} aria-current={steps[1] === 'current' ? 'step' : undefined}>
            <StepMark n={2} state={steps[1]} />
            <h3>{steps[1] === 'done' && <span className="visually-hidden">Done: </span>}Choose file</h3>
            <label htmlFor="catalogue-file">Catalogue file</label>
            <input
              id="catalogue-file"
              type="file"
              accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={selectFile}
              aria-describedby="catalogue-file-help"
            />
            <p id="catalogue-file-help">
              {file ? <span className="ss-mono">{file.name}</span> : 'Choose a .csv or .xlsx catalogue file.'}
              {file ? ` · ${formatSize(file.size)}` : ''}
            </p>
          </li>
          <li className={`adm-step is-${steps[2]}`} aria-current={steps[2] === 'current' ? 'step' : undefined}>
            <StepMark n={3} state={steps[2]} />
            <h3>{steps[2] === 'done' && <span className="visually-hidden">Done: </span>}Preview</h3>
            <p>Check what will be added or changed before importing.</p>
            <button
              type="button"
              className="btn btn-outline-secondary"
              disabled={!file || previewFile.isPending}
              onClick={() => previewFile.mutate(file)}
            >
              {preview ? 'Preview again' : 'Preview'}
            </button>
          </li>
          <li className={`adm-step is-${steps[3]}`} aria-current={steps[3] === 'current' ? 'step' : undefined}>
            <StepMark n={4} state={steps[3]} />
            <h3>{steps[3] === 'done' && <span className="visually-hidden">Done: </span>}Import</h3>
            <p>Save the previewed changes to the product catalogue.</p>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!preview?.committable || commitFile.isPending || !file}
              onClick={() => commitFile.mutate(file)}
            >
              Import this file
            </button>
          </li>
        </ol>
        {previewFile.isPending && <Loading label="Previewing the file" />}
        {commitFile.isPending && <Loading label="Importing the file" />}
        {previewFile.error && <ErrorAlert error={previewFile.error} title="Preview failed" />}
        {commitFile.error && <ErrorAlert error={commitFile.error} title="Import failed" />}
        {outcome === 'imported' && <Alert variant="success">Imported.</Alert>}
        {outcome === 'already' && <Alert variant="success">This file was already imported.</Alert>}
      </section>
      <div className="adm-rules">
        <span className="adm-rules-icon" aria-hidden="true"><IconInfo /></span>
        <p>
          <strong>Import rules.</strong> Preview shows what will change before anything is saved.
          An item number identifies the product. A job number identifies one execution.
          This screen does not start, merge, or cancel jobs.
          A file with only <code>item_number</code> and <code>description</code> is valid.
          Family columns are optional. A blank family does not change a family that is already stored,
          and a new product with no family stays unassigned. The import does not invent a family from
          the description or from the item number. A commercial family is not a Target Learning group.
          Rows with a warning are flagged in the preview. A file with an error is not imported.
          CSV files may be UTF-8 or Windows-encoded; Excel <code>.xlsx</code> workbooks are also accepted.
        </p>
      </div>
      <div className="adm-split">
        {preview && <PreviewResult preview={preview} />}
        <History history={history} />
      </div>
    </>
  )
}
