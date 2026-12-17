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
  const cell = row.production_cell?.name
  return `${site} → ${dept ?? '(no department)'} → ${area}${cell ? ` → ${cell}` : ''}`
}

function WorkstationEditor({ workstation, departments, areas, cells, initialArea, initialCell, siteId, onDone }) {
  const client = useQueryClient()
  const [departmentId, setDepartmentId] = useState(
    () => workstation?.department?.id ?? workstation?.area_detail?.department?.id ?? '',
  )
  const [areaId, setAreaId] = useState(() => workstation?.area ?? initialArea ?? '')
  const [cellId, setCellId] = useState(workstation?.production_cell?.id ?? initialCell ?? '')
  const [sequence, setSequence] = useState(workstation?.step_sequence ?? '')
  const [output, setOutput] = useState(workstation?.is_output_station ?? false)
  const availableCells = cells.filter((cell) => (
    cell.area === areaId && (cell.is_active !== false || cell.id === cellId)
  ))
  const pull = availableCells.find((cell) => cell.id === cellId)?.flow_mode === 'pull_cell'

  function changeArea(id) {
    setAreaId(id)
    setCellId('')
    setSequence('')
    setOutput(false)
  }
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
          ...(cellId || workstation?.production_cell ? {
            production_cell: cellId || null,
            step_sequence: pull ? Number(sequence) : null,
            is_output_station: pull ? output : true,
          } : {}),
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
            changeArea('')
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
        <Form.Select value={areaId} onChange={(event) => changeArea(event.target.value)}>
          <option value="">No assembly area</option>
          {filteredAreas.map((row) => (
            <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
          ))}
        </Form.Select>
        <Form.Text className="text-muted">
          Choose an area to see its production cells. Leave the area blank for a shared tablet.
        </Form.Text>
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-production-cell">
        <Form.Label>Production cell</Form.Label>
        <Form.Select value={cellId} disabled={!areaId} onChange={(event) => {
          setCellId(event.target.value)
          setSequence('')
          setOutput(false)
        }}>
          <option value="">No production cell</option>
          {availableCells.map((cell) => <option key={cell.id} value={cell.id}>{cell.name} ({cell.code})</option>)}
        </Form.Select>
      </Form.Group>
      {pull && (
        <>
          <Form.Group className="mb-3" controlId="ws-step">
            <Form.Label>Step number</Form.Label>
            <Form.Control type="number" inputMode="numeric" required min="1" step="1"
              value={sequence} onChange={(event) => setSequence(event.target.value)} />
            <Form.Text>Number workstations in flow order, starting at 1.</Form.Text>
          </Form.Group>
          <Form.Check id="ws-output" className="mb-3" label="Final output workstation"
            checked={output} onChange={(event) => setOutput(event.target.checked)} />
          <p className="text-muted">Mark only the last workstation as final output.</p>
        </>
      )}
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

function ProductionCellEditor({ cell, areas, siteId, onDone }) {
  const client = useQueryClient()
  const [area, setArea] = useState(cell?.area ?? '')
  const [code, setCode] = useState(cell?.code ?? '')
  const [name, setName] = useState(cell?.name ?? '')
  const [mode, setMode] = useState(cell?.flow_mode ?? 'pull_cell')
  const save = useMutation({
    mutationFn: (body) => cell ? api.updateProductionCell(cell.id, body) : api.createProductionCell(body),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['organisation'] })
      await client.invalidateQueries({ queryKey: ['stations'] })
      onDone()
    },
  })
  return (
    <Form className="adm-form" onSubmit={(event) => {
      event.preventDefault()
      save.mutate({ site: siteId, area, code: code.trim(), name: name.trim(), flow_mode: mode })
    }}>
      <h3>{cell ? 'Edit production cell' : 'Add production cell'}</h3>
      <Form.Group className="mb-3" controlId="cell-setup-area">
        <Form.Label>Assembly area</Form.Label>
        <Form.Select value={area} onChange={(event) => setArea(event.target.value)} required>
          <option value="">Choose an assembly area</option>
          {areas.filter((row) => row.is_active !== false || row.id === area).map((row) => (
            <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
          ))}
        </Form.Select>
      </Form.Group>
      <Form.Group className="mb-3" controlId="cell-setup-code">
        <Form.Label>Code</Form.Label>
        <Form.Control maxLength={64} value={code} onChange={(event) => setCode(event.target.value)} required />
      </Form.Group>
      <Form.Group className="mb-3" controlId="cell-setup-name">
        <Form.Label>Name</Form.Label>
        <Form.Control maxLength={160} value={name} onChange={(event) => setName(event.target.value)} required />
      </Form.Group>
      <Form.Group className="mb-3" controlId="cell-setup-mode">
        <Form.Label>Flow mode</Form.Label>
        <Form.Select value={mode} onChange={(event) => setMode(event.target.value)}>
          <option value="pull_cell">Pull flow</option>
          <option value="standalone">Standalone grouping</option>
        </Form.Select>
      </Form.Group>
      {save.error && <ErrorAlert error={save.error} />}
      <div className="adm-form-actions">
        <Button type="submit" disabled={save.isPending}>Save production cell</Button>
        <Button type="button" variant="outline-secondary" onClick={onDone}>Cancel</Button>
      </div>
    </Form>
  )
}

