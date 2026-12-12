import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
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
  await user.click(screen.getByRole('button', { name: 'Edit area' }))
  await user.selectOptions(screen.getByLabelText('Assembly area'), '')
  await user.click(screen.getByRole('button', { name: 'Save workstation' }))
  expect(patches).toEqual([{
    site: SITE, code: 'ST-01', name: 'Bench 1', area: null, standard_manning: null,
  }])
  })
})