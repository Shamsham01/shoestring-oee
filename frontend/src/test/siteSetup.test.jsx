import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import SiteSetup from '../pages/SiteSetup'
import { AuthProvider } from '../auth/AuthContext'

const ADMIN = { username: 'admin', display_name: 'Admin', roles: ['administrator'] }
const SITE = '00000000-0000-0000-0000-000000000001'
const DEPT = '00000000-0000-0000-0000-000000000002'
const AREA = '00000000-0000-0000-0000-000000000003'
const WS = '00000000-0000-0000-0000-000000000004'
const CELL = '00000000-0000-0000-0000-000000000005'
const PULL_CELL = { id: CELL, name: 'Packing cell', code: 'PC1', area: AREA, flow_mode: 'pull_cell', is_active: true }

const WORKSTATION = {
  id: WS,
  code: 'ST-01',
  name: 'Bench 1',
  site: SITE,
  cell: AREA,
  area: AREA,
  is_active: true,
  site_detail: { id: SITE, code: 'S1', name: 'Example Site' },
  department: { id: DEPT, code: 'CUT', name: 'Cutting' },
  area_detail: { id: AREA, code: 'A1', name: 'Line A1', department: { id: DEPT, code: 'CUT', name: 'Cutting' } },
}

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function renderSetup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AuthProvider>
          <SiteSetup />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('SiteSetup', () => {
  it('links a workstation to an assembly area', async () => {
  const patches = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    if (url === '/api/v1/auth/me/') return json(200, ADMIN)
    if (url === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
    if (url.startsWith('/api/v1/organisation/tree/')) {
      return json(200, { site: WORKSTATION.site_detail, departments: [], unassigned_workstations: [] })
    }
    if (url.startsWith('/api/v1/departments/')) {
      return json(200, { results: [{ id: DEPT, code: 'CUT', name: 'Cutting' }] })
    }
    if (url.startsWith('/api/v1/areas/')) {
      return json(200, { results: [{ id: AREA, code: 'A1', name: 'Line A1', department: DEPT }] })
    }
    if (url.startsWith('/api/v1/cells/')) return json(200, { results: [] })
    if (url.startsWith('/api/v1/stations/')) {
      return json(200, { results: [WORKSTATION] })
    }
    if (url === `/api/v1/organisation/workstations/${WS}/` && options.method === 'PATCH') {
      patches.push(JSON.parse(options.body))
      return json(200, { ...WORKSTATION, area: null, cell: null, department: null, area_detail: null })
    }
    return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
  })
  renderSetup()
  expect(await screen.findByRole('heading', { name: 'Site organisation' })).toBeInTheDocument()
  expect(screen.getByText(/Example Site → Cutting → Line A1/)).toBeInTheDocument()
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'Edit workstation' }))
  await user.selectOptions(screen.getByLabelText('Assembly area'), '')
  await user.click(screen.getByRole('button', { name: 'Save workstation' }))
  expect(patches).toEqual([{
    site: SITE, code: 'ST-01', name: 'Bench 1', area: null, standard_manning: null,
  }])
  })

  it('creates a cell, adds stations inside it, and saves a new step order', async () => {
    let cell = null
    const createdWorkstations = []
    const createdCells = []
    const reordered = []
    let stations = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      if (url === '/api/v1/auth/me/') return json(200, ADMIN)
      if (url === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (url.startsWith('/api/v1/organisation/tree/')) {
        return json(200, { site: WORKSTATION.site_detail, departments: [], unassigned_workstations: [] })
      }
      if (url.startsWith('/api/v1/departments/')) return json(200, { results: [] })
      if (url.startsWith('/api/v1/areas/')) {
        return json(200, { results: [{ id: AREA, code: 'A1', name: 'Line A1', department: DEPT }] })
      }
      if (url.startsWith('/api/v1/stations/')) return json(200, { results: stations })
      if (url === '/api/v1/cells/' && options.method === 'POST') {
        createdCells.push(JSON.parse(options.body))
        cell = PULL_CELL
        return json(201, cell)
      }
      if (url === `/api/v1/cells/${CELL}/workstations/` && options.method === 'POST') {
        const data = JSON.parse(options.body)
        createdWorkstations.push(data)
        stations = stations.map((station) => ({ ...station, is_output_station: false }))
        const row = {
          ...WORKSTATION, ...data, id: data.code, step_sequence: stations.length + 1,
          production_cell: PULL_CELL, is_output_station: true,
        }
        stations.push(row)
        return json(201, row)
      }
      if (url === `/api/v1/cells/${CELL}/workstation-order/` && options.method === 'POST') {
        const order = JSON.parse(options.body)
        reordered.push(order)
        stations = order.station_ids.map((ws, index) => ({
          ...stations.find((station) => station.id === ws), step_sequence: index + 1,
          is_output_station: index === stations.length - 1,
        }))
        return json(200, { workstations: stations })
      }
      if (url.startsWith('/api/v1/cells/')) return json(200, { results: cell ? [cell] : [] })
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderSetup()
    const user = userEvent.setup()
    expect(await screen.findByRole('heading', { name: 'Production cells' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add production cell' }))
    const dialog = screen.getByRole('dialog')
    await user.selectOptions(within(dialog).getByLabelText('Assembly area'), AREA)
    await user.type(within(dialog).getByLabelText('Code'), 'PC1')
    await user.type(within(dialog).getByLabelText('Name'), 'Packing cell')
    await user.click(within(dialog).getByRole('button', { name: 'Save production cell' }))
    const summary = await screen.findByText('Packing cell (PC1)')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(summary)
    const region = within(screen.getByRole('region', { name: 'Packing cell workstations' }))
    for (const [code, name] of [['WS1', 'Prep'], ['WS2', 'Exit']]) {
      await user.click(region.getByRole('button', { name: '+ Add workstation' }))
      expect(region.queryByLabelText('Assembly area')).not.toBeInTheDocument()
      await user.type(region.getByLabelText('Code'), code)
      await user.type(region.getByLabelText('Name'), name)
      await user.click(region.getByRole('button', { name: 'Save workstation' }))
      await region.findByText(`${code} · ${name}`)
    }
    expect(createdWorkstations).toEqual([{ code: 'WS1', name: 'Prep' }, { code: 'WS2', name: 'Exit' }])
    expect(createdCells).toEqual([{ site: SITE, area: AREA, code: 'PC1', name: 'Packing cell', flow_mode: 'pull_cell' }])
    let steps = within(region.getByRole('list', { name: 'Workstation order' })).getAllByRole('listitem')
    expect(steps[1]).toHaveTextContent('Step 2WS2 · ExitFinal output')
    await user.click(region.getByRole('button', { name: 'Move WS2 up' }))
    steps = within(region.getByRole('list', { name: 'Workstation order' })).getAllByRole('listitem')
    expect(steps[0]).toHaveTextContent('Step 1WS2 · Exit')
    expect(steps[1]).toHaveTextContent('Step 2WS1 · PrepFinal output')
    await user.click(region.getByRole('button', { name: 'Save step order' }))
    await waitFor(() => expect(region.queryByRole('button', { name: 'Save step order' })).not.toBeInTheDocument())
    expect(reordered).toEqual([{ station_ids: ['WS2', 'WS1'] }])
    const edit = within(steps[0]).getByRole('button', { name: 'Edit workstation' })
    await user.click(edit)
    expect(within(screen.getByRole('dialog')).queryByLabelText('Assembly area')).not.toBeInTheDocument()
    expect(screen.getByText(/This cell sets the workstation’s assembly area/)).toBeInTheDocument()
  })

  it('assigns an existing workstation and removes it without deleting the record', async () => {
    let row = WORKSTATION
    const changes = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      if (url === '/api/v1/auth/me/') return json(200, ADMIN)
      if (url === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (url.startsWith('/api/v1/organisation/tree/')) {
        return json(200, { site: WORKSTATION.site_detail, departments: [], unassigned_workstations: [] })
      }
      if (url === `/api/v1/cells/${CELL}/workstations/` && options.method === 'POST') {
        changes.push(JSON.parse(options.body))
        row = { ...WORKSTATION, production_cell: PULL_CELL, step_sequence: 1, is_output_station: true }
        return json(201, row)
      }
      if (url === `/api/v1/cells/${CELL}/workstations/${WS}/` && options.method === 'DELETE') {
        changes.push('removed from cell')
        row = WORKSTATION
        return new Response(null, { status: 204 })
      }
      if (url.startsWith('/api/v1/cells/')) return json(200, { results: [PULL_CELL] })
      if (url.startsWith('/api/v1/stations/')) return json(200, { results: [row] })
      return json(200, { results: [] })
    })
    renderSetup()
    const user = userEvent.setup()
    await user.click(await screen.findByText('Packing cell (PC1)'))
    const region = within(screen.getByRole('region', { name: 'Packing cell workstations' }))
    await user.click(region.getByRole('button', { name: 'Assign existing workstation' }))
    await user.selectOptions(region.getByLabelText('Workstation'), WS)
    await user.click(region.getByRole('button', { name: 'Assign workstation' }))
    expect(await region.findByText('Final output')).toBeInTheDocument()
    const remove = region.getByRole('button', { name: 'Remove from cell' })
    await waitFor(() => expect(remove).toBeEnabled())
    await user.click(remove)
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Confirm remove' }))
    expect(await region.findByText('No workstations in this cell yet.')).toBeInTheDocument()
    expect(screen.getByRole('rowheader', { name: 'ST-01 · Bench 1' })).toBeInTheDocument()
    expect(changes).toEqual([{ station_id: WS }, 'removed from cell'])
  })

  it('links setup prerequisites to the React assembly area section', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      if (url === '/api/v1/auth/me/') return json(200, ADMIN)
      if (url.startsWith('/api/v1/organisation/tree/')) {
        return json(200, { site: WORKSTATION.site_detail, departments: [], unassigned_workstations: [] })
      }
      return json(200, { results: [] })
    })
    renderSetup()
    expect(await screen.findByRole('link', { name: 'assembly area' })).toHaveAttribute('href', '#areas')
    await userEvent.click(screen.getByRole('button', { name: 'Add assembly area' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('Add assembly area')
    expect(screen.queryByRole('link', { name: /django/i })).not.toBeInTheDocument()
  })
})
