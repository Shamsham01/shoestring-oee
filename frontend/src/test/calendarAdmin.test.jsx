import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CalendarAdmin from '../pages/CalendarAdmin'

const SITE_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const STATION_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
const SHIFT_ID = 'cccccccc-cccc-cccc-cccc-cccccccccccc'
const DEPARTMENT_ID = 'dddddddd-dddd-dddd-dddd-dddddddddddd'
const AREA_ID = 'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee'

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function list(results) {
  return { results }
}

const SHIFT = {
  id: SHIFT_ID,
  site: SITE_ID,
  name: 'Day shift',
  local_start: '06:00:00',
  local_end: '14:00:00',
  effective_from: '2026-01-01',
  effective_to: null,
  working_days: [1, 2, 3, 4, 5],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const STATION = {
  id: STATION_ID,
  code: 'ST-01',
  name: 'Bench 1',
  site: SITE_ID,
  site_detail: { id: SITE_ID, code: 'MAIN', name: 'Main site' },
  cell: null,
  area: null,
  is_active: true,
}

const DEPARTMENT = {
  id: DEPARTMENT_ID,
  site: SITE_ID,
  code: 'ASM',
  name: 'Assembly',
  is_active: true,
}

const AREA = {
  id: AREA_ID,
  site: SITE_ID,
  code: 'AR-1',
  name: 'Line 1',
  department: DEPARTMENT_ID,
  is_active: true,
}

function levelFor(body) {
  if (body.workstation) return 'workstation'
  if (body.assembly_area) return 'assembly_area'
  if (body.department) return 'department'
  return 'site'
}

describe('shift calendar admin screen', () => {
  let assignmentBodies
  let assignmentRows

  beforeEach(() => {
    assignmentBodies = []
    assignmentRows = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const parsed = new URL(String(url), 'http://test')
      const path = parsed.pathname
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/stations/') {
        return json(200, {
          count: 1,
          next: null,
          previous: null,
          results: [STATION],
        })
      }
      if (path === '/api/v1/departments/') return json(200, list([DEPARTMENT]))
      if (path === '/api/v1/areas/') return json(200, list([AREA]))
      if (path === '/api/v1/calendar/shifts/') {
        if (options.method === 'POST') {
          const body = JSON.parse(options.body)
          return json(201, { ...SHIFT, ...body, id: SHIFT_ID })
        }
        return json(200, list([SHIFT]))
      }
      if (path === '/api/v1/calendar/assignments/') {
        if (options.method === 'POST') {
          const body = JSON.parse(options.body)
          assignmentBodies.push(body)
          const row = {
            ...body,
            id: `assign-${assignmentBodies.length}`,
            level: levelFor(body),
          }
          assignmentRows = [...assignmentRows, row]
          return json(201, row)
        }
        return json(200, list(assignmentRows))
      }
      if (path === '/api/v1/calendar/breaks/') return json(200, list([]))
      if (path === '/api/v1/calendar/holidays/') return json(200, list([]))
      if (path === '/api/v1/calendar/exceptions/') return json(200, list([]))
      if (path === '/api/v1/calendar/planned/') {
        return json(200, {
          status: 'ok',
          planned_minutes: 450,
          time_zone: 'Europe/London',
          segments: [{
            kind: 'planned_production',
            start: '2026-01-13T06:00:00Z',
            end: '2026-01-13T14:00:00Z',
            minutes: 450,
            local_start: '2026-01-13T06:00:00+00:00',
            local_end: '2026-01-13T14:00:00+00:00',
            shift: { id: SHIFT_ID, name: 'Day shift' },
          }],
          conflicts: [],
          assignments: [],
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  function renderCalendar() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <CalendarAdmin />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  async function openAssignments() {
    renderCalendar()
    await waitFor(() => {
      expect(screen.getByTestId('calendar-shifts-table')).toBeInTheDocument()
    })
    await userEvent.click(screen.getByRole('tab', { name: 'Assignments' }))
    await userEvent.click(screen.getByRole('button', { name: 'New assignment' }))
  }

  async function fillCommonFields(name) {
    await userEvent.selectOptions(document.getElementById('calendar-assignment-site'), SITE_ID)
    await userEvent.selectOptions(document.getElementById('calendar-assignment-shift'), SHIFT_ID)
    await userEvent.type(document.getElementById('calendar-assignment-name'), name)
    await userEvent.type(document.getElementById('calendar-assignment-from'), '2026-01-01')
  }

  it('lists shifts and loads planned time preview', async () => {
    renderCalendar()
    await waitFor(() => {
      expect(screen.getByTestId('calendar-shifts-table')).toBeInTheDocument()
    })
    expect(screen.getByText('Day shift')).toBeInTheDocument()
    expect(screen.getByText('06:00 – 14:00')).toBeInTheDocument()

    await userEvent.click(screen.getByTestId('calendar-tab-preview'))
    await userEvent.selectOptions(screen.getByTestId('calendar-planned-workstation'), STATION_ID)
    await userEvent.click(screen.getByTestId('calendar-planned-run'))

    let result
    await waitFor(() => {
      result = screen.getByTestId('calendar-planned-result')
      expect(result).toBeInTheDocument()
    })
    const segments = within(result).getByTestId('calendar-planned-segments')
    expect(within(segments).getByText('Planned production')).toBeInTheDocument()
    expect(within(result).getByText('ok')).toBeInTheDocument()
  })

  it('creates a whole site assignment by default', async () => {
    await openAssignments()
    expect(screen.getByTestId('calendar-assignment-scope')).toHaveValue('site')
    expect(screen.queryByTestId('calendar-assignment-workstation')).not.toBeInTheDocument()

    await fillCommonFields('Site days')
    await userEvent.click(screen.getByRole('button', { name: 'Create assignment' }))

    await waitFor(() => {
      expect(assignmentBodies).toHaveLength(1)
    })
    expect(assignmentBodies[0]).toMatchObject({
      site: SITE_ID,
      shift: SHIFT_ID,
      name: 'Site days',
      department: null,
      assembly_area: null,
      workstation: null,
    })
    await waitFor(() => {
      expect(screen.getByTestId('calendar-assignments-table')).toBeInTheDocument()
    })
    expect(within(screen.getByTestId('calendar-assignments-table')).getByText('Whole site'))
      .toBeInTheDocument()
  })

  it('creates a department assignment with only the department id set', async () => {
    await openAssignments()
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-scope'), 'department')
    await fillCommonFields('Department days')
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-department'), DEPARTMENT_ID)
    await userEvent.click(screen.getByRole('button', { name: 'Create assignment' }))

    await waitFor(() => {
      expect(assignmentBodies).toHaveLength(1)
    })
    expect(assignmentBodies[0]).toMatchObject({
      department: DEPARTMENT_ID,
      assembly_area: null,
      workstation: null,
    })
    await waitFor(() => {
      expect(screen.getByTestId('calendar-assignments-table')).toBeInTheDocument()
    })
    const table = screen.getByTestId('calendar-assignments-table')
    expect(within(table).getByText('ASM — Assembly')).toBeInTheDocument()
    expect(within(table).queryByText('Whole site')).not.toBeInTheDocument()
  })

  it('creates an assembly area assignment with only the area id set', async () => {
    await openAssignments()
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-scope'), 'assembly_area')
    await fillCommonFields('Line 1 days')
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-area'), AREA_ID)
    await userEvent.click(screen.getByRole('button', { name: 'Create assignment' }))

    await waitFor(() => {
      expect(assignmentBodies).toHaveLength(1)
    })
    expect(assignmentBodies[0]).toMatchObject({
      department: null,
      assembly_area: AREA_ID,
      workstation: null,
    })
    await waitFor(() => {
      expect(screen.getByTestId('calendar-assignments-table')).toBeInTheDocument()
    })
    const table = screen.getByTestId('calendar-assignments-table')
    expect(within(table).getByText('AR-1 — Line 1')).toBeInTheDocument()
    expect(within(table).queryByText('Whole site')).not.toBeInTheDocument()
  })

  it('creates a workstation assignment with only the workstation id set', async () => {
    await openAssignments()
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-scope'), 'workstation')
    await fillCommonFields('Bench days')
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-workstation'), STATION_ID)
    await userEvent.click(screen.getByRole('button', { name: 'Create assignment' }))

    await waitFor(() => {
      expect(assignmentBodies).toHaveLength(1)
    })
    expect(assignmentBodies[0]).toMatchObject({
      department: null,
      assembly_area: null,
      workstation: STATION_ID,
    })
    await waitFor(() => {
      expect(screen.getByTestId('calendar-assignments-table')).toBeInTheDocument()
    })
    const table = screen.getByTestId('calendar-assignments-table')
    expect(within(table).getByText('ST-01 — Bench 1')).toBeInTheDocument()
  })

  it('keeps the selected scope when the shift is chosen before the scope', async () => {
    await openAssignments()
    await fillCommonFields('Area pick order')
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-scope'), 'assembly_area')
    await userEvent.selectOptions(screen.getByTestId('calendar-assignment-area'), AREA_ID)
    await userEvent.click(screen.getByRole('button', { name: 'Create assignment' }))

    await waitFor(() => {
      expect(assignmentBodies).toHaveLength(1)
    })
    expect(assignmentBodies[0].assembly_area).toBe(AREA_ID)
    expect(assignmentBodies[0].department).toBeNull()
  })

  it('explains that a workstation with no assembly area inherits nothing', async () => {
    await openAssignments()
    const hints = screen.getAllByText(/A workstation with no assembly area does not inherit/)
    expect(hints.length).toBeGreaterThan(0)
  })
})
