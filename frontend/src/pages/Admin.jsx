import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import Loading from '../components/Loading'
import ErrorAlert from '../components/ErrorAlert'
import { IconShield } from '../components/icons'
import CatalogueImport from './CatalogueImport'
import '../styles/admin.css'

function SystemStatus() {
  const status = useQuery({ queryKey: ['system-status'], queryFn: ({ signal }) => api.systemStatus(signal) })
  if (status.isPending) return <Loading label="Loading system status" />
  if (status.error) return <ErrorAlert error={status.error} onRetry={status.refetch} />
  const { version, database_vendor: vendor, database_server_version: dbVersion, debug } = status.data
  return (
    <section className="adm-status" data-testid="system-status" aria-labelledby="system-status-title">
      <h2 id="system-status-title" className="adm-status-title">
        <span className="adm-status-icon" aria-hidden="true"><IconShield /></span>
        System status
      </h2>
      <dl className="adm-status-list">
        <div>
          <dt>Application version</dt>
          <dd className="ss-mono">{version}</dd>
        </div>
        <div>
          <dt>Database</dt>
          <dd className="ss-mono">{vendor} {dbVersion}</dd>
        </div>
        <div>
          <dt>Debug mode</dt>
          <dd>
            <span className={debug ? 'adm-debug is-on' : 'adm-debug'}>
              <span className="adm-debug-track" aria-hidden="true" />
              {debug ? 'On' : 'Off'}
            </span>
          </dd>
        </div>
      </dl>
    </section>
  )
}

export default function Admin() {
  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Catalogue imports</h1>
        <p>Add or update products in bulk from a spreadsheet template.</p>
      </header>
      <SystemStatus />
      <CatalogueImport />
    </div>
  )
}