function AreaTree({ area }) {
  return (
    <li>
      {area.name} ({area.code})
      <ul>
        {area.production_cells?.map((cell) => (
          <li key={cell.id}>
            <strong>Production cell: {cell.name} ({cell.code})</strong>
            <ul>{cell.workstations.map((ws) => <li key={ws.id}>{ws.name} ({ws.code})</li>)}</ul>
          </li>
        ))}
        {area.workstations.filter((ws) => !ws.production_cell).map((ws) => (
          <li key={ws.id}>{ws.name} ({ws.code})</li>
        ))}
      </ul>
    </li>
  )
}

export default function SiteSetup() {
  const [editing, setEditing] = useState(null)
  const [creating, setCreating] = useState(false)
  const [cellEditor, setCellEditor] = useState(null)
  const [initialCell, setInitialCell] = useState(null)
  const cells = useQuery({
    queryKey: ['organisation', 'production-cells'],
    queryFn: ({ signal }) => api.productionCells({ page_size: 200 }, signal),
  })
  const cellsList = pageRows(cells.data)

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
  if (tree.isPending || departments.isPending || areas.isPending || stations.isPending || cells.isPending) {
    return <Loading label="Loading site organisation" />
  }
  const failed = [tree, departments, areas, stations, cells].find((query) => query.error)
  if (failed) return <ErrorAlert error={failed.error} onRetry={failed.refetch} />
  const areaList = pageRows(areas.data)
  const openEditor = Boolean(creating || editing || cellEditor)
  const rows = pageRows(stations.data)
  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Site organisation</h1>
        <p>
          Create a production cell under an assembly area, then assign its workstations.
          Standalone workstations can stay outside a production cell.
        </p>
      </header>
      {cellEditor && siteId ? (
        <ProductionCellEditor cell={cellEditor.cell} areas={areaList} siteId={siteId}
          onDone={() => setCellEditor(null)} />
      ) : (creating || editing) && siteId ? (
        <WorkstationEditor
          key={editing?.id ?? initialCell?.id ?? 'new'}
          cells={cellsList}
          initialArea={initialCell?.area}
          initialCell={initialCell?.id}
          workstation={editing}
          departments={departments.data}
          areas={areas.data}
          siteId={siteId}
          onDone={() => { setCreating(false); setEditing(null); setInitialCell(null) }}
        />
      ) : (
        <div className="adm-actions">
          <Button type="button" disabled={!areaList.some((area) => area.is_active !== false)}
            onClick={() => setCellEditor({})}>Add production cell</Button>
          <Button type="button" variant="outline-primary" onClick={() => setCreating(true)}>Add workstation</Button>
        </div>
      )}
      <section className="adm-table-wrap" aria-labelledby="cell-table-title">
        <h2 id="cell-table-title">Production cells</h2>
        {!areaList.some((area) => area.is_active !== false) && (
          <p>Add an <a href="/django-admin/masterdata/assemblycell/">assembly area</a> before creating a production cell.</p>
        )}
        <table className="adm-table">
          <thead><tr><th scope="col">Cell</th><th scope="col">Assembly area</th>
            <th scope="col">Flow mode</th><th scope="col">Workstations</th><th scope="col">Actions</th></tr></thead>
          <tbody>
            {cellsList.map((cell) => (
              <tr key={cell.id}>
                <td>{cell.name} ({cell.code}){cell.is_active === false && ' · Inactive'}</td>
                <td>{areaList.find((area) => area.id === cell.area)?.name ?? '—'}</td>
                <td>{cell.flow_mode === 'pull_cell' ? 'Pull flow' : 'Standalone grouping'}</td>
                <td>{rows.filter((ws) => ws.production_cell?.id === cell.id).length}</td>
                <td>
                  <Button size="sm" variant="outline-primary" disabled={openEditor}
                    onClick={() => setCellEditor({ cell })}>Edit cell</Button>
                  <Button size="sm" variant="outline-secondary" disabled={openEditor || cell.is_active === false}
                    onClick={() => { setInitialCell(cell); setCreating(true) }}>Add workstation to cell</Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {cellsList.length === 0 && <Alert variant="secondary">No production cells yet.</Alert>}
      </section>
      <section className="adm-table-wrap" aria-labelledby="ws-table-title">
        <h2 id="ws-table-title">Workstations</h2>
        <table className="adm-table">
          <thead>
            <tr>
              <th scope="col">Code</th>
              <th scope="col">Name</th>
              <th scope="col">Hierarchy</th>
              <th scope="col">Pull step</th>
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
                <td>{row.step_sequence ? `Step ${row.step_sequence}${row.is_output_station ? ' · Final output' : ''}` : '—'}</td>
                <td>{row.standard_manning ?? '—'}</td>
                <td>{row.is_active === false ? 'No' : 'Yes'}</td>
                <td>
                  <Button type="button" size="sm" variant="outline-primary" disabled={openEditor} onClick={() => setEditing(row)}>
                    Edit workstation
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
          <p className="text-muted">Departments, assembly areas, production cells and workstations.</p>
          <ul>
            {tree.data.departments.map((dept) => (
              <li key={dept.id}>
                <strong>{dept.name}</strong> ({dept.code})
                <ul>
                  {dept.areas.map((area) => <AreaTree key={area.id} area={area} />)}
                </ul>
              </li>
            ))}
          </ul>
          {tree.data.unassigned_areas?.length > 0 && (
            <ul>{tree.data.unassigned_areas.map((area) => <AreaTree key={area.id} area={area} />)}</ul>
          )}
          {tree.data.unassigned_workstations?.length > 0 && (
            <p>Unassigned workstations: {tree.data.unassigned_workstations.map((ws) => ws.name).join(', ')}</p>
          )}
        </section>
      )}
    </div>
  )
}
