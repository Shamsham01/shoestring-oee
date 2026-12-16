import { useMemo, useState } from 'react'
import {
  Alert, Button, Form, Modal, Nav, Tab,
} from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import '../styles/admin.css'

const WEEKDAYS = [
  { iso: 1, label: 'Mon' },
  { iso: 2, label: 'Tue' },
  { iso: 3, label: 'Wed' },
  { iso: 4, label: 'Thu' },
  { iso: 5, label: 'Fri' },
  { iso: 6, label: 'Sat' },
  { iso: 7, label: 'Sun' },
]

const SCOPE_CHOICES = [
  { value: 'site', label: 'Whole site' },
  { value: 'department', label: 'One department' },
  { value: 'assembly_area', label: 'One assembly area' },
  { value: 'workstation', label: 'One workstation' },
]

const SEGMENT_LABELS = {
  planned_production: 'Planned production',
  break: 'Break',
  holiday: 'Holiday',
  overtime: 'Overtime',
  planned_non_production: 'Planned non-production',
}

function formatTime(value) {
  if (!value) return '—'
  return String(value).slice(0, 5)
}

function formatDays(days) {
  if (!days?.length) return 'Every day in range'
  const labels = WEEKDAYS.filter((day) => days.includes(day.iso)).map((day) => day.label)
  return labels.join(', ') || '—'
}

function sitesFromStations(stations) {
  const map = new Map()
  for (const row of stations) {
    if (!row.site) continue
    const label = row.site_detail
      ? `${row.site_detail.code} — ${row.site_detail.name}`
      : String(row.site)
    map.set(String(row.site), label)
  }
  return [...map.entries()].map(([id, label]) => ({ id, label }))
}

function defaultWeekdays() {
  return [1, 2, 3, 4, 5]
}

function WorkingDayPicker({ value, onChange, idPrefix }) {
  return (
    <fieldset>
      <legend className="form-label mb-2">Working days</legend>
      <div className="d-flex flex-wrap gap-3">
        {WEEKDAYS.map((day) => {
          const checked = value.includes(day.iso)
          const controlId = `${idPrefix}-day-${day.iso}`
          return (
            <Form.Check
              key={day.iso}
              type="checkbox"
              id={controlId}
              label={day.label}
              checked={checked}
              onChange={() => {
                if (checked) onChange(value.filter((iso) => iso !== day.iso))
                else onChange([...value, day.iso].sort((a, b) => a - b))
              }}
            />
          )
        })}
      </div>
    </fieldset>
  )
}

function DeleteConfirmModal({
  show, title, body, onHide, onConfirm, pending,
}) {
  return (
    <Modal show={show} onHide={onHide} aria-labelledby="calendar-delete-title">
      <Modal.Header closeButton>
        <Modal.Title id="calendar-delete-title">{title}</Modal.Title>
      </Modal.Header>
      <Modal.Body>{body}</Modal.Body>
      <Modal.Footer>
        <Button variant="outline-secondary" onClick={onHide}>Cancel</Button>
        <Button variant="danger" onClick={onConfirm} disabled={pending}>
          {pending ? 'Removing…' : 'Delete'}
        </Button>
      </Modal.Footer>
    </Modal>
  )
}

