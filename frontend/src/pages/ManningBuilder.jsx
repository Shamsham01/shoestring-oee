import { useState } from 'react'
import { Alert, Button, Form, Modal } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { localDayOffset, stationLabel, timeRange, wallTime } from '../manning/board'
import '../manning/manning.css'

function distinct(stations, key) {
  const byId = new Map(stations.map((station) => [station[key]?.id, station[key]]))
  return [...byId.values()].filter(Boolean).sort((a, b) => a.name.localeCompare(b.name))
}

function ShiftOptions({ shifts }) {
  return <>
    <option value="">Whole day</option>
    {shifts.map((row) => (
      <option key={row.id} value={row.id}>{row.name} ({timeRange(row)})</option>
    ))}
  </>
}

function Filters({ filters, setFilters, date, shifts, departments, areas, cells }) {
  return (
    <div className="manning-filters" aria-label="Plan filters" role="group">
      <Form.Group controlId="manning-date">
        <Form.Label>Plan date</Form.Label>
        <Form.Control type="date" value={date} onChange={(e) => setFilters({
          ...filters, date: e.target.value, shift: '',
        })} />
      </Form.Group>
      <Form.Group controlId="manning-shift">
        <Form.Label>Shift</Form.Label>
        <Form.Select value={filters.shift} onChange={(e) => setFilters({ ...filters, shift: e.target.value })}>
          <ShiftOptions shifts={shifts} />
        </Form.Select>
      </Form.Group>
      <Form.Group controlId="manning-department">
        <Form.Label>Department</Form.Label>
        <Form.Select value={filters.department} onChange={(e) => setFilters({
          ...filters, department: e.target.value, area: '', cell: '',
        })}>
          <option value="">All departments</option>
          {departments.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}
        </Form.Select>
      </Form.Group>
      <Form.Group controlId="manning-area">
        <Form.Label>Assembly area</Form.Label>
        <Form.Select value={filters.area} onChange={(e) => setFilters({ ...filters, area: e.target.value, cell: '' })}>
          <option value="">All assembly areas</option>
          {areas.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}
        </Form.Select>
      </Form.Group>
      <Form.Group controlId="manning-cell">
        <Form.Label>Production cell</Form.Label>
        <Form.Select value={filters.cell} onChange={(e) => setFilters({ ...filters, cell: e.target.value })}>
          <option value="">All production cells</option>
          {cells.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}
        </Form.Select>
      </Form.Group>
    </div>
  )
}

