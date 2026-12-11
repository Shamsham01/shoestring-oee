import { useRef, useState } from 'react'
import { Alert, Button, Table } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'

const COUNTS = [
  ['created', 'New products'],
  ['updated', 'Updates'],
  ['unchanged', 'Unchanged'],
  ['families_created', 'New families'],
  ['errors', 'Errors'],
  ['warnings', 'Warnings'],
]

function fileIdentity(file) {
  return `${file.name}\0${file.size}\0${file.lastModified}`
}

function Counts({ preview }) {
  return (
    <Table bordered size="sm" style={{ maxWidth: '24rem' }} data-testid="import-counts">
      <tbody>
        {COUNTS.map(([key, label]) => (
          <tr key={key}>
            <th scope="row">{label}</th>
            <td>{preview[key]}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  )
}

function Sample({ title, total, rows, text }) {
  if (!rows?.length) return null
  return (
    <section className="mt-3">
      <h3 className="h6">{title}</h3>
      {total > rows.length && <p className="mb-1">Showing {rows.length} of {total}.</p>}
      <ul className="mb-0">
        {rows.map((row, index) => <li key={`${title}-${index}`}>{text(row)}</li>)}
      </ul>
    </section>
  )
}

function rowLabel(row) {
  const item = row.item_number || '(blank)'
  const where = row.row == null ? 'File' : `Row ${row.row}`
  return `${where}: ${item}`
}

function PreviewResult({ preview }) {
  const samples = preview.samples ?? {}
  return (
    <div data-testid="import-preview">
      <Counts preview={preview} />
      {!preview.committable && (
        <Alert variant="warning">This file was not imported. Fix the errors and preview it again.</Alert>
      )}
      <Sample
        title="Errors"
        total={preview.errors}
        rows={samples.errors}
        text={(row) => `${rowLabel(row)} — ${row.message}`}
      />
      <Sample
        title="Warnings"
        total={preview.warnings}
        rows={samples.warnings}
        text={(row) => `${rowLabel(row)} — ${row.message}`}
      />
      <Sample
        title="New products"
        total={preview.created}
        rows={samples.new}
        text={(row) => `${rowLabel(row)} — ${row.description}`}
      />
      <Sample
        title="Updates"
        total={preview.updated}
        rows={samples.updates}
        text={(row) => `${rowLabel(row)} — ${(row.changes ?? []).join(', ')}`}
      />
      <Sample
        title="New families"
        total={preview.families_created}
        rows={samples.new_families}
        text={(row) => `${row.code} — ${row.description}`}
      />
    </div>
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

  const rows = pageRows(history.data)

  return (
    <section className="mt-4" aria-labelledby="catalogue-import-title">
      <h2 id="catalogue-import-title" className="h5">Products</h2>
      <h3 className="h6">Import</h3>
      <p>
        An item number identifies the product. A job number identifies one execution.
        This screen does not start, merge, or cancel jobs.
      </p>
      <p>
        A file with only <code>item_number</code> and <code>description</code> is valid.
        Family columns are optional. A blank family does not change a family that is
        already stored, and a new product with no family stays unassigned. The import
        does not invent a family from the description or from the item number.
        A commercial family is not a Target Learning group.
      </p>
      <p>
        <a className="btn btn-outline-secondary btn-sm" href="/api/v1/catalogue/template/">
          Download template
        </a>
      </p>
      <div className="mb-3">
        <label htmlFor="catalogue-file" className="form-label">Catalogue file</label>
        <input
          id="catalogue-file"
          className="form-control"
          style={{ maxWidth: '32rem' }}
          type="file"
          accept=".csv,text/csv"
          onChange={selectFile}
        />
      </div>
      <div className="d-flex gap-2 mb-3">
        <Button
          type="button"
          variant="secondary"
          disabled={!file || previewFile.isPending}
          onClick={() => previewFile.mutate(file)}
        >
          Preview
        </Button>
        <Button
          type="button"
          disabled={!preview?.committable || commitFile.isPending || !file}
          onClick={() => commitFile.mutate(file)}
        >
          Import this file
        </Button>
      </div>
      {previewFile.isPending && <Loading label="Previewing the file" />}
      {commitFile.isPending && <Loading label="Importing the file" />}
      {previewFile.error && <ErrorAlert error={previewFile.error} title="Preview failed" />}
      {commitFile.error && <ErrorAlert error={commitFile.error} title="Import failed" />}
      {outcome === 'imported' && <Alert variant="success">Imported.</Alert>}
      {outcome === 'already' && <Alert variant="success">This file was already imported.</Alert>}
      {preview && <PreviewResult preview={preview} />}
      <h3 className="h6 mt-4">Import history</h3>
      {history.isPending && <Loading label="Loading import history" />}
      {history.error && <ErrorAlert error={history.error} onRetry={history.refetch} />}
      {history.data && (
        <Table bordered size="sm" data-testid="import-history">
          <caption className="caption-top">
            {history.data.count} import{history.data.count === 1 ? '' : 's'}. The file itself is not stored.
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
                <td className="ss-mono">{row.file_name}</td>
                <td>{row.status}</td>
                <td>{row.created}</td>
                <td>{row.updated}</td>
                <td>{row.unchanged}</td>
                <td>{row.finished_at}</td>
                <td>{row.imported_by}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </section>
  )
}
