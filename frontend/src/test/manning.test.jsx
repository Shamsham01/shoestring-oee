import { describe, expect, it, vi } from 'vitest'
import { filterAdminNav } from '../shell/adminNav'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'

const SITE = { id: 'site', name: 'Main factory', time_zone: 'Europe/London' }
const DEPT = { id: 'fin', name: 'Finishing' }
const AREA = { id: 'pck', name: 'Packing' }
const STATION_A = { id: 'bench-a', code: 'A1', name: 'Bench A', department: DEPT, area: AREA }
const STATION_B = { id: 'bench-b', code: 'B1', name: 'Bench B', department: DEPT, area: AREA }
const OPERATOR = { id: 42, name: 'Ada Operator' }
const DAY = '2026-06-02'
const PLAN = { id: 'plan-a', date: DAY, shift: null }
const EARLY = { id: 'shift-a', name: 'Early shift', start_time: '06:00:00', end_time: '14:00:00' }
const BASE = {
  id: 'assignment-a', plan: PLAN.id, operator: OPERATOR, workstation: STATION_A,
  start_time: '06:00:00', end_time: '14:00:00',
  starts_at: `${DAY}T05:00:00Z`, ends_at: `${DAY}T13:00:00Z`, note: 'Lead',
}
const FIRST = { ...BASE, end_time: '10:00:00', ends_at: `${DAY}T09:00:00Z` }
const SECOND = {
  ...BASE, id: 'assignment-b', workstation: STATION_B, start_time: '10:00:00',
  starts_at: `${DAY}T09:00:00Z`,
}
const BOARD = {
  site: SITE, date: DAY, shift: EARLY, scope_label: AREA.name, as_of: `${DAY}T08:00:00Z`,
  stations: [
    { workstation: STATION_A, active: [FIRST], timeline: [FIRST] },
    { workstation: STATION_B, active: [], timeline: [SECOND] },
  ],
  moves: [{ operator: OPERATOR, from: STATION_A, to: STATION_B, at: `${DAY}T09:00:00Z` }],
  window: { starts_at: BASE.starts_at, ends_at: BASE.ends_at },
}
const API = '/api/v1/manning/'

function respond(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
}

function show(path, role = 'supervisor', config = {}) {
  let assignments = [BASE]
  let plans = config.empty ? [] : [PLAN]
  const requests = []
  document.cookie = 'csrftoken=test; path=/'
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init = {}) => {
    const url = new URL(input, 'https://test.invalid')
    const method = init.method || 'GET'
    const body = init.body ? JSON.parse(init.body) : null
    requests.push({ path: url.pathname, search: url.search, method, body })
    if (url.pathname === '/api/v1/auth/me/') return respond({
      username: role, display_name: role, roles: [role],
    })
    if (url.pathname === '/api/v1/andon-views/') return respond([])
    if (url.pathname === '/api/v1/andon-views/live/') return respond({ definition: 'ANDON_LIVE_V1', tiles: [] })
    if (url.pathname === API + 'options/') return respond({
      site: SITE, date: DAY, workstations: [STATION_A, STATION_B], operators: [OPERATOR], shifts: [EARLY],
      ...config.options,
    })
    if (url.pathname === API + 'plans/' && method === 'POST') {
      plans = [PLAN]
      return respond(PLAN, 201)
    }
    if (url.pathname === API + 'plans/') return respond(plans)
    if (url.pathname === API + 'plans/copy/') return respond(PLAN, 201)
    if (url.pathname === API + 'assignments/' && method === 'POST') return respond(BASE, 201)
    if (url.pathname === API + 'assignments/assignment-a/' && method === 'PATCH') {
      const row = { ...BASE, note: body.note }
      assignments = [row]
      return respond(row)
    }
    if (url.pathname === API + 'assignments/') return respond(assignments)
    if (url.pathname === API + 'assignments/assignment-a/split/') {
      if (config.conflict) return respond({
        error: { code: 'manning_overlap', message: 'Ada Operator already has a block in this time window.' },
      }, 409)
      assignments = [FIRST, SECOND]
      return respond(SECOND, 201)
    }
    if (url.pathname === API + 'live/') return respond(config.board || BOARD)
    return respond({}, 404)
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return requests
}

