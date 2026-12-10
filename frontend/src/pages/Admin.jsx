import { Table } from 'react-bootstrap'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import Loading from '../components/Loading'
import ErrorAlert from '../components/ErrorAlert'
import CatalogueImport from './CatalogueImport'

function SystemStatus() {
  const status = useQuery({ queryKey: ['system-status'], queryFn: ({ signal }) => api.systemStatus(signal) })
  if (status.isPending) return <Loading label="Loading system status" />
  if (status.error) return <ErrorAlert error={status.error} onRetry={status.refetch} />
  const { version, database_vendor: vendor, database_server_version: dbVersion, debug } = status.data
  return (
    <Table bordered size="sm" style={{ maxWidth: '32rem' }} data-testid="system-status">
      <tbody>
        <tr><th scope="row">Application version</th><td>{version}</td></tr>
        <tr><th scope="row">Database</th><td>{vendor} {dbVersion}</td></tr>
        <tr><th scope="row">Debug mode</th><td>{debug ? 'on' : 'off'}</td></tr>
      </tbody>
    </Table>
  )
}

export default function Admin() {
  return (
    <>
      <h1 className="h3 mb-3">Administration</h1>
      <h2 className="h5">System status</h2>
      <SystemStatus />
      <CatalogueImport />
      <p className="mt-3">
        Users and the rest of the master data are managed in
        the <a href="/django-admin/">Django admin</a>.
      </p>
    </>
  )
}
