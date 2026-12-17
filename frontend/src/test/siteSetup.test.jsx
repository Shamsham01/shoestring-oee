import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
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

  it('creates a production cell and adds its final workstation with a step number', async () => {
    let cell = null
    const createdWorkstations = []
    const createdCells = []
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
      if (url.startsWith('/api/v1/stations/')) return json(200, { results: [] })
      if (url === '/api/v1/cells/' && options.method === 'POST') {
        createdCells.push(JSON.parse(options.body))
        cell = PULL_CELL
        return json(201, cell)
      }
      if (url.startsWith('/api/v1/cells/')) return json(200, { results: cell ? [cell] : [] })
      if (url === '/api/v1/organisation/workstations/' && options.method === 'POST') {
        createdWorkstations.push(JSON.parse(options.body))
        return json(201, WORKSTATION)
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderSetup()
    const user = userEvent.setup()
    expect(await screen.findByRole('heading', { name: 'Production cells' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Workstations' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add production cell' }))
    await user.selectOptions(screen.getByLabelText('Assembly area'), AREA)
    await user.type(screen.getByLabelText('Code'), 'PC1')
    await user.type(screen.getByLabelText('Name'), 'Packing cell')
    await user.click(screen.getByRole('button', { name: 'Save production cell' }))
    const add = await screen.findByRole('button', { name: 'Add workstation to cell' })
    await waitFor(() => expect(add).toBeEnabled())
    await user.click(add)
    expect(screen.getByLabelText('Production cell')).toHaveValue(CELL)
    await user.type(screen.getByLabelText('Code'), 'WS5')
    await user.type(screen.getByLabelText('Name'), 'Pack exit')
    await user.type(screen.getByLabelText('Step number'), '5')
    await user.click(screen.getByLabelText('Final output workstation'))
    await user.click(screen.getByRole('button', { name: 'Save workstation' }))
    await waitFor(() => expect(createdWorkstations).toEqual([{
      site: SITE, code: 'WS5', name: 'Pack exit', area: AREA, standard_manning: null,
      production_cell: CELL, step_sequence: 5, is_output_station: true,
    }]))
    expect(createdCells).toEqual([{
      site: SITE, area: AREA, code: 'PC1', name: 'Packing cell', flow_mode: 'pull_cell',
    }])
  })
})