function ShiftSection({ sites, shifts, onRefresh }) {
  const [showCreate, setShowCreate] = useState(false)
  const [editRow, setEditRow] = useState(null)
  const [deleteRow, setDeleteRow] = useState(null)
  const [error, setError] = useState('')

  const emptyForm = useMemo(() => ({
    site: sites[0]?.id ?? '',
    name: '',
    local_start: '06:00',
    local_end: '14:00',
    effective_from: '',
    effective_to: '',
    working_days: defaultWeekdays(),
  }), [sites])

  const [form, setForm] = useState(emptyForm)

  const save = useMutation({
    mutationFn: () => {
      const body = {
        site: form.site,
        name: form.name.trim(),
        local_start: form.local_start.length === 5 ? `${form.local_start}:00` : form.local_start,
        local_end: form.local_end.length === 5 ? `${form.local_end}:00` : form.local_end,
        effective_from: form.effective_from,
        effective_to: form.effective_to || null,
        working_days: form.working_days,
      }
      return editRow
        ? api.patchCalendarShift(editRow.id, body)
        : api.createCalendarShift(body)
    },
    onSuccess: () => {
      setError('')
      setShowCreate(false)
      setEditRow(null)
      setForm(emptyForm)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not save the shift.'),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteCalendarShift(deleteRow.id),
    onSuccess: () => {
      setDeleteRow(null)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not delete the shift.'),
  })

  function openCreate() {
    setError('')
    setForm(emptyForm)
    setEditRow(null)
    setShowCreate(true)
  }

  function openEdit(row) {
    setError('')
    setEditRow(row)
    setForm({
      site: String(row.site),
      name: row.name,
      local_start: formatTime(row.local_start),
      local_end: formatTime(row.local_end),
      effective_from: row.effective_from,
      effective_to: row.effective_to ?? '',
      working_days: [...row.working_days],
    })
    setShowCreate(true)
  }

  function validateAndSave(event) {
    event.preventDefault()
    setError('')
    if (!form.site) {
      setError('Choose a site.')
      return
    }
    if (!form.name.trim()) {
      setError('Name is required.')
      return
    }
    if (!form.effective_from) {
      setError('Effective from date is required.')
      return
    }
    if (form.working_days.length === 0) {
      setError('Choose at least one working day.')
      return
    }
    save.mutate()
  }

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-shifts-title">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <h2 id="calendar-shifts-title" className="h4 mb-0">Shift definitions</h2>
        <Button type="button" onClick={openCreate} data-testid="calendar-shift-create-open">
          New shift
        </Button>
      </div>
      <p className="adm-lead mb-0">
        Local start and end times follow each site&apos;s time zone. Overnight shifts end on the next date.
      </p>
      {error && !showCreate && <Alert variant="danger">{error}</Alert>}
      {shifts.length === 0
        ? <p className="adm-note">No shifts are defined yet.</p>
        : (
          <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="calendar-shifts-title">
            <table className="adm-table" data-testid="calendar-shifts-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Hours (local)</th>
                  <th scope="col">Working days</th>
                  <th scope="col">Effective</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {shifts.map((row) => (
                  <tr key={row.id}>
                    <th scope="row">{row.name}</th>
                    <td className="ss-mono">{formatTime(row.local_start)} – {formatTime(row.local_end)}</td>
                    <td>{formatDays(row.working_days)}</td>
                    <td className="ss-mono">
                      {row.effective_from}
                      {row.effective_to ? ` – ${row.effective_to}` : ' – open'}
                    </td>
                    <td className="text-nowrap">
                      <Button type="button" size="sm" variant="outline-primary" className="me-2"
                        onClick={() => openEdit(row)}>Edit</Button>
                      <Button type="button" size="sm" variant="outline-danger"
                        onClick={() => setDeleteRow(row)}>Delete</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      <Modal show={showCreate} onHide={() => { setShowCreate(false); setEditRow(null) }} size="lg"
        aria-labelledby="calendar-shift-form-title">
        <Modal.Header closeButton>
          <Modal.Title id="calendar-shift-form-title">
            {editRow ? 'Edit shift' : 'New shift'}
          </Modal.Title>
        </Modal.Header>
        <Form onSubmit={validateAndSave}>
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <Form.Group controlId="calendar-shift-site">
              <Form.Label>Site</Form.Label>
              <Form.Select
                value={form.site}
                onChange={(event) => setForm((current) => ({ ...current, site: event.target.value }))}
                required
                disabled={Boolean(editRow)}
              >
                <option value="">Select a site</option>
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>{site.label}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-shift-name">
              <Form.Label>Name</Form.Label>
              <Form.Control
                value={form.name}
                onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
                required
              />
            </Form.Group>
            <div className="row g-3">
              <Form.Group className="col-md-6" controlId="calendar-shift-start">
                <Form.Label>Local start</Form.Label>
                <Form.Control
                  type="time"
                  value={form.local_start}
                  onChange={(event) => setForm((current) => ({ ...current, local_start: event.target.value }))}
                  required
                />
              </Form.Group>
              <Form.Group className="col-md-6" controlId="calendar-shift-end">
                <Form.Label>Local end</Form.Label>
                <Form.Control
                  type="time"
                  value={form.local_end}
                  onChange={(event) => setForm((current) => ({ ...current, local_end: event.target.value }))}
                  required
                />
              </Form.Group>
            </div>
            <WorkingDayPicker
              idPrefix="calendar-shift"
              value={form.working_days}
              onChange={(days) => setForm((current) => ({ ...current, working_days: days }))}
            />
            <div className="row g-3">
              <Form.Group className="col-md-6" controlId="calendar-shift-from">
                <Form.Label>Effective from</Form.Label>
                <Form.Control
                  type="date"
                  value={form.effective_from}
                  onChange={(event) => setForm((current) => (
                    { ...current, effective_from: event.target.value }
                  ))}
                  required
                />
              </Form.Group>
              <Form.Group className="col-md-6" controlId="calendar-shift-to">
                <Form.Label>Effective to</Form.Label>
                <Form.Control
                  type="date"
                  value={form.effective_to}
                  onChange={(event) => setForm((current) => (
                    { ...current, effective_to: event.target.value }
                  ))}
                />
                <Form.Text>Leave empty when the shift stays in force.</Form.Text>
              </Form.Group>
            </div>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button"
              onClick={() => { setShowCreate(false); setEditRow(null) }}>Cancel</Button>
            <Button type="submit" disabled={save.isPending} data-testid="calendar-shift-save">
              {save.isPending ? 'Saving…' : 'Save shift'}
            </Button>
          </Modal.Footer>
        </Form>
      </Modal>
      <DeleteConfirmModal
        show={Boolean(deleteRow)}
        title="Delete shift"
        body={deleteRow ? <>Remove <strong>{deleteRow.name}</strong>? Assignments must be removed first.</> : null}
        onHide={() => setDeleteRow(null)}
        onConfirm={() => remove.mutate()}
        pending={remove.isPending}
      />
    </section>
  )
}

const EMPTY_ASSIGNMENT = {
  site: '', name: '', shift: '', effective_from: '', effective_to: '',
  scope: 'site', department: '', assembly_area: '', workstation: '',
}

function assignmentScope(form) {
  if (form.scope === 'department') return { department: form.department || null }
  if (form.scope === 'assembly_area') return { assembly_area: form.assembly_area || null }
  if (form.scope === 'workstation') return { workstation: form.workstation || null }
  return {}
}

function scopeLabel(row, departmentsById, areasById, stationsById) {
  if (row.level === 'workstation') {
    const station = stationsById[String(row.workstation)]
    return station ? `${station.code} — ${station.name}` : 'One workstation'
  }
  if (row.level === 'assembly_area') {
    const area = areasById[String(row.assembly_area)]
    return area ? `${area.code} — ${area.name}` : 'One assembly area'
  }
  if (row.level === 'department') {
    const department = departmentsById[String(row.department)]
    return department ? `${department.code} — ${department.name}` : 'One department'
  }
  return 'Whole site'
}

function AssignmentSection({
  sites, shifts, assignments, stations, departments, areas, onRefresh,
}) {
  const [showCreate, setShowCreate] = useState(false)
  const [deleteRow, setDeleteRow] = useState(null)
  const [error, setError] = useState('')
  const [form, setForm] = useState(EMPTY_ASSIGNMENT)

  const departmentsById = useMemo(
    () => Object.fromEntries(departments.map((row) => [String(row.id), row])),
    [departments],
  )
  const areasById = useMemo(
    () => Object.fromEntries(areas.map((row) => [String(row.id), row])),
    [areas],
  )

  const create = useMutation({
    mutationFn: () => api.createCalendarAssignment({
      site: form.site,
      name: form.name.trim(),
      shift: form.shift,
      effective_from: form.effective_from,
      effective_to: form.effective_to || null,
      department: null,
      assembly_area: null,
      workstation: null,
      ...assignmentScope(form),
    }),
    onSuccess: () => {
      setShowCreate(false)
      setError('')
      setForm(EMPTY_ASSIGNMENT)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not create the assignment.'),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteCalendarAssignment(deleteRow.id),
    onSuccess: () => {
      setDeleteRow(null)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not delete the assignment.'),
  })

  const shiftById = useMemo(
    () => Object.fromEntries(shifts.map((row) => [row.id, row])),
    [shifts],
  )

  const siteStations = useMemo(
    () => stations.filter((row) => String(row.site) === form.site),
    [stations, form.site],
  )

  const siteDepartments = useMemo(
    () => departments.filter((row) => String(row.site) === form.site),
    [departments, form.site],
  )

  const siteAreas = useMemo(
    () => areas.filter((row) => String(row.site) === form.site),
    [areas, form.site],
  )

  const stationsById = useMemo(
    () => Object.fromEntries(stations.map((row) => [String(row.id), row])),
    [stations],
  )

  function submit(event) {
    event.preventDefault()
    setError('')
    if (!form.site || !form.shift || !form.name.trim() || !form.effective_from) {
      setError('Site, shift, name, and effective from are required.')
      return
    }
    if (form.scope === 'department' && !form.department) {
      setError('Choose a department.')
      return
    }
    if (form.scope === 'assembly_area' && !form.assembly_area) {
      setError('Choose an assembly area.')
      return
    }
    if (form.scope === 'workstation' && !form.workstation) {
      setError('Choose a workstation.')
      return
    }
    create.mutate()
  }

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-assignments-title">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <h2 id="calendar-assignments-title" className="h4 mb-0">Shift assignments</h2>
        <Button type="button" onClick={() => {
          setError('')
          setForm(EMPTY_ASSIGNMENT)
          setShowCreate(true)
        }}
        >
          New assignment
        </Button>
      </div>
      <p className="adm-lead mb-0">
        Assign shifts to the whole site, one department, one assembly area, or one workstation.
        More specific assignments override broader ones. A workstation with no assembly area does
        not inherit a department or area assignment.
      </p>
      {error && !showCreate && <Alert variant="danger">{error}</Alert>}
      {assignments.length === 0
        ? <p className="adm-note">No assignments yet. Planned time needs at least one assignment.</p>
        : (
          <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby="calendar-assignments-title">
            <table className="adm-table" data-testid="calendar-assignments-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Shift</th>
                  <th scope="col">Scope</th>
                  <th scope="col">Effective</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {assignments.map((row) => (
                  <tr key={row.id}>
                    <th scope="row">{row.name}</th>
                    <td>{shiftById[row.shift]?.name ?? '—'}</td>
                    <td>{scopeLabel(row, departmentsById, areasById, stationsById)}</td>
                    <td className="ss-mono">
                      {row.effective_from}
                      {row.effective_to ? ` – ${row.effective_to}` : ' – open'}
                    </td>
                    <td>
                      <Button type="button" size="sm" variant="outline-danger"
                        onClick={() => setDeleteRow(row)}>Delete</Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      <Modal show={showCreate} onHide={() => setShowCreate(false)} aria-labelledby="calendar-assignment-form-title">
        <Modal.Header closeButton>
          <Modal.Title id="calendar-assignment-form-title">New assignment</Modal.Title>
        </Modal.Header>
        <Form onSubmit={submit}>
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <Form.Group controlId="calendar-assignment-site">
              <Form.Label>Site</Form.Label>
              <Form.Select
                value={form.site}
                onChange={(event) => setForm((current) => (
                  {
                    ...current,
                    site: event.target.value,
                    department: '',
                    assembly_area: '',
                    workstation: '',
                  }
                ))}
                required
              >
                <option value="">Select a site</option>
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>{site.label}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-assignment-shift">
              <Form.Label>Shift</Form.Label>
              <Form.Select
                value={form.shift}
                onChange={(event) => setForm((current) => ({ ...current, shift: event.target.value }))}
                required
              >
                <option value="">Select a shift</option>
                {shifts.filter((row) => String(row.site) === form.site || !form.site).map((row) => (
                  <option key={row.id} value={row.id}>{row.name}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-assignment-scope">
              <Form.Label>Scope</Form.Label>
              <Form.Select
                value={form.scope}
                onChange={(event) => setForm((current) => ({
                  ...current,
                  scope: event.target.value,
                  department: '',
                  assembly_area: '',
                  workstation: '',
                }))}
                data-testid="calendar-assignment-scope"
              >
                {SCOPE_CHOICES.map((choice) => (
                  <option key={choice.value} value={choice.value}>{choice.label}</option>
                ))}
              </Form.Select>
              <Form.Text>
                More specific scopes override broader ones: workstation, then assembly area, then
                department, then the whole site. A workstation with no assembly area does not
                inherit a department or area assignment.
              </Form.Text>
            </Form.Group>
            {form.scope === 'department' && (
              <Form.Group controlId="calendar-assignment-department">
                <Form.Label>Department</Form.Label>
                <Form.Select
                  value={form.department}
                  onChange={(event) => setForm((current) => (
                    { ...current, department: event.target.value }
                  ))}
                  disabled={!form.site}
                  required
                  data-testid="calendar-assignment-department"
                >
                  <option value="">Select a department</option>
                  {siteDepartments.map((row) => (
                    <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
                  ))}
                </Form.Select>
              </Form.Group>
            )}
            {form.scope === 'assembly_area' && (
              <Form.Group controlId="calendar-assignment-area">
                <Form.Label>Assembly area</Form.Label>
                <Form.Select
                  value={form.assembly_area}
                  onChange={(event) => setForm((current) => (
                    { ...current, assembly_area: event.target.value }
                  ))}
                  disabled={!form.site}
                  required
                  data-testid="calendar-assignment-area"
                >
                  <option value="">Select an assembly area</option>
                  {siteAreas.map((row) => (
                    <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
                  ))}
                </Form.Select>
              </Form.Group>
            )}
            {form.scope === 'workstation' && (
              <Form.Group controlId="calendar-assignment-workstation">
                <Form.Label>Workstation</Form.Label>
                <Form.Select
                  value={form.workstation}
                  onChange={(event) => setForm((current) => (
                    { ...current, workstation: event.target.value }
                  ))}
                  disabled={!form.site}
                  required
                  data-testid="calendar-assignment-workstation"
                >
                  <option value="">Select a workstation</option>
                  {siteStations.map((row) => (
                    <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
                  ))}
                </Form.Select>
              </Form.Group>
            )}
            <Form.Group controlId="calendar-assignment-name">
              <Form.Label>Name</Form.Label>
              <Form.Control
                value={form.name}
                onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
                required
              />
            </Form.Group>
            <MotionDateFields form={form} setForm={setForm} idPrefix="calendar-assignment" />
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>Create assignment</Button>
          </Modal.Footer>
        </Form>
      </Modal>
      <DeleteConfirmModal
        show={Boolean(deleteRow)}
        title="Delete assignment"
        body={deleteRow ? <>Remove assignment <strong>{deleteRow.name}</strong>?</> : null}
        onHide={() => setDeleteRow(null)}
        onConfirm={() => remove.mutate()}
        pending={remove.isPending}
      />
    </section>
  )
}

function MotionDateFields({ form, setForm, idPrefix }) {
  return (
    <div className="row g-3">
      <Form.Group className="col-md-6" controlId={`${idPrefix}-from`}>
        <Form.Label>Effective from</Form.Label>
        <Form.Control
          type="date"
          value={form.effective_from}
          onChange={(event) => setForm((current) => (
            { ...current, effective_from: event.target.value }
          ))}
          required
        />
      </Form.Group>
      <Form.Group className="col-md-6" controlId={`${idPrefix}-to`}>
        <Form.Label>Effective to</Form.Label>
        <Form.Control
          type="date"
          value={form.effective_to}
          onChange={(event) => setForm((current) => (
            { ...current, effective_to: event.target.value }
          ))}
        />
      </Form.Group>
    </div>
  )
}

function BreakSection({ sites, shifts, breaks, onRefresh }) {
  const [showCreate, setShowCreate] = useState(false)
  const [deleteRow, setDeleteRow] = useState(null)
  const [error, setError] = useState('')
  const [form, setForm] = useState({
    site: '', shift: '', name: '', local_start: '12:00', local_end: '12:30', effective_from: '',
  })

  const create = useMutation({
    mutationFn: () => api.createCalendarBreak({
      site: form.site,
      shift: form.shift,
      name: form.name.trim(),
      local_start: `${form.local_start}:00`,
      local_end: `${form.local_end}:00`,
      effective_from: form.effective_from,
      effective_to: null,
    }),
    onSuccess: () => {
      setShowCreate(false)
      setError('')
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not create the break.'),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteCalendarBreak(deleteRow.id),
    onSuccess: () => {
      setDeleteRow(null)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not delete the break.'),
  })

  const shiftById = useMemo(
    () => Object.fromEntries(shifts.map((row) => [row.id, row])),
    [shifts],
  )

  function onShiftChange(shiftId) {
    const shift = shifts.find((row) => row.id === shiftId)
    setForm((current) => ({
      ...current,
      shift: shiftId,
      site: shift ? String(shift.site) : current.site,
    }))
  }

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-breaks-title">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <h2 id="calendar-breaks-title" className="h4 mb-0">Planned breaks</h2>
        <Button type="button" onClick={() => setShowCreate(true)}>New break</Button>
      </div>
      {error && !showCreate && <Alert variant="danger">{error}</Alert>}
      {breaks.length === 0
        ? <p className="adm-note">No planned breaks yet.</p>
        : (
          <MotionTable
            id="calendar-breaks"
            testId="calendar-breaks-table"
            rows={breaks}
            columns={[
              { key: 'name', header: 'Name', cell: (row) => row.name },
              { key: 'shift', header: 'Shift', cell: (row) => shiftById[row.shift]?.name ?? '—' },
              { key: 'hours', header: 'Local window', cell: (row) => `${formatTime(row.local_start)} – ${formatTime(row.local_end)}` },
              { key: 'from', header: 'Effective from', cell: (row) => row.effective_from, mono: true },
            ]}
            onDelete={setDeleteRow}
          />
        )}
      <Modal show={showCreate} onHide={() => setShowCreate(false)} aria-labelledby="calendar-break-form-title">
        <Modal.Header closeButton>
          <Modal.Title id="calendar-break-form-title">New break</Modal.Title>
        </Modal.Header>
        <Form onSubmit={(event) => {
          event.preventDefault()
          setError('')
          if (!form.site || !form.shift || !form.name.trim() || !form.effective_from) {
            setError('Shift, name, and effective from are required.')
            return
          }
          create.mutate()
        }}
        >
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <Form.Group controlId="calendar-break-shift">
              <Form.Label>Shift</Form.Label>
              <Form.Select value={form.shift} onChange={(event) => onShiftChange(event.target.value)} required>
                <option value="">Select a shift</option>
                {shifts.map((row) => (
                  <option key={row.id} value={row.id}>{row.name}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-break-name">
              <Form.Label>Name</Form.Label>
              <Form.Control
                value={form.name}
                onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
                required
              />
            </Form.Group>
            <div className="row g-3">
              <Form.Group className="col-md-6" controlId="calendar-break-start">
                <Form.Label>Local start</Form.Label>
                <Form.Control type="time" value={form.local_start}
                  onChange={(event) => setForm((current) => ({ ...current, local_start: event.target.value }))}
                  required
                />
              </Form.Group>
              <Form.Group className="col-md-6" controlId="calendar-break-end">
                <Form.Label>Local end</Form.Label>
                <Form.Control type="time" value={form.local_end}
                  onChange={(event) => setForm((current) => ({ ...current, local_end: event.target.value }))}
                  required
                />
              </Form.Group>
            </div>
            <Form.Group controlId="calendar-break-from">
              <Form.Label>Effective from</Form.Label>
              <Form.Control type="date" value={form.effective_from}
                onChange={(event) => setForm((current) => ({ ...current, effective_from: event.target.value }))}
                required
              />
            </Form.Group>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>Create break</Button>
          </Modal.Footer>
        </Form>
      </Modal>
      <DeleteConfirmModal
        show={Boolean(deleteRow)}
        title="Delete break"
        body={deleteRow ? <>Remove break <strong>{deleteRow.name}</strong>?</> : null}
        onHide={() => setDeleteRow(null)}
        onConfirm={() => remove.mutate()}
        pending={remove.isPending}
      />
    </section>
  )
}

function HolidaySection({ sites, holidays, onRefresh }) {
  const [showCreate, setShowCreate] = useState(false)
  const [deleteRow, setDeleteRow] = useState(null)
  const [error, setError] = useState('')
  const [form, setForm] = useState({
    site: '', name: '', effective_from: '', effective_to: '',
  })

  const create = useMutation({
    mutationFn: () => api.createCalendarHoliday({
      site: form.site,
      name: form.name.trim(),
      effective_from: form.effective_from,
      effective_to: form.effective_to || form.effective_from,
    }),
    onSuccess: () => {
      setShowCreate(false)
      setError('')
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not create the holiday.'),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteCalendarHoliday(deleteRow.id),
    onSuccess: () => {
      setDeleteRow(null)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not delete the holiday.'),
  })

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-holidays-title">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <h2 id="calendar-holidays-title" className="h4 mb-0">Holidays and shutdowns</h2>
        <Button type="button" onClick={() => setShowCreate(true)}>New holiday</Button>
      </div>
      {error && !showCreate && <Alert variant="danger">{error}</Alert>}
      {holidays.length === 0
        ? <p className="adm-note">No holidays or shutdowns yet.</p>
        : (
          <MotionTable
            id="calendar-holidays"
            testId="calendar-holidays-table"
            rows={holidays}
            columns={[
              { key: 'name', header: 'Name', cell: (row) => row.name },
              { key: 'level', header: 'Scope', cell: (row) => row.level },
              {
                key: 'dates',
                header: 'Dates',
                mono: true,
                cell: (row) => (
                  row.effective_to && row.effective_to !== row.effective_from
                    ? `${row.effective_from} – ${row.effective_to}`
                    : row.effective_from
                ),
              },
            ]}
            onDelete={setDeleteRow}
          />
        )}
      <Modal show={showCreate} onHide={() => setShowCreate(false)} aria-labelledby="calendar-holiday-form-title">
        <Modal.Header closeButton>
          <Modal.Title id="calendar-holiday-form-title">New holiday</Modal.Title>
        </Modal.Header>
        <Form onSubmit={(event) => {
          event.preventDefault()
          setError('')
          if (!form.site || !form.name.trim() || !form.effective_from) {
            setError('Site, name, and start date are required.')
            return
          }
          create.mutate()
        }}
        >
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <Form.Group controlId="calendar-holiday-site">
              <Form.Label>Site</Form.Label>
              <Form.Select
                value={form.site}
                onChange={(event) => setForm((current) => ({ ...current, site: event.target.value }))}
                required
              >
                <option value="">Select a site</option>
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>{site.label}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-holiday-name">
              <Form.Label>Name</Form.Label>
              <Form.Control
                value={form.name}
                onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
                required
              />
            </Form.Group>
            <MotionDateFields form={form} setForm={setForm} idPrefix="calendar-holiday" />
            <Form.Text>For a single day, leave effective to empty or match the start date.</Form.Text>
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>Create holiday</Button>
          </Modal.Footer>
        </Form>
      </Modal>
      <DeleteConfirmModal
        show={Boolean(deleteRow)}
        title="Delete holiday"
        body={deleteRow ? <>Remove <strong>{deleteRow.name}</strong>?</> : null}
        onHide={() => setDeleteRow(null)}
        onConfirm={() => remove.mutate()}
        pending={remove.isPending}
      />
    </section>
  )
}

function ExceptionSection({ shifts, exceptions, onRefresh }) {
  const [showCreate, setShowCreate] = useState(false)
  const [deleteRow, setDeleteRow] = useState(null)
  const [error, setError] = useState('')
  const [form, setForm] = useState({
    site: '', name: '', kind: 'CANCEL', shift: '', effective_from: '', effective_to: '',
    local_start: '', local_end: '',
  })

  const create = useMutation({
    mutationFn: () => {
      const body = {
        site: form.site,
        name: form.name.trim(),
        kind: form.kind,
        shift: form.shift || null,
        effective_from: form.effective_from,
        effective_to: form.effective_to || form.effective_from,
        working_days: [],
      }
      if (form.kind === 'REPLACE') {
        body.local_start = `${form.local_start}:00`
        body.local_end = `${form.local_end}:00`
      }
      return api.createCalendarException(body)
    },
    onSuccess: () => {
      setShowCreate(false)
      setError('')
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not create the exception.'),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteCalendarException(deleteRow.id),
    onSuccess: () => {
      setDeleteRow(null)
      onRefresh()
    },
    onError: (err) => setError(err.message || 'Could not delete the exception.'),
  })

  function onShiftPick(shiftId) {
    const shift = shifts.find((row) => row.id === shiftId)
    setForm((current) => ({
      ...current,
      shift: shiftId,
      site: shift ? String(shift.site) : current.site,
    }))
  }

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-exceptions-title">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-2">
        <h2 id="calendar-exceptions-title" className="h4 mb-0">Calendar exceptions</h2>
        <Button type="button" onClick={() => setShowCreate(true)}>New exception</Button>
      </div>
      <p className="adm-lead mb-0">Cancel a scheduled shift for specific dates or replace its local hours.</p>
      {error && !showCreate && <Alert variant="danger">{error}</Alert>}
      {exceptions.length === 0
        ? <p className="adm-note">No exceptions yet.</p>
        : (
          <MotionTable
            id="calendar-exceptions"
            testId="calendar-exceptions-table"
            rows={exceptions}
            columns={[
              { key: 'name', header: 'Name', cell: (row) => row.name },
              { key: 'kind', header: 'Kind', cell: (row) => row.kind },
              { key: 'dates', header: 'Dates', mono: true, cell: (row) => `${row.effective_from}${row.effective_to && row.effective_to !== row.effective_from ? ` – ${row.effective_to}` : ''}` },
            ]}
            onDelete={setDeleteRow}
          />
        )}
      <Modal show={showCreate} onHide={() => setShowCreate(false)} aria-labelledby="calendar-exception-form-title">
        <Modal.Header closeButton>
          <Modal.Title id="calendar-exception-form-title">New exception</Modal.Title>
        </Modal.Header>
        <Form onSubmit={(event) => {
          event.preventDefault()
          setError('')
          if (!form.site || !form.name.trim() || !form.effective_from) {
            setError('Site, name, and dates are required.')
            return
          }
          if (form.kind === 'REPLACE' && (!form.shift || !form.local_start || !form.local_end)) {
            setError('A replacement needs a shift and local times.')
            return
          }
          if (form.kind === 'CANCEL' && !form.shift) {
            setError('Pick the shift to cancel.')
            return
          }
          create.mutate()
        }}
        >
          <Modal.Body className="d-grid gap-3">
            {error && <Alert variant="danger">{error}</Alert>}
            <Form.Group controlId="calendar-exception-kind">
              <Form.Label>Kind</Form.Label>
              <Form.Select
                value={form.kind}
                onChange={(event) => setForm((current) => ({ ...current, kind: event.target.value }))}
              >
                <option value="CANCEL">Cancel shift</option>
                <option value="REPLACE">Replace hours</option>
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-exception-shift">
              <Form.Label>Shift</Form.Label>
              <Form.Select value={form.shift} onChange={(event) => onShiftPick(event.target.value)} required>
                <option value="">Select a shift</option>
                {shifts.map((row) => (
                  <option key={row.id} value={row.id}>{row.name}</option>
                ))}
              </Form.Select>
            </Form.Group>
            <Form.Group controlId="calendar-exception-name">
              <Form.Label>Name</Form.Label>
              <Form.Control
                value={form.name}
                onChange={(event) => setForm((current) => ({ ...current, name: event.target.value }))}
                required
              />
            </Form.Group>
            <MotionDateFields form={form} setForm={setForm} idPrefix="calendar-exception" />
            {form.kind === 'REPLACE' && (
              <div className="row g-3">
                <Form.Group className="col-md-6" controlId="calendar-exception-start">
                  <Form.Label>Replacement local start</Form.Label>
                  <Form.Control type="time" value={form.local_start}
                    onChange={(event) => setForm((current) => ({ ...current, local_start: event.target.value }))}
                    required
                  />
                </Form.Group>
                <Form.Group className="col-md-6" controlId="calendar-exception-end">
                  <Form.Label>Replacement local end</Form.Label>
                  <Form.Control type="time" value={form.local_end}
                    onChange={(event) => setForm((current) => ({ ...current, local_end: event.target.value }))}
                    required
                  />
                </Form.Group>
              </div>
            )}
          </Modal.Body>
          <Modal.Footer>
            <Button variant="outline-secondary" type="button" onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>Create exception</Button>
          </Modal.Footer>
        </Form>
      </Modal>
      <DeleteConfirmModal
        show={Boolean(deleteRow)}
        title="Delete exception"
        body={deleteRow ? <>Remove <strong>{deleteRow.name}</strong>?</> : null}
        onHide={() => setDeleteRow(null)}
        onConfirm={() => remove.mutate()}
        pending={remove.isPending}
      />
    </section>
  )
}

function MotionTable({
  id, testId, rows, columns, onDelete,
}) {
  return (
    <div className="adm-table-wrap" tabIndex={0} role="region" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="visually-hidden">{id}</h3>
      <table className="adm-table" data-testid={testId}>
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} scope="col">{col.header}</th>
            ))}
            <th scope="col"><span className="visually-hidden">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              {columns.map((col, index) => (
                index === 0
                  ? <th key={col.key} scope="row">{col.cell(row)}</th>
                  : (
                    <td key={col.key} className={col.mono ? 'ss-mono' : undefined}>
                      {col.cell(row)}
                    </td>
                  )
              ))}
              <td>
                <Button type="button" size="sm" variant="outline-danger" onClick={() => onDelete(row)}>
                  Delete
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function PlannedPreviewSection({ stations }) {
  const [workstation, setWorkstation] = useState('')
  const [startUtc, setStartUtc] = useState('2026-01-13T06:00')
  const [endUtc, setEndUtc] = useState('2026-01-13T14:00')
  const [params, setParams] = useState(null)

  const planned = useQuery({
    queryKey: ['calendar-planned', params],
    queryFn: ({ signal }) => api.calendarPlanned(params, signal),
    enabled: Boolean(params),
  })

  function runPreview(event) {
    event.preventDefault()
    if (!workstation || !startUtc || !endUtc) return
    const start = startUtc.length === 16 ? `${startUtc}:00Z` : `${startUtc}Z`
    const end = endUtc.length === 16 ? `${endUtc}:00Z` : `${endUtc}Z`
    setParams({ workstation, start, end })
  }

  const segments = planned.data?.segments ?? []

  return (
    <section className="d-grid gap-3" aria-labelledby="calendar-planned-title">
      <h2 id="calendar-planned-title" className="h4 mb-0">Planned production preview</h2>
      <p className="adm-lead mb-0">
        Calls the calendar read model for one workstation. Times are sent as UTC, as required by the API.
        {planned.data?.time_zone ? ` Site zone: ${planned.data.time_zone}.` : ''}
      </p>
      <Form onSubmit={runPreview} className="row g-3 align-items-end">
        <Form.Group className="col-lg-4" controlId="calendar-planned-workstation">
          <Form.Label>Workstation</Form.Label>
          <Form.Select
            value={workstation}
            onChange={(event) => setWorkstation(event.target.value)}
            required
            data-testid="calendar-planned-workstation"
          >
            <option value="">Select a workstation</option>
            {stations.map((row) => (
              <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
            ))}
          </Form.Select>
        </Form.Group>
        <Form.Group className="col-md-4" controlId="calendar-planned-start">
          <Form.Label>Interval start (UTC)</Form.Label>
          <Form.Control
            type="datetime-local"
            value={startUtc}
            onChange={(event) => setStartUtc(event.target.value)}
            required
          />
        </Form.Group>
        <Form.Group className="col-md-4" controlId="calendar-planned-end">
          <Form.Label>Interval end (UTC)</Form.Label>
          <Form.Control
            type="datetime-local"
            value={endUtc}
            onChange={(event) => setEndUtc(event.target.value)}
            required
          />
        </Form.Group>
        <div className="col-12">
          <Button type="submit" data-testid="calendar-planned-run">Preview planned time</Button>
        </div>
      </Form>
      {planned.isPending && <Loading label="Loading planned time" />}
      {planned.error && <ErrorAlert error={planned.error} onRetry={planned.refetch} />}
      {planned.data && (
        <div className="d-grid gap-3" data-testid="calendar-planned-result">
          <dl className="adm-status-list">
            <div>
              <dt>Status</dt>
              <dd className="ss-mono">{planned.data.status}</dd>
            </div>
            <div>
              <dt>Planned minutes</dt>
              <dd className="ss-mono">{planned.data.planned_minutes ?? '—'}</dd>
            </div>
          </dl>
          {planned.data.status === 'conflict' && planned.data.conflicts?.length > 0 && (
            <Alert variant="warning">
              The calendar is in conflict for this interval. Resolve overlapping assignments.
            </Alert>
          )}
          {segments.length === 0
            ? <p className="adm-note">No segments in this interval.</p>
            : (
              <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="Planned segments">
                <table className="adm-table" data-testid="calendar-planned-segments">
                  <thead>
                    <tr>
                      <th scope="col">Kind</th>
                      <th scope="col">Local window</th>
                      <th scope="col">Minutes</th>
                      <th scope="col">Shift</th>
                    </tr>
                  </thead>
                  <tbody>
                    {segments.map((segment) => (
                      <tr key={`${segment.kind}-${segment.start}-${segment.end}`}>
                        <td>{SEGMENT_LABELS[segment.kind] ?? segment.kind}</td>
                        <td className="ss-mono">
                          {segment.local_start}
                          <br />
                          {segment.local_end}
                        </td>
                        <td className="ss-mono">{segment.minutes}</td>
                        <td>{segment.shift?.name ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </div>
      )}
    </section>
  )
}

export default function CalendarAdmin() {
  const client = useQueryClient()
  const [activeTab, setActiveTab] = useState('shifts')

  const stationsQuery = useQuery({
    queryKey: ['stations', 'calendar-admin'],
    queryFn: ({ signal }) => api.stations({ page_size: 200, include_inactive: true }, signal),
  })
  const shiftsQuery = useQuery({
    queryKey: ['calendar-shifts'],
    queryFn: ({ signal }) => api.calendarShifts(signal),
  })
  const assignmentsQuery = useQuery({
    queryKey: ['calendar-assignments'],
    queryFn: ({ signal }) => api.calendarAssignments(signal),
  })
  const breaksQuery = useQuery({
    queryKey: ['calendar-breaks'],
    queryFn: ({ signal }) => api.calendarBreaks(signal),
  })
  const holidaysQuery = useQuery({
    queryKey: ['calendar-holidays'],
    queryFn: ({ signal }) => api.calendarHolidays(signal),
  })
  const exceptionsQuery = useQuery({
    queryKey: ['calendar-exceptions'],
    queryFn: ({ signal }) => api.calendarExceptions(signal),
  })
  const departmentsQuery = useQuery({
    queryKey: ['organisation', 'departments'],
    queryFn: ({ signal }) => api.departments({ page_size: 200 }, signal),
  })
  const areasQuery = useQuery({
    queryKey: ['organisation', 'areas'],
    queryFn: ({ signal }) => api.areas({ page_size: 200 }, signal),
  })

  const stations = pageRows(stationsQuery.data)
  const sites = useMemo(() => sitesFromStations(stations), [stations])
  const shifts = pageRows(shiftsQuery.data)
  const assignments = pageRows(assignmentsQuery.data)
  const breaks = pageRows(breaksQuery.data)
  const holidays = pageRows(holidaysQuery.data)
  const exceptions = pageRows(exceptionsQuery.data)
  const departments = pageRows(departmentsQuery.data)
  const areas = pageRows(areasQuery.data)

  const loading = [
    stationsQuery, shiftsQuery, assignmentsQuery, breaksQuery, holidaysQuery, exceptionsQuery,
    departmentsQuery, areasQuery,
  ].some((query) => query.isPending)
  const loadError = [
    stationsQuery, shiftsQuery, assignmentsQuery, breaksQuery, holidaysQuery, exceptionsQuery,
    departmentsQuery, areasQuery,
  ].find((query) => query.error)?.error

  function refreshAll() {
    client.invalidateQueries({ queryKey: ['calendar-shifts'] })
    client.invalidateQueries({ queryKey: ['calendar-assignments'] })
    client.invalidateQueries({ queryKey: ['calendar-breaks'] })
    client.invalidateQueries({ queryKey: ['calendar-holidays'] })
    client.invalidateQueries({ queryKey: ['calendar-exceptions'] })
  }

  return (
    <div className="adm-page">
      <header className="adm-intro">
        <h1>Shift calendar</h1>
        <p>
          Define working shifts, assign them to a whole site, a department, an assembly area,
          or a workstation, and maintain holidays and exceptions.
          Operators use the read model on the floor; changes here take effect on new intervals.
        </p>
      </header>
      {loading && <Loading label="Loading calendar" />}
      {loadError && <ErrorAlert error={loadError} onRetry={refreshAll} />}
      {!loading && !loadError && (
        <div className="adm-card">
          <Tab.Container activeKey={activeTab} onSelect={(key) => setActiveTab(key ?? 'shifts')}>
            <Nav variant="tabs" className="mb-3" role="tablist">
              <Nav.Item>
                <Nav.Link eventKey="shifts">Shifts</Nav.Link>
              </Nav.Item>
              <Nav.Item>
                <Nav.Link eventKey="assignments">Assignments</Nav.Link>
              </Nav.Item>
              <Nav.Item>
                <Nav.Link eventKey="breaks">Breaks</Nav.Link>
              </Nav.Item>
              <Nav.Item>
                <Nav.Link eventKey="holidays">Holidays</Nav.Link>
              </Nav.Item>
              <Nav.Item>
                <Nav.Link eventKey="exceptions">Exceptions</Nav.Link>
              </Nav.Item>
              <Nav.Item>
                <Nav.Link eventKey="preview" data-testid="calendar-tab-preview">Preview</Nav.Link>
              </Nav.Item>
            </Nav>
            <Tab.Content>
              <Tab.Pane eventKey="shifts">
                <ShiftSection sites={sites} shifts={shifts} onRefresh={refreshAll} />
              </Tab.Pane>
              <Tab.Pane eventKey="assignments">
                <AssignmentSection
                  sites={sites}
                  shifts={shifts}
                  assignments={assignments}
                  stations={stations}
                  departments={departments}
                  areas={areas}
                  onRefresh={refreshAll}
                />
              </Tab.Pane>
              <Tab.Pane eventKey="breaks">
                <BreakSection sites={sites} shifts={shifts} breaks={breaks} onRefresh={refreshAll} />
              </Tab.Pane>
              <Tab.Pane eventKey="holidays">
                <HolidaySection sites={sites} holidays={holidays} onRefresh={refreshAll} />
              </Tab.Pane>
              <Tab.Pane eventKey="exceptions">
                <ExceptionSection shifts={shifts} exceptions={exceptions} onRefresh={refreshAll} />
              </Tab.Pane>
              <Tab.Pane eventKey="preview">
                <PlannedPreviewSection stations={stations} />
              </Tab.Pane>
            </Tab.Content>
          </Tab.Container>
        </div>
      )}
    </div>
  )
}