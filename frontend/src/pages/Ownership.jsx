import { useState } from 'react'
import { Form, Table } from 'react-bootstrap'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'

/** Administrators assign one Department Manager per department and Area Supervisors per area. */
export default function Ownership() {
  const queryClient = useQueryClient()
  const [error, setError] = useState(null)
  const query = useQuery({
    queryKey: ['ownership'],
    queryFn: ({ signal }) => api.ownership(signal),
  })
  async function run(action) {
    setError(null)
    try {
      await action()
      await queryClient.invalidateQueries({ queryKey: ['ownership'] })
    } catch (failure) {
      setError(failure)
    }
  }
  if (query.isPending) return <Loading label="Loading ownership" />
  if (query.error) return <ErrorAlert error={query.error} onRetry={query.refetch} />
  const { departments, areas, eligible_users: users } = query.data
  const deptName = Object.fromEntries(departments.map((row) => [row.id, row.name]))
  return (
    <div className="records-page">
      <h1>Supervisors and managers</h1>
      <p>
        Area Supervisors get an in-app alert when a workstation in their area has unexplained
        idle time. At the end of the shift anything still unexplained is escalated to the
        Department Manager, who is also alerted straight away for areas with no supervisor.
      </p>
      {error && <ErrorAlert error={error} />}
      <h2 className="h5">Department Managers</h2>
      <Table size="sm" responsive data-testid="ownership-departments">
        <thead><tr><th>Department</th><th>Manager</th></tr></thead>
        <tbody>
          {departments.map((row) => (
            <tr key={row.id}>
              <td>{row.name} ({row.code})</td>
              <td>
                <Form.Select
                  size="sm"
                  aria-label={'Manager of ' + row.name}
                  value={row.manager?.id ?? ''}
                  onChange={(event) => run(() => api.setDepartmentManager(
                    row.id, event.target.value ? Number(event.target.value) : null))}
                >
                  <option value="">No manager</option>
                  {users.map((user) => (
                    <option key={user.id} value={user.id}>{user.display_name} ({user.username})</option>
                  ))}
                </Form.Select>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      <h2 className="h5">Area Supervisors</h2>
      <Table size="sm" responsive data-testid="ownership-areas">
        <thead><tr><th>Area</th><th>Department</th><th>Supervisors</th></tr></thead>
        <tbody>
          {areas.map((row) => {
            const chosen = new Set(row.supervisors.map((user) => user.id))
            return (
              <tr key={row.id}>
                <td>{row.name} ({row.code})</td>
                <td>{deptName[row.department] || '—'}</td>
                <td>
                  <div className="d-flex flex-wrap gap-2">
                    {users.map((user) => (
                      <Form.Check
                        key={user.id}
                        id={'sup-' + row.id + '-' + user.id}
                        type="checkbox"
                        label={user.display_name}
                        aria-label={user.display_name + ' supervises ' + row.name}
                        checked={chosen.has(user.id)}
                        onChange={(event) => {
                          const next = new Set(chosen)
                          if (event.target.checked) next.add(user.id)
                          else next.delete(user.id)
                          run(() => api.setAreaSupervisors(row.id, [...next]))
                        }}
                      />
                    ))}
                    {users.length === 0 && <span className="text-secondary">No supervisors yet.</span>}
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </Table>
    </div>
  )
}
