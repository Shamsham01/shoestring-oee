import { useEffect, useId, useState } from 'react'
import { Alert, Button, Form, Modal } from 'react-bootstrap'
import { useLocation } from 'react-router-dom'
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

async function refreshOrganisation(client) {
  await Promise.all([
    client.invalidateQueries({ queryKey: ['organisation'] }),
    client.invalidateQueries({ queryKey: ['stations'] }),
  ])
}

function ConfirmRemove({ label, remove, verb = 'Delete', detail, onDone, disabled }) {
  const [confirming, setConfirming] = useState(false)
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: remove,
    onSuccess: async () => {
      await refreshOrganisation(client)
      setConfirming(false)
      onDone?.()
    },
  })
  return (
    <>
      <Button type="button" variant="outline-danger" size="sm" disabled={disabled} onClick={() => {
        mutation.reset()
        setConfirming(true)
      }}>{verb} {label}</Button>
      <Modal show={confirming} onHide={() => !mutation.isPending && setConfirming(false)}>
        <Modal.Header closeButton><Modal.Title>{verb} {label}?</Modal.Title></Modal.Header>
        <Modal.Body>
          <p>{detail ?? 'Only unused records can be deleted. If this has history, keep the record instead.'}</p>
          {mutation.error && <ErrorAlert error={mutation.error} />}
        </Modal.Body>
        <Modal.Footer>
          <Button variant="outline-secondary" disabled={mutation.isPending} onClick={() => setConfirming(false)}>Cancel</Button>
          <Button variant="danger" disabled={mutation.isPending} onClick={() => mutation.mutate()}>Confirm {verb.toLowerCase()}</Button>
        </Modal.Footer>
      </Modal>
    </>
  )
}