function AssignmentRows({ cells, stations, assignments, onAction, renderEditor, loading }) {
  const groups = new Map(stations.map((station) => [station.id, { station, rows: [] }]))
  for (const row of assignments) {
    if (!groups.has(row.workstation.id)) {
      groups.set(row.workstation.id, { station: row.workstation, rows: [] })
    }
    groups.get(row.workstation.id).rows.push(row)
  }
  if (loading) return <Loading label="Loading assignments" />
  if (!groups.size && !cells.length) return <p className="manning-empty">No workstations match these filters.</p>
  const areas = new Map()
  for (const cell of cells) {
    const key = cell.area?.id || 'unassigned-area'
    if (!areas.has(key)) areas.set(key, { name: cell.area?.name || 'No assembly area', cells: new Map() })
    areas.get(key).cells.set(cell.id, { name: cell.name, stations: [] })
  }
  for (const entry of groups.values()) {
    const { station } = entry
    const areaKey = station.area?.id || 'unassigned-area'
    if (!areas.has(areaKey)) areas.set(areaKey, { name: station.area?.name || 'No assembly area', cells: new Map() })
    const area = areas.get(areaKey)
    const cellKey = station.production_cell?.id || 'standalone'
    if (!area.cells.has(cellKey)) area.cells.set(cellKey, {
      name: station.production_cell?.name || 'Standalone workstations', stations: [],
    })
    area.cells.get(cellKey).stations.push(entry)
  }
  return (
    <div className="manning-builder-groups" data-testid="manning-builder-grid">
      {[...areas.entries()].sort(([, a], [, b]) => a.name.localeCompare(b.name)).map(([areaId, area]) => (
        <section className="manning-builder-area" key={areaId} aria-label={area.name}>
          <h2>{area.name}</h2>
          {[...area.cells.entries()].sort(([, a], [, b]) => a.name.localeCompare(b.name)).map(([cellId, cell]) => (
            <section className="manning-builder-cell" key={cellId} aria-label={cell.name}>
              <header className="manning-builder-cell-header">
                <h3>{cell.name}</h3>
                {cell.stations.length > 0 && <span>
                  {cell.stations.filter((entry) => entry.rows.length).length} of {cell.stations.length} workstations assigned
                </span>}
              </header>
              {cell.stations.length === 0 && <p className="manning-empty">No workstations configured for this cell.</p>}
              <div className="manning-builder-grid">
                {cell.stations.sort((a, b) => (a.station.step_sequence ?? Infinity) - (b.station.step_sequence ?? Infinity)
                  || a.station.name.localeCompare(b.station.name)).map(({ station, rows }) => (
                  <section className="manning-builder-station" key={station.id} aria-label={stationLabel(station)}>
                    <header>
                      <div><p>{station.code}</p><h4>{station.name}</h4></div>
                      <Button variant="outline-primary" size="sm" onClick={() => onAction('add', { workstation: station })}
                        aria-label={`Add assignment to ${station.name}`}>+ Add</Button>
                    </header>
                    {rows.length === 0 ? <p className="manning-empty">No assignments yet.</p> : (
                      <ul className="manning-builder-assignments">
                        {rows.sort((a, b) => a.starts_at.localeCompare(b.starts_at)).map((row) => (
                          <li key={row.id}>
                            <div className="manning-builder-slot">
                              <span className="manning-time-chip">{timeRange(row)}</span>
                              <strong>{row.operator.name}</strong>
                              {row.note && <span className="manning-note">{row.note}</span>}
                            </div>
                            <div className="manning-block-actions">
                              <Button variant="outline-secondary" size="sm" onClick={() => onAction('edit', row)}>Edit</Button>
                              <Button variant="outline-primary" size="sm" onClick={() => onAction('split', row)}>Split &amp; move</Button>
                              <Button variant="outline-danger" size="sm" onClick={() => onAction('delete', row)}>Delete</Button>
                            </div>
                            {renderEditor(row)}
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                ))}
              </div>
            </section>
          ))}
        </section>
      ))}
    </div>
  )
}

const DIALOG = {
  add: 'Add assignment', edit: 'Edit assignment', split: 'Split & move assignment',
  delete: 'Delete assignment', copy: 'Copy previous day or shift',
  changePlan: 'Change plan date or shift', deletePlan: 'Delete plan',
}

function EditDialog({ modal, options, shift, visibleStations, date, plan, busy, error, onClose, onSave, inline = false }) {
  const { mode, row } = modal
  const [chooseSource, setChooseSource] = useState(false)
  const [fields, setFields] = useState({
    workstation: mode === 'split' ? '' : (row?.workstation?.id || visibleStations[0]?.id || ''),
    operator: row?.operator?.id || '',
    start_time: mode === 'split' ? '' : wallTime(row?.start_time || shift?.start_time),
    end_time: wallTime(row?.end_time || shift?.end_time),
    note: row?.note || '',
    date: mode === 'copy' ? localDayOffset(date, -1) : date,
    shift: shift?.id || '',
  })
  const choosePlan = mode === 'changePlan' || (mode === 'copy' && chooseSource)
  const alternateDate = choosePlan ? fields.date : ''
  const otherOptions = useQuery({
    queryKey: ['manning', 'options', alternateDate],
    queryFn: ({ signal }) => api.manningOptions({ date: alternateDate }, signal),
    enabled: Boolean(alternateDate && alternateDate !== date),
  })
  const availableShifts = (alternateDate && alternateDate !== date ? otherOptions.data?.shifts : options.shifts) || []
  const field = (key) => ({
    value: fields[key],
    onChange: (event) => setFields((old) => ({ ...old, [key]: event.target.value })),
  })
  const split = mode === 'split'
  const writingAssignment = ['add', 'edit', 'split'].includes(mode)
  const destructive = ['delete', 'deletePlan'].includes(mode)
  const ready = !busy && (!writingAssignment || Boolean(fields.workstation && fields.start_time
    && (split || (fields.operator && fields.end_time))))
    && (!choosePlan || Boolean(alternateDate))
    && (!alternateDate || (!otherOptions.isFetching && !otherOptions.isError
      && (!fields.shift || availableShifts.some((item) => item.id === fields.shift))))
  const Frame = inline ? 'section' : Modal
  const Body = inline ? 'div' : Modal.Body
  const Footer = inline ? 'div' : Modal.Footer
  return (
    <Frame {...(inline ? { className: 'manning-inline-editor' } : { show: true, className: 'manning-builder-dialog', onHide: busy ? undefined : onClose })}
      aria-labelledby="manning-dialog-title">
      <Form onSubmit={(event) => { event.preventDefault(); if (ready) onSave({ ...fields, chooseSource }) }}>
        {inline ? <h3 id="manning-dialog-title">{DIALOG[mode]}</h3> : (
          <Modal.Header closeButton={!busy}><Modal.Title id="manning-dialog-title">{DIALOG[mode]}</Modal.Title></Modal.Header>
        )}
        <Body className="d-flex flex-column gap-3">
          {error && (
            <ErrorAlert error={error} title={error.status === 409 ? 'Schedule conflict' : 'Could not save the plan'} />
          )}
          {writingAssignment && <>
            {split ? <p className="mb-0">Keep <strong>{row.operator.name}</strong> at {row.workstation.name}
              {' '}until the handover time. The rest of {timeRange(row)} moves to the destination.</p> : (
              <Form.Group controlId="manning-operator">
                <Form.Label>Operator</Form.Label>
                <Form.Select required {...field('operator')}>
                  <option value="">Select an operator</option>
                  {row?.operator && !options.operators.some((item) => item.id === row.operator.id)
                    && <option value={row.operator.id}>{row.operator.name}</option>}
                  {options.operators.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </Form.Select>
              </Form.Group>
            )}
            <Form.Group controlId="manning-workstation">
              <Form.Label>{split ? 'Destination workstation' : 'Workstation'}</Form.Label>
              <Form.Select required {...field('workstation')}>
                <option value="">Select a workstation</option>
                {options.workstations.filter((item) => !split || row.workstation.id !== item.id).map((item) => (
                  <option key={item.id} value={item.id}>{stationLabel(item)}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <div className="manning-time-fields">
              <Form.Group controlId="manning-start">
                <Form.Label>{split ? 'Handover time' : 'Start time'}</Form.Label>
                <Form.Control type="time" required {...field('start_time')} />
              </Form.Group>
              {!split && <Form.Group controlId="manning-end">
                <Form.Label>End time</Form.Label>
                <Form.Control type="time" required {...field('end_time')} />
              </Form.Group>}
            </div>
            {!split && <Form.Group controlId="manning-note">
              <Form.Label>Role or note <span className="text-body-secondary">(optional)</span></Form.Label>
              <Form.Control maxLength={80} placeholder="Lead, Trainee, Relief…" {...field('note')} />
            </Form.Group>}
            <p className="text-body-secondary mb-0">Times are local to {options.site.name} ({options.site.time_zone}).</p>
          </>}
          {mode === 'copy' && <>
            <p className="mb-0">Copy the most recent populated plan for {shift?.name || 'whole day'} into
              {' '}<strong>{date}</strong>, or choose a different source.</p>
            <Form.Check id="manning-choose-source" label="Choose a source date and shift"
              checked={chooseSource} onChange={(event) => setChooseSource(event.target.checked)} />
          </>}
          {choosePlan && <>
            <Form.Group controlId="manning-modal-date">
              <Form.Label>{mode === 'copy' ? 'Source date' : 'New plan date'}</Form.Label>
              <Form.Control type="date" required value={fields.date} onChange={(e) => setFields({
                ...fields, date: e.target.value, shift: '',
              })} />
            </Form.Group>
            {otherOptions.error && <ErrorAlert error={otherOptions.error} />}
            <Form.Group controlId="manning-modal-shift">
              <Form.Label>{mode === 'copy' ? 'Source shift' : 'New shift'}</Form.Label>
              <Form.Select {...field('shift')} disabled={otherOptions.isFetching}>
                <ShiftOptions shifts={availableShifts} />
              </Form.Select>
            </Form.Group>
          </>}
          {mode === 'delete' && <p className="mb-0">Remove {row.operator.name} from {row.workstation.name}
            {' '}({timeRange(row)})?</p>}
          {mode === 'deletePlan' && <p className="mb-0">Delete the plan for {plan.date} and all of its assignments?</p>}
        </Body>
        <Footer className={inline ? 'manning-inline-actions' : undefined}>
          <Button variant="outline-secondary" disabled={busy} onClick={onClose}>Cancel</Button>
          <Button variant={destructive ? 'danger' : 'primary'} type="submit" disabled={!ready}>
            {busy ? 'Saving…' : destructive ? 'Confirm delete'
              : mode === 'copy' ? 'Copy assignments' : split ? 'Move remaining block' : 'Save'}
          </Button>
        </Footer>
      </Form>
    </Frame>
  )
}

export default function ManningBuilder() {
  const cache = useQueryClient()
  const [filters, setFilters] = useState({ date: '', shift: '', department: '', area: '', cell: '' })
  const [modal, setModal] = useState(null)
  const [notice, setNotice] = useState('')
  const optionsQuery = useQuery({
    queryKey: ['manning', 'options', filters.date],
    queryFn: ({ signal }) => api.manningOptions({ date: filters.date }, signal),
  })
  const options = optionsQuery.data
  const date = filters.date || options?.date || ''
  const shift = options?.shifts.find((item) => item.id === filters.shift)
  const plans = useQuery({
    queryKey: ['manning', 'plans', date],
    queryFn: ({ signal }) => api.manningPlans({ date }, signal),
    enabled: Boolean(date),
  })
  const plan = plans.data?.find((item) => (item.shift?.id || '') === filters.shift)
  const assignments = useQuery({
    queryKey: ['manning', 'assignments', plan?.id, filters.department, filters.area],
    queryFn: ({ signal }) => api.manningAssignments({
      plan: plan.id, department: filters.department, area: filters.area,
    }, signal),
    enabled: Boolean(plan?.id),
  })
  const stations = options?.workstations || []
  const departmentStations = stations.filter((station) => !filters.department
    || station.department?.id === filters.department)
  const areaStations = departmentStations.filter((station) => !filters.area || station.area?.id === filters.area)
  const visibleStations = areaStations.filter((station) => !filters.cell || station.production_cell?.id === filters.cell)
  const cellOptions = options?.production_cells || distinct(areaStations, 'production_cell')
  const scopedCells = cellOptions.filter((cell) => (!filters.department || cell.department?.id === filters.department)
    && (!filters.area || cell.area?.id === filters.area))
  const visibleCells = scopedCells.filter((cell) => !filters.cell || cell.id === filters.cell)
  const visibleIds = new Set(visibleStations.map((station) => station.id))
  const save = useMutation({
    mutationFn: async (fields) => {
      const { mode, row } = modal
      if (mode === 'copy') return api.copyManningPlan({
        date, shift: shift?.id || null,
        ...(fields.chooseSource && { source_date: fields.date, source_shift: fields.shift || null }),
      })
      if (mode === 'changePlan') return api.updateManningPlan(plan.id, { date: fields.date, shift: fields.shift || null })
      if (mode === 'deletePlan') return api.deleteManningPlan(plan.id)
      if (mode === 'delete') return api.deleteManningAssignment(row.id)
      if (mode === 'split') return api.splitManningAssignment(row.id, {
        workstation: fields.workstation, start_time: fields.start_time,
      })
      const payload = Object.fromEntries(['workstation', 'operator', 'start_time', 'end_time', 'note']
        .map((key) => [key, fields[key]]))
      if (mode === 'edit') return api.updateManningAssignment(row.id, payload)
      let planId = plan?.id
      if (!planId) {
        const created = await api.createManningPlan({ date, shift: shift?.id || null })
        planId = created.id
        cache.setQueryData(['manning', 'plans', date], (old) => [...(old || []), created])
      }
      return api.createManningAssignment({ ...payload, plan: planId })
    },
    onSuccess: (_data, fields) => {
      if (modal.mode === 'changePlan') setFilters((current) => ({ ...current, date: fields.date, shift: fields.shift }))
      setNotice(modal.mode === 'split' ? 'Handover scheduled.' : modal.mode === 'copy'
        ? 'Assignments copied.' : 'Manning plan updated.')
      setModal(null)
    },
    onSettled: () => cache.invalidateQueries({ queryKey: ['manning'] }),
  })
  function onAction(mode, row) {
    save.reset()
    setNotice('')
    setModal({ mode, row })
  }
  const scoped = new URLSearchParams({ kiosk: '1' })
  for (const key of ['date', 'shift', 'department', 'area']) {
    if (filters[key]) scoped.set(key, filters[key])
  }
  if (filters.date && !filters.shift) scoped.set('shift', 'none')
  const failure = optionsQuery.error || plans.error || assignments.error
  function editor(inline = false) {
    return (
      <EditDialog key={`${modal.mode}-${modal.row?.id || ''}`} modal={modal} options={options}
        shift={shift} date={date} plan={plan} inline={inline} visibleStations={visibleStations}
        busy={save.isPending} error={save.error} onClose={() => setModal(null)} onSave={save.mutate} />
    )
  }
  const canEdit = Boolean(options && date && plans.isSuccess && !failure)
  return (
    <div className="manning-builder">
      <header className="manning-builder-head">
        <div>
          <p className="manning-eyebrow">Production planning</p>
          <h1>Manning board</h1>
          <p>Plan who is on each workstation, including timed handovers between stations.</p>
        </div>
        <Link className="btn btn-outline-secondary" to={`/tv/manning?${scoped}`}>Open live board</Link>
      </header>
      {failure && <ErrorAlert error={failure} />}
      {!options && !failure && <Loading label="Loading manning options" />}
      {options && <>
        <Filters filters={filters} setFilters={setFilters} date={date} shifts={options.shifts}
          departments={distinct(stations, 'department')} areas={distinct(departmentStations, 'area')}
          cells={scopedCells} />
        <div className="manning-builder-actions">
          <Button disabled={!canEdit || !visibleStations.length} onClick={() => onAction('add')}>Add assignment</Button>
          <Button disabled={!canEdit} variant="outline-primary" onClick={() => onAction('copy')}>Copy previous day/shift</Button>
          {plan && <>
            <Button disabled={!canEdit} variant="outline-secondary" onClick={() => onAction('changePlan')}>Plan settings</Button>
            <Button disabled={!canEdit} variant="outline-danger" onClick={() => onAction('deletePlan')}>Delete plan</Button>
          </>}
          <div className="manning-day-actions" role="group" aria-label="Plan date shortcuts">
            <Button size="sm" variant="outline-secondary" disabled={!date || save.isPending}
              onClick={() => setFilters((old) => ({ ...old, date: localDayOffset(date, -1), shift: '' }))}>
              Previous day
            </Button>
            <Button size="sm" variant="outline-secondary" disabled={!filters.date || save.isPending}
              onClick={() => setFilters((old) => ({ ...old, date: '', shift: '' }))}>Today</Button>
            <Button size="sm" variant="outline-secondary" disabled={!date || save.isPending}
              onClick={() => setFilters((old) => ({ ...old, date: localDayOffset(date, 1), shift: '' }))}>
              Next day
            </Button>
          </div>
        </div>
        {notice && <Alert variant="success" role="status">{notice}</Alert>}
        {canEdit && <AssignmentRows cells={visibleCells} stations={visibleStations} assignments={(assignments.data || []).filter((row) => !filters.cell || visibleIds.has(row.workstation.id))}
          loading={Boolean(plan && assignments.isPending)} onAction={onAction}
          renderEditor={(row) => modal?.mode === 'edit' && modal.row.id === row.id ? editor(true) : null} />}
      </>}
      {modal && options && modal.mode !== 'edit' && editor()}
    </div>
  )
}