describe('Manning planner', () => {
  it('creates an assignment using the real form, creating its plan when missing', async () => {
    const requests = show('/admin/manning', 'supervisor', { empty: true })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add assignment to Bench A' }))
    const dialog = screen.getByRole('dialog')
    await user.selectOptions(within(dialog).getByLabelText('Operator'), '42')
    await user.type(within(dialog).getByLabelText('Start time'), '06:00')
    await user.type(within(dialog).getByLabelText('End time'), '14:00')
    await user.type(within(dialog).getByLabelText(/Role or note/), 'Lead')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Manning plan updated.')).toBeInTheDocument()
    expect(requests.filter((request) => request.method === 'POST').map(({ path, body }) => [path, body]))
      .toEqual([
        [API + 'plans/', { date: DAY, shift: null }],
        [API + 'assignments/', {
          workstation: 'bench-a', operator: '42', start_time: '06:00',
          end_time: '14:00', note: 'Lead', plan: 'plan-a',
        }],
      ])
  })

  it('groups staffed and unstaffed workstations by cell and retains empty cells', async () => {
    const cell = { id: 'cell-a', name: 'Packing cell', area: AREA, department: DEPT }
    const empty = { ...cell, id: 'cell-b', name: 'New cell' }
    show('/admin/manning', 'supervisor', { options: {
      production_cells: [cell, empty],
      workstations: [
        { ...STATION_B, production_cell: cell, step_sequence: 2 },
        { ...STATION_A, production_cell: cell, step_sequence: 1 },
      ],
    } })
    const area = await screen.findByRole('region', { name: 'Packing' })
    const staffed = await within(area).findByRole('region', { name: 'Packing cell' })
    expect(within(staffed).getByText('1 of 2 workstations assigned')).toBeVisible()
    expect(within(staffed).getByText('No assignments yet.')).toBeVisible()
    expect(within(staffed).getAllByRole('region').map((row) => row.getAttribute('aria-label')))
      .toEqual(['A1 · Bench A', 'B1 · Bench B'])
    const user = userEvent.setup()
    await user.selectOptions(screen.getByLabelText('Production cell'), 'cell-b')
    expect(screen.getByText('No workstations configured for this cell.')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Packing cell' })).not.toBeInTheDocument()
  })

  it('edits an assignment in its workstation card', async () => {
    const requests = show('/admin/manning')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Edit', exact: true }))
    const inline = screen.getByRole('region', { name: 'Edit assignment' })
    const note = within(inline).getByLabelText(/Role or note/)
    await user.clear(note)
    await user.type(note, 'Relief')
    await user.click(within(inline).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Relief')).toBeInTheDocument()
    expect(requests.find((row) => row.method === 'PATCH')?.body.note).toBe('Relief')
  })

  it('splits and moves the remaining block from the selected handover time', async () => {
    const requests = show('/admin/manning')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Split & move' }))
    const dialog = screen.getByRole('dialog', { name: 'Split & move assignment' })
    await user.selectOptions(within(dialog).getByLabelText('Destination workstation'), 'bench-b')
    await user.type(within(dialog).getByLabelText('Handover time'), '10:00')
    await user.click(within(dialog).getByRole('button', { name: 'Move remaining block' }))
    expect(await screen.findByText('Handover scheduled.')).toBeInTheDocument()
    const bench = screen.getByRole('region', { name: 'B1 · Bench B' })
    expect(await within(bench).findByText('10:00–14:00')).toBeInTheDocument()
    expect(requests.find((row) => row.path.endsWith('/split/'))?.body)
      .toEqual({ workstation: 'bench-b', start_time: '10:00' })
  })

  it('keeps the handover form open and displays a clear overlap warning', async () => {
    show('/admin/manning', 'administrator', { conflict: true })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Split & move' }))
    const dialog = screen.getByRole('dialog')
    await user.selectOptions(within(dialog).getByLabelText('Destination workstation'), 'bench-b')
    await user.type(within(dialog).getByLabelText('Handover time'), '10:00')
    await user.click(within(dialog).getByRole('button', { name: 'Move remaining block' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Schedule conflict')
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Ada Operator already has a block')
    expect(within(dialog).getByLabelText('Handover time')).toHaveValue('10:00')
  })

  it('can copy the previous plan without entering a source date', async () => {
    const requests = show('/admin/manning')
    const user = userEvent.setup()
    const copy = await screen.findByRole('button', { name: 'Copy previous day/shift' })
    await waitFor(() => expect(copy).toBeEnabled())
    await user.click(copy)
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Copy assignments' }))
    expect(await screen.findByText('Assignments copied.')).toBeInTheDocument()
    expect(requests.find((row) => row.path.endsWith('/copy/'))?.body).toEqual({ date: DAY, shift: null })
  })
})

describe('Manning board on Andon TV', () => {
  it('opens the scoped kiosk board for operators without editing controls or cost figures', async () => {
    const requests = show('/tv/manning?area=pck&kiosk=1', 'operator')
    const board = await screen.findByTestId('manning-live-board')
    const now = within(board).getByTestId('manning-active-stations')
    expect(now).toHaveTextContent('Ada Operator')
    expect(now).toHaveTextContent('06:00–10:00')
    expect(now).toHaveTextContent('Moves at 10:00 → Bench B')
    expect(within(board).getByTestId('manning-upcoming-moves')).toHaveTextContent('Bench A → Bench B')
    expect(within(board).getByRole('region', { name: 'Shift timeline' })).toHaveTextContent('10:00–14:00')
    expect(screen.getByTestId('andon-screen-head')).toHaveTextContent('Main factory · Packing')
    expect(screen.getByTestId('andon-screen-head')).toHaveTextContent('Early shift')
    expect(screen.getByTestId('andon-tv')).toHaveClass('is-kiosk')
    expect(screen.getByTestId('andon-clock')).not.toBeEmptyDOMElement()
    expect(screen.queryByRole('link', { name: 'Edit manning plan' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('andon-loss-ticker')).not.toBeInTheDocument()
    expect(board).not.toHaveTextContent(/scrap cost|labour cost|sales value|margin|£/i)
    expect(requests.filter((request) => request.path === API + 'live/')[0]?.search).toBe('?area=pck')
    expect(requests.some((request) => request.path === '/api/v1/andon-views/live/')).toBe(false)
  })

  it('builds an area carousel, keeps cell steps together and switches without another API call', async () => {
    const cell = { id: 'cell-10', name: 'Cell 10', code: 'C10' }
    const board = {
      ...BOARD,
      stations: [
        { ...BOARD.stations[1], workstation: { ...STATION_B, production_cell: cell, step_sequence: 2, is_output_station: true } },
        { ...BOARD.stations[0], workstation: { ...STATION_A, production_cell: cell, step_sequence: 1 } },
        { workstation: { id: 'single', name: 'Bench C', code: 'C1', area: { id: 'qa', name: 'Quality' }, department: DEPT },
          active: [], timeline: [] },
      ],
    }
    const requests = show('/tv/manning', 'operator', { board })
    const user = userEvent.setup()
    await screen.findByTestId('manning-live-board')
    await user.click(screen.getByText('Area carousel'))
    await user.click(screen.getByLabelText(/Finishing · Packing/))
    await user.click(screen.getByLabelText(/Finishing · Quality/))
    await user.click(screen.getByLabelText('Light theme'))
    await user.click(screen.getByRole('button', { name: 'Start carousel' }))
    expect(screen.getByText(/Packing · Page 1 of 2/)).toBeInTheDocument()
    const active = screen.getByTestId('manning-active-stations')
    expect(active).toHaveTextContent('Cell 10')
    expect(active).toHaveTextContent(/Step 1.*Bench A.*Step 2 · Output.*Bench B/)
    expect(active).not.toHaveTextContent('Bench C')
    expect(screen.getByTestId('andon-tv')).toHaveClass('theme-light')
    await user.click(screen.getByRole('button', { name: 'Next area page' }))
    expect(screen.getByText(/Quality · Page 2 of 2/)).toBeInTheDocument()
    expect(active).toHaveTextContent('Bench C')
    expect(active).not.toHaveTextContent('Cell 10')
    expect(requests.filter((request) => request.path === API + 'live/')).toHaveLength(1)
  })

  it('switches to the board from the Andon toolbar and offers supervisors the builder link', async () => {
    show('/tv')
    const user = userEvent.setup()
    expect(await screen.findByRole('link', { name: 'Edit manning plan' })).toHaveAttribute('href', '/admin/manning')
    await user.selectOptions(screen.getByTestId('andon-view-switcher'), '__manning__')
    expect(await screen.findByTestId('manning-live-board')).toBeInTheDocument()
  })

  it('blocks operators from the builder route before loading planner data', async () => {
    const requests = show('/admin/manning', 'operator')
    expect(await screen.findByText('Not available for your role')).toBeInTheDocument()
    expect(requests.some((request) => request.path.startsWith(API))).toBe(false)
  })
})

it('lists the Manning Board under Production for supervisors and administrators only', () => {
  const entries = (role) => filterAdminNav('', { roles: [role] })
    .find((group) => group.id === 'production')?.items || []
  for (const role of ['supervisor', 'administrator']) {
    expect(entries(role)).toContainEqual(expect.objectContaining({ to: '/admin/manning' }))
  }
  for (const role of ['operator', 'reporting']) {
    expect(entries(role)).not.toContainEqual(expect.objectContaining({ to: '/admin/manning' }))
  }
})