function WorkstationEditor({ workstation, areas, siteId, onDone }) {
  const client = useQueryClient()
  const [areaId, setAreaId] = useState(workstation?.area ?? '')
  const [name, setName] = useState(workstation?.name ?? '')
  const [code, setCode] = useState(workstation?.code ?? '')
  const [manning, setManning] = useState(
    () => workstation?.standard_manning == null ? '' : String(workstation.standard_manning),
  )
  const [active, setActive] = useState(workstation?.is_active !== false)
  const assigned = workstation?.production_cell
  const save = useMutation({
    mutationFn: (body) => workstation
      ? api.updateOrganisationWorkstation(workstation.id, body)
      : api.createOrganisationWorkstation(body),
    onSuccess: async () => {
      await refreshOrganisation(client)
      onDone()
    },
  })
  return (
    <Form className="adm-form" onSubmit={(event) => {
      event.preventDefault()
      save.mutate({
        ...(assigned ? {} : { site: siteId, area: areaId || null }),
        code: code.trim(), name: name.trim(),
        standard_manning: manning.trim() === '' ? null : manning.trim(),
        ...(active !== (workstation?.is_active !== false) ? { is_active: active } : {}),
      })
    }}>
      <Form.Group className="mb-3" controlId="ws-code">
        <Form.Label>Code</Form.Label>
        <Form.Control maxLength={64} value={code} onChange={(e) => setCode(e.target.value)} required disabled={!!workstation} />
      </Form.Group>
      <Form.Group className="mb-3" controlId="ws-name">
        <Form.Label>Name</Form.Label>
        <Form.Control maxLength={160} value={name} onChange={(e) => setName(e.target.value)} required />
      </Form.Group>
      {assigned ? <p>Production cell: <strong>{assigned.name}</strong>. This cell sets the workstation’s assembly area.</p> : (
        <Form.Group className="mb-3" controlId="ws-area">
          <Form.Label>Assembly area</Form.Label>
          <Form.Select value={areaId} onChange={(event) => setAreaId(event.target.value)}>
            <option value="">No assembly area (shared tablet)</option>
            {areas.filter((area) => area.is_active !== false || area.id === areaId).map((row) => (
              <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
            ))}
          </Form.Select>
          <Form.Text>For pull flow, add or assign the workstation inside its production cell.</Form.Text>
        </Form.Group>
      )}
      <Form.Group className="mb-3" controlId="ws-manning">
        <Form.Label>Standard manning</Form.Label>
        <Form.Control type="number" inputMode="decimal" min="0.01" step="0.01"
          value={manning} onChange={(event) => setManning(event.target.value)} />
        <Form.Text>People at this workstation. Use 0.5 if one person tends two machines, or leave blank if unknown.</Form.Text>
      </Form.Group>
      {workstation && assigned?.flow_mode !== 'pull_cell' && <Form.Check id="ws-active" className="mb-3" label="Active workstation"
        checked={active} onChange={(event) => setActive(event.target.checked)} />}
      {save.error && <ErrorAlert error={save.error} />}
      <div className="adm-form-actions">
        <Button type="submit" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save workstation'}</Button>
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
  const [active, setActive] = useState(cell?.is_active !== false)
  const save = useMutation({
    mutationFn: (body) => cell ? api.updateProductionCell(cell.id, body) : api.createProductionCell(body),
    onSuccess: async () => {
      await refreshOrganisation(client)
      onDone()
    },
  })
  return (
    <Form className="adm-form" onSubmit={(event) => {
      event.preventDefault()
      save.mutate({ site: siteId, area, code: code.trim(), name: name.trim(), flow_mode: mode,
        ...(active !== (cell?.is_active !== false) ? { is_active: active } : {}),
      })
    }}>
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
      {cell && <Form.Check id="cell-setup-active" className="mb-3" label="Active production cell"
        checked={active} onChange={(event) => setActive(event.target.checked)} />}
      {save.error && <ErrorAlert error={save.error} />}
      <div className="adm-form-actions">
        <Button type="submit" disabled={save.isPending}>Save production cell</Button>
        <Button type="button" variant="outline-secondary" onClick={onDone}>Cancel</Button>
      </div>
    </Form>
  )
}

function HierarchyEditor({ kind, row, departments, siteId, onDone }) {
  const id = useId()
  const client = useQueryClient()
  const isArea = kind === 'area'
  const [code, setCode] = useState(row?.code ?? '')
  const [name, setName] = useState(row?.name ?? '')
  const [department, setDepartment] = useState(row?.department ?? '')
  const [active, setActive] = useState(row?.is_active !== false)
  const save = useMutation({
    mutationFn: (body) => isArea
      ? (row ? api.updateArea(row.id, body) : api.createArea(body))
      : (row ? api.updateDepartment(row.id, body) : api.createDepartment(body)),
    onSuccess: async () => {
      await refreshOrganisation(client)
      onDone()
    },
  })
  return (
    <Form onSubmit={(event) => {
      event.preventDefault()
      save.mutate({ site: siteId, code: code.trim(), name: name.trim(), is_active: active,
        ...(isArea ? { department: department || null } : {}),
      })
    }}>
      <Form.Group className="mb-3" controlId={`${id}-code`}>
        <Form.Label>Code</Form.Label>
        <Form.Control value={code} maxLength={64} onChange={(e) => setCode(e.target.value)} required />
      </Form.Group>
      <Form.Group className="mb-3" controlId={`${id}-name`}>
        <Form.Label>Name</Form.Label>
        <Form.Control value={name} maxLength={160} onChange={(e) => setName(e.target.value)} required />
      </Form.Group>
      {isArea && (
        <Form.Group className="mb-3" controlId={`${id}-department`}>
          <Form.Label>Department</Form.Label>
          <Form.Select value={department} onChange={(e) => setDepartment(e.target.value)}>
            <option value="">No department</option>
            {departments.filter((row) => row.is_active !== false || row.id === department).map((row) => (
              <option key={row.id} value={row.id}>{row.name} ({row.code})</option>
            ))}
          </Form.Select>
        </Form.Group>
      )}
      <Form.Check className="mb-3" id={`${id}-active`} label="Active" checked={active} onChange={(e) => setActive(e.target.checked)} />
      {save.error && <ErrorAlert error={save.error} />}
      <div className="adm-form-actions">
        <Button type="submit" disabled={save.isPending}>Save {isArea ? 'assembly area' : 'department'}</Button>
        <Button variant="outline-secondary" onClick={onDone}>Cancel</Button>
      </div>
    </Form>
  )
}

function CellWorkstations({ cell, area, stations, available, onEditCell, onEditStation }) {
  const id = useId()
  const client = useQueryClient()
  const [mode, setMode] = useState(null)
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [selectedStation, setSelectedStation] = useState('')
  const [order, setOrder] = useState(null)
  const pull = cell.flow_mode === 'pull_cell'
  const locked = cell.route_locked || cell.is_active === false
  const sorted = [...stations].sort((a, b) => (
    (a.step_sequence ?? Infinity) - (b.step_sequence ?? Infinity) || a.code.localeCompare(b.code)
  ))
  const activeStations = sorted.filter((ws) => ws.is_active !== false)
  const route = new Map(activeStations.map((ws) => [ws.id, ws]))
  const validOrder = order?.length === route.size && order.every((id) => route.has(id))
  // Inactive steps are kept in view, but never included in the live route order.
  const displayed = validOrder
    ? [...order.map((id) => route.get(id)), ...sorted.filter((ws) => ws.is_active === false)]
    : sorted
  const displayedIndexes = new Map(displayed.filter((ws) => route.has(ws.id)).map((ws, index) => [ws.id, index]))
  const append = useMutation({
    mutationFn: (body) => api.appendCellWorkstation(cell.id, body),
    onSuccess: async () => {
      await refreshOrganisation(client)
      setMode(null)
      setCode('')
      setName('')
      setSelectedStation('')
    },
  })
  const reorder = useMutation({
    mutationFn: (stationIds) => api.reorderCellWorkstations(cell.id, stationIds),
    onSuccess: async () => {
      await refreshOrganisation(client)
      setOrder(null)
    },
  })
  function move(index, by) {
    const ids = displayed.filter((row) => route.has(row.id)).map((row) => row.id)
    const alternate = ids[index + by]
    ids[index + by] = ids[index]
    ids[index] = alternate
    setOrder(ids)
  }
  function changeMode(value) {
    append.reset()
    setMode(value)
  }
  return (
    <details className="setup-cell">
      <summary>
        <strong>{cell.name} ({cell.code})</strong>
        <span>{area?.name ?? 'Unknown assembly area'} · {pull ? 'Pull flow' : 'Standalone grouping'} · {stations.length} {stations.length === 1 ? 'workstation' : 'workstations'}{cell.is_active === false ? ' · Inactive' : ''}</span>
      </summary>
      <div className="setup-cell-body" role="region" aria-label={`${cell.name} workstations`}>
        {pull && <p className="text-muted">
          {cell.route_locked ? 'This route has schedule history, so its steps are locked.' : 'Workstations run in the order shown. The last step is final output.'}
        </p>}
        {sorted.length === 0 && <p>No workstations in this cell yet.</p>}
        {sorted.length > 0 && (
          <ol className="setup-workstation-steps" aria-label="Workstation order">
            {displayed.map((ws) => {
              const activeIndex = displayedIndexes.get(ws.id) ?? -1
              return (
              <li key={ws.id}>
                <div>
                  {pull && <span className="setup-step-number">Step {validOrder && activeIndex >= 0 ? activeIndex + 1 : ws.step_sequence}</span>}
                  <strong>{ws.code} · {ws.name}</strong>
                  {pull && (validOrder ? activeIndex === route.size - 1 && activeIndex >= 0 : ws.is_output_station) && <span className="setup-output">Final output</span>}
                  {ws.is_active === false && <span className="text-muted">Inactive</span>}
                </div>
                <div className="setup-actions">
                  {pull && !locked && route.size > 1 && activeIndex >= 0 && (
                    <>
                      <Button type="button" size="sm" variant="outline-secondary" disabled={activeIndex === 0 || reorder.isPending || !!mode}
                        aria-label={`Move ${ws.code} up`} onClick={() => move(activeIndex, -1)}>↑</Button>
                      <Button type="button" size="sm" variant="outline-secondary" disabled={activeIndex === route.size - 1 || reorder.isPending || !!mode}
                        aria-label={`Move ${ws.code} down`} onClick={() => move(activeIndex, 1)}>↓</Button>
                    </>
                  )}
                  <Button type="button" size="sm" variant="outline-primary" onClick={() => onEditStation(ws)}>Edit workstation</Button>
                  {!cell.route_locked && <ConfirmRemove verb="Remove" label="from cell" disabled={!!order || !!mode}
                    detail="The workstation stays in this assembly area and can be assigned to another cell."
                    remove={() => api.removeWorkstationFromCell(cell.id, ws.id)} />}
                </div>
              </li>
              )
            })}
          </ol>
        )}
        {reorder.error && <ErrorAlert error={reorder.error} />}
        {order && (
          <div className="setup-actions">
            <Button type="button" size="sm" disabled={reorder.isPending || locked || !validOrder}
              onClick={() => reorder.mutate(order)}>Save step order</Button>
            <Button type="button" size="sm" variant="outline-secondary" disabled={reorder.isPending}
              onClick={() => { setOrder(null); reorder.reset() }}>Reset order</Button>
          </div>
        )}
        <div className="setup-actions">
          <Button type="button" size="sm" disabled={locked || !!order || !!mode}
            onClick={() => changeMode('add')}>+ Add workstation</Button>
          {!!available.length && <Button type="button" size="sm" variant="outline-primary"
            disabled={locked || !!order || !!mode} onClick={() => changeMode('assign')}>Assign existing workstation</Button>}
          <Button type="button" size="sm" variant="outline-secondary" onClick={onEditCell}>Edit cell</Button>
          {sorted.length === 0 && <ConfirmRemove label="cell" remove={() => api.deleteProductionCell(cell.id)} />}
        </div>
        {mode && (
          <Form className="setup-inline-form" onSubmit={(event) => {
            event.preventDefault()
            append.mutate(mode === 'assign' ? { station_id: selectedStation } : { code: code.trim(), name: name.trim() })
          }}>
            <h3>{mode === 'assign' ? 'Assign existing workstation' : 'New workstation'}</h3>
            <p>Inherits the site and assembly area from {cell.name}.
              {pull && ` The next position is step ${route.size + 1} and becomes final output.`}</p>
            {mode === 'assign' ? (
              <Form.Group className="mb-3" controlId={`${id}-existing`}>
                <Form.Label>Workstation</Form.Label>
                <Form.Select required value={selectedStation} onChange={(e) => setSelectedStation(e.target.value)}>
                  <option value="">Select a workstation</option>
                  {available.map((ws) => <option key={ws.id} value={ws.id}>{ws.code} · {ws.name}</option>)}
                </Form.Select>
              </Form.Group>
            ) : (
              <div className="setup-fields">
                <Form.Group controlId={`${id}-code`}><Form.Label>Code</Form.Label>
                  <Form.Control required maxLength={64} value={code} onChange={(e) => setCode(e.target.value)} />
                </Form.Group>
                <Form.Group controlId={`${id}-name`}><Form.Label>Name</Form.Label>
                  <Form.Control required maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />
                </Form.Group>
              </div>
            )}
            {append.error && <ErrorAlert error={append.error} />}
            <div className="setup-actions">
              <Button type="submit" size="sm" disabled={append.isPending || locked}>
                {mode === 'assign' ? 'Assign workstation' : 'Save workstation'}
              </Button>
              <Button type="button" size="sm" variant="outline-secondary" disabled={append.isPending} onClick={() => changeMode(null)}>Cancel</Button>
            </div>
          </Form>
        )}
      </div>
    </details>
  )
}

export default function SiteSetup() {
  const [editor, setEditor] = useState(null)
  const close = () => setEditor(null)
  const { hash } = useLocation()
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
  const cells = useQuery({
    queryKey: ['organisation', 'production-cells'],
    queryFn: ({ signal }) => api.productionCells({ page_size: 200 }, signal),
  })
  const stations = useQuery({
    queryKey: ['stations', 'setup'],
    queryFn: ({ signal }) => api.stations({ page_size: 200, include_inactive: true }, signal),
  })
  const queries = [tree, departments, areas, cells, stations]
  const pending = queries.some((query) => query.isPending)
  useEffect(() => {
    if (!pending && hash) document.getElementById(hash.slice(1))?.scrollIntoView?.()
  }, [hash, pending])
  const failed = queries.find((query) => query.error)
  if (failed) return <ErrorAlert error={failed.error} onRetry={failed.refetch} />
  if (pending) return <Loading label="Loading site organisation" />

  const site = tree.data?.site
  if (!site) return <Alert variant="warning">No site is configured for this installation.</Alert>
  const departmentList = pageRows(departments.data)
  const areaList = pageRows(areas.data)
  const cellList = pageRows(cells.data)
  const rows = pageRows(stations.data)
  // The tree includes every workstation, including inactive ones not present in a paginated list.
  const treeAreas = [
    ...(tree.data.departments ?? []).flatMap((department) => department.areas),
    ...(tree.data.unassigned_areas ?? []),
  ]
  const workstations = new Map(rows.map((ws) => [ws.id, ws]))
  for (const area of treeAreas) {
    for (const ws of area.workstations ?? []) if (!workstations.has(ws.id)) workstations.set(ws.id, ws)
    for (const cell of area.production_cells ?? []) {
      for (const ws of cell.workstations ?? []) if (!workstations.has(ws.id)) workstations.set(ws.id, ws)
    }
  }
  for (const ws of tree.data.unassigned_workstations ?? []) if (!workstations.has(ws.id)) workstations.set(ws.id, ws)
  const allStations = [...workstations.values()]
  const available = allStations.filter((ws) => !ws.production_cell && ws.is_active !== false)
  const editorNames = { department: 'department', area: 'assembly area', cell: 'production cell', station: 'workstation' }
  return (
    <div className="adm-page setup-page">
      <header className="adm-intro">
        <h1>Site organisation</h1>
        <p>Set up your site, departments, assembly areas, production cells and workstations in one place.</p>
      </header>
      <section id="sites" className="adm-card setup-section" aria-labelledby="site-heading">
        <h2 id="site-heading">Site</h2>
        <p><strong>{site.name}</strong> · {site.code}</p>
      </section>
      <section id="departments" className="adm-card setup-section" aria-labelledby="departments-heading">
        <div className="adm-section-head">
          <h2 id="departments-heading">Departments</h2>
          <Button size="sm" onClick={() => setEditor({ kind: 'department' })}>Add department</Button>
        </div>
        {departmentList.length === 0 ? <p>No departments yet.</p> : <ul className="setup-records">
          {departmentList.map((row) => <li key={row.id}>
            <span>{row.name} ({row.code}){row.is_active === false ? ' · Inactive' : ''}</span>
            <Button size="sm" variant="outline-primary" onClick={() => setEditor({ kind: 'department', row })}>Edit department</Button>
          </li>)}
        </ul>}
      </section>
      <section id="areas" className="adm-card setup-section" aria-labelledby="areas-heading">
        <div className="adm-section-head">
          <h2 id="areas-heading">Assembly areas</h2>
          <Button size="sm" onClick={() => setEditor({ kind: 'area' })}>Add assembly area</Button>
        </div>
        {areaList.length === 0 ? <p>No assembly areas yet.</p> : <ul className="setup-records">
          {areaList.map((row) => <li key={row.id}>
            <span>{row.name} ({row.code}) · {departmentList.find((d) => d.id === row.department)?.name ?? 'No department'}{row.is_active === false ? ' · Inactive' : ''}</span>
            <Button size="sm" variant="outline-primary" onClick={() => setEditor({ kind: 'area', row })}>Edit area</Button>
          </li>)}
        </ul>}
      </section>
      <section id="production-cells" className="adm-card setup-section" aria-labelledby="cell-table-title">
        <div className="adm-section-head">
          <h2 id="cell-table-title">Production cells</h2>
          <Button size="sm" disabled={!areaList.some((area) => area.is_active !== false)}
            onClick={() => setEditor({ kind: 'cell' })}>Add production cell</Button>
        </div>
        {!areaList.some((area) => area.is_active !== false) ? (
          <p>Add an active <a href="#areas">assembly area</a> before creating a production cell.</p>
        ) : <p className="text-muted">Open a cell to add, assign or reorder its workstations.</p>}
        {cellList.map((cell) => (
          <CellWorkstations key={cell.id} cell={cell} area={areaList.find((area) => area.id === cell.area)}
            stations={allStations.filter((ws) => ws.production_cell?.id === cell.id)}
            available={available} onEditCell={() => setEditor({ kind: 'cell', row: cell })}
            onEditStation={(row) => setEditor({ kind: 'station', row })} />
        ))}
        {cellList.length === 0 && <p>No production cells yet.</p>}
      </section>
      <section id="workstations" className="adm-card setup-section" aria-labelledby="ws-table-title">
        <div className="adm-section-head">
          <h2 id="ws-table-title">Workstations</h2>
          <Button size="sm" onClick={() => setEditor({ kind: 'station' })}>Add standalone workstation</Button>
        </div>
        <p className="text-muted">To add or assign a workstation to a cell, open it under <a href="#production-cells">Production cells</a>.</p>
        {allStations.length === 0 ? <p>No workstations yet.</p> : (
          <div className="adm-table-wrap">
            <table className="adm-table">
              <thead><tr><th scope="col">Workstation</th><th scope="col">Hierarchy</th>
                <th scope="col">Pull step</th><th scope="col">Standard manning</th>
                <th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
              <tbody>{allStations.map((row) => (
                <tr key={row.id}>
                  <th scope="row" data-label="Workstation">{row.code} · {row.name}</th>
                  <td data-label="Hierarchy">{hierarchyPath(row)}</td>
                  <td data-label="Pull step">{row.step_sequence ? `Step ${row.step_sequence}${row.is_output_station ? ' · Final output' : ''}` : '—'}</td>
                  <td data-label="Standard manning">{row.standard_manning ?? '—'}</td>
                  <td data-label="Status">{row.is_active === false ? 'Inactive' : 'Active'}</td>
                  <td data-label="Actions">
                    <div className="setup-actions">
                      <Button size="sm" variant="outline-primary" onClick={() => setEditor({ kind: 'station', row })}>Edit workstation</Button>
                      <ConfirmRemove label="workstation" remove={() => api.deleteOrganisationWorkstation(row.id)} />
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
      {editor && (
        <Modal show onHide={close}>
          <Modal.Header closeButton>
            <Modal.Title>{editor.row ? 'Edit' : 'Add'} {editorNames[editor.kind]}</Modal.Title>
          </Modal.Header>
          <Modal.Body>
            {editor.kind === 'station' ? (
              <WorkstationEditor workstation={editor.row} areas={areaList} siteId={site.id} onDone={close} />
            ) : editor.kind === 'cell' ? (
              <ProductionCellEditor cell={editor.row} areas={areaList} siteId={site.id} onDone={close} />
            ) : (
              <HierarchyEditor kind={editor.kind} row={editor.row} departments={departmentList} siteId={site.id} onDone={close} />
            )}
          </Modal.Body>
        </Modal>
      )}
    </div>
  )
}
