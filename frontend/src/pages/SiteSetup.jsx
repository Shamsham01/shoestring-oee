import { useMemo, useState } from 'react'
import { Alert, Button, Form } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import '../styles/admin.css'

function hierarchyPath(row) {
  const site = row.site_detail?.name ?? 'Site'
  const dept = row.department?.name
  const area = row.area_detail?.name
  if (!dept && !area) return `${site} → (no department / area)`
  if (!area) return `${site} → ${dept ?? '(no department)'} → (no area)`
  return `${site} → ${dept ?? '(no department)'} → ${area}`
}

function WorkstationEditor({ workstation, departments, areas, siteId, onDone }) {
  const client = useQueryClient()
  const [departmentId, setDepartmentId] = useState(
    () => workstation?.department?.id ?? workstation?.area_detail?.department?.id ?? '',
  )
  const [areaId, setAreaId] = useState(() => workstation?.area ?? '')
  const [name, setName] = useState(workstation?.name ?? '')
  const [code, setCode] = useState(workstation?.code ?? '')
  const [manning, setManning] = useState(
    () => (workstation?.standard_manning == null ? '' : String(workstation.standard_manning)),
  )
  const filteredAreas = useMemo(() => pageRows(areas).filter((row) => (
    !departmentId || row.department === departmentId
  )), [areas, departmentId])
  const save = useMutation({
    mutationFn: (body) => (
      workstation
        ? api.updateOrganisationWorkstation(workstation.id, body)
        : api.createOrganisationWorkstation(body)
    ),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['organisation'] })
      await client.invalidateQueries({ queryKey: ['stations'] })
      onDone()
    },
  })
  return (
    <Form
      className="adm-form"
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate({
          site: siteId,
          code: code.trim(),
          name: name.trim(),
          area: areaId || null,
          standard_manning: manning.trim() === '' ? null : manning.trim(),
        })
      }}
    >
      <h3>{workstation ? 'Edit workstation' : 'Add workstation'}</h3>
      <Form.Group className="mb-3" controlId="ws-code">
        <Form.Label>Code</Form.Label>
        <Form.Control value={code} onChange={(e) => setCode(e.target.value)} required disabled={!!workstation} />
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-name">
        <Form.Label>Name</Form.Label>
        <Form.Control value={name} onChange={(e) => setName(e.target.value)} required />
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-department">
        <Form.Label>Department</Form.Label>
        <Form.Select
          value={departmentId}
          onChange={(event) => {
            setDepartmentId(event.target.value)
            setAreaId('')
          }}
        >
          <option value="">No department filter</option>
          {pageRows(departments).map((row) => (
            <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
          ))}
        </Form.Select>
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-area">
        <Form.Label>Assembly area</Form.Label>
        <Form.Select value={areaId} onChange={(event) => setAreaId(event.target.value)}>
          <option value="">No assembly area</option>
          {filteredAreas.map((row) => (
            <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
          ))}
        </Form.Select>
        <Form.Text className="text-muted">
          Site → department → assembly area → workstation. Leave the area blank for a shared tablet.
        </Form.Text>
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-manning">
        <Form.Label>Standard manning</Form.Label>
        <Form.Control
          type="number"
          inputMode="decimal"
          min="0.01"
          step="0.01"
          value={manning}
          onChange={(event) => setManning(event.target.value)}
        />
        <Form.Text className="text-muted">
          People at this workstation. Use 0.5 when one person tends more than one machine.
          Leave blank when it is not known. Do not enter 0.
        </Form.Text>
      </Form.Group>
      {save.error && <ErrorAlert error={save.error} />}
      <div className="adm-form-actions">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? 'Saving…' : 'Save workstation'}
        </Button>
        <Button type="button" variant="outline-secondary" onClick={onDone}>Cancel</Button>
      </div>
    </Form>
  )
}

export default function SiteSetup() {
  const [editing, setEditing] = useState(null)
  const [creating, setCreating] = useState(false)
  const tree = useQuery({
    queryKey: ['organisation', 'tree'],
    queryFn: ({ signal }) => api.organisationTree({ include_inactive: true }, signal),
  })
  const departments = useQuery({
    queryKey: ['organisation', 'departments'],
    queryFn: ({ signal }) => api.departments({ page_size: 200 }, signal),
  })
  const areas = useQuery({
    queryKey: ['organisation', 'areas'],
    queryFn: ({ signal }) => api.areas({ page_size: 200 }, signal),
  })
  const stations = useQuery({
    queryKey: ['stations', 'setup'],
    queryFn: ({ signal }) => api.stations({ page_size: 200, include_inactive: true }, signal),
  })
  const siteId = tree.data?.site?.id
  if (tree.isPending || departments.isPending || areas.isPending || stations.isPending) {
    return <Loading label="Loading site organisation" />
  }
  if (tree.error) return <ErrorAlert error={tree.error} onRetry={tree.refetch} />
  const rows = pageRows(stations.data)
  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Site organisation</h1>
        <p>
          Link workstations and lines to assembly areas under departments.
          The hierarchy is Site → department → assembly area → workstation.
        </p>
      </header>
      {(creating || editing) && siteId ? (
        <WorkstationEditor
          workstation={editing}
          departments={departments.data}
          areas={areas.data}
          siteId={siteId}
          onDone={() => { setCreating(false); setEditing(null) }}
        />
      ) : (
        <div className="adm-actions">
          <Button type="button" onClick={() => setCreating(true)}>Add workstation</Button>
        </div>
      )}
      <section className="adm-table-wrap" aria-labelledby="ws-table-title">
        <h2 id="ws-table-title">Workstations</h2>
        <table className="adm-table">
          <thead>
            <tr>
              <th scope="col">Code</th>
              <th scope="col">Name</th>
              <th scope="col">Hierarchy</th>
              <th scope="col">Standard manning</th>
              <th scope="col">Active</th>
              <th scope="col"><span className="visually-hidden">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.code}</td>
                <td>{row.name}</td>
                <td>{hierarchyPath(row)}</td>
                <td>{row.standard_manning ?? '—'}</td>
                <td>{row.is_active === false ? 'No' : 'Yes'}</td>
                <td>
                  <Button type="button" size="sm" variant="outline-primary" onClick={() => setEditing(row)}>
                    Edit area
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <Alert variant="secondary">No workstations yet.</Alert>}
      </section>
      {tree.data && (
        <section className="adm-tree" aria-labelledby="org-tree-title">
          <h2 id="org-tree-title">Tree</h2>
          <p className="text-muted">Departments and assembly areas with nested workstations.</p>
          <ul>
            {tree.data.departments.map((dept) => (
              <li key={dept.id}>
                <strong>{dept.name}</strong> ({dept.code})
                <ul>
                  {dept.areas.map((area) => (
                    <li key={area.id}>
                      {area.name} ({area.code})
                      <ul>
                        {area.workstations.map((ws) => (
                          <li key={ws.id}>{ws.name} ({ws.code})</li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
          {tree.data.unassigned_workstations?.length > 0 && (
            <p>Unassigned workstations: {tree.data.unassigned_workstations.map((ws) => ws.name).join(', ')}</p>
          )}
        </section>
      )}
    </div>
  )
}