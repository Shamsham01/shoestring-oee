import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../auth/AuthContext'
import Home from '../pages/Home'

const SUPERVISOR = { username: 'sup', display_name: 'Sup Visor', roles: ['supervisor'] }
const OPERATOR = { username: 'op', display_name: 'Op', roles: ['operator'] }

const MISSING = {
  available: false, numerator: null, denominator: null,
  reason: 'no_approved_standard', reason_label: 'No approved standard',
}
const NO_COST = { available: false, reason: 'no_cost_set', reason_label: 'No cost set', amount: null }
const STATION = { id: 'st-1', code: 'ST-01', name: 'Bench 1', cell: 'area-1' }

function row(overrides) {
  return {
    kind: 'department', id: 'dept-1', code: 'CUT', name: 'Cutting', unassigned: false,
    workstations: 1,
    counts: {
      output: 10, scrap: 2, downtime_seconds: 90, downtime_minutes: 1,
      reason: null, reason_label: null, omitted_workstations: 0,
      unit_of_measure: 'pcs',
      output_mixed_units: false,
      output_by_unit: [{ unit: 'pcs', quantity: 10 }],
      scrap_unit_of_measure: 'pcs',
      scrap_mixed_units: false,
      scrap_by_unit: [{ unit: 'pcs', quantity: 2 }],
    },
    oee: MISSING,
    availability: { available: true, numerator: 4, denominator: 5, reason: null, reason_label: null },
    performance: MISSING,
    quality: { available: true, numerator: 7, denominator: 10, reason: null, reason_label: null },
    scrap_percent: { available: true, numerator: 2, denominator: 10, reason: null, reason_label: null },
    costs: {
      output_value: NO_COST,
      scrap_cost: NO_COST,
      downtime_cost: { available: true, reason: null, reason_label: null, amount: '15.0000' },
      potential_sales: NO_COST,
    },
    ...overrides,
  }
}

function homeBody(search) {
  const department = search.get('department')
  const area = search.get('area')
  if (area === 'area-1') {
    return {
      level: 'workstation',
      drill: {
        department: { id: 'dept-1', code: 'CUT', name: 'Cutting', unassigned: false },
        area: { id: 'area-1', code: 'A1', name: 'Line A', unassigned: false },
      },
      rows: [row({
        kind: 'workstation', id: 'st-1', code: 'ST-01', name: 'Bench 1', workstation: STATION,
      })],
    }
  }
  if (department === 'dept-1') {
    return {
      level: 'area',
      drill: {
        department: { id: 'dept-1', code: 'CUT', name: 'Cutting', unassigned: false },
        area: null,
      },
      rows: [row({ kind: 'area', id: 'area-1', code: 'A1', name: 'Line A' })],
    }
  }
  return {
    level: 'department',
    drill: { department: null, area: null },
    rows: [row()],
  }
}

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('supervisor home', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/health/') {
        return json(200, { status: 'ok', database: 'ok', version: 'test' })
      }
      if (parsed.pathname === '/api/v1/dashboards/home/') {
        const body = homeBody(parsed.searchParams)
        return json(200, {
          definition: 'OEE_V1',
          period: { key: 'today', label: 'Today', start: null, end: null, time_zone: 'UTC', as_of: '' },
          empty_reason: null,
          totals: row({ kind: 'site', id: 'site', name: 'Site' }),
          ...body,
        })
      }
      if (parsed.pathname === '/api/v1/dashboards/charts/') {
        return json(200, {
          scope: { kind: 'site', id: null, name: 'Site' },
          period: { label: 'Today' },
          trend: [
            {
              label: '08:00', start: 's1', end: 'e1',
              oee: {
                available: false, numerator: null, denominator: null,
                reason: 'no_planned_production_time', reason_label: 'No planned production time',
              },
            },
            {
              label: '10:00', start: 's2', end: 'e2',
              oee: { available: true, numerator: 4, denominator: 5, reason: null, reason_label: null },
            },
          ],
          losses: {
            note: 'Downtime by reason is recorded interruption time. It is not an Availability loss.',
            downtime_by_reason: [{ id: 'r1', name: 'Waiting for material', seconds: 90 }],
            scrap_by_reason: [],
          },
        })
      }
      if (parsed.pathname === '/api/v1/dashboards/live/') {
        return json(200, { rows: [] })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  function renderHome() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/']}>
          <AuthProvider><Home /></AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('drills from department to area to the operator workstation', async () => {
    renderHome()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Cutting' }))
    await user.click(await screen.findByRole('button', { name: 'Line A' }))
    const link = await screen.findByRole('link', { name: 'Bench 1' })
    expect(link).toHaveAttribute('href', '/operator')
    await user.click(link)
    expect(JSON.parse(localStorage.getItem('shoestring.workstation'))).toMatchObject(STATION)
    const calls = globalThis.fetch.mock.calls.map(([url]) => String(url))
    expect(calls.some((url) => url.includes('department=dept-1'))).toBe(true)
    expect(calls.some((url) => url.includes('area=area-1'))).toBe(true)
  })

  it('switches units, percent, and cost without turning a gap into zero', async () => {
    renderHome()
    expect(await screen.findByRole('heading', { name: 'Site efficiency & profitability' })).toBeInTheDocument()
    expect(screen.getByTestId('screen-fit')).toBeInTheDocument()
    expect(await screen.findAllByText('1 min 30 s')).not.toHaveLength(0)
    expect(screen.getByTestId('kpi-strip')).toBeInTheDocument()
    expect(screen.getByTestId('hourly-pace')).toBeInTheDocument()
    expect(screen.getByTestId('hierarchy-table')).toBeInTheDocument()
    expect(screen.getAllByText('10 pcs').length).toBeGreaterThan(0)
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
    expect(await screen.findAllByText('Not available')).not.toHaveLength(0)
    expect(screen.getByText('No hourly pace for this period.')).toBeInTheDocument()
    expect(screen.getByText('80%')).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('radio', { name: '%' }))
    expect(screen.getAllByText('Not available').length).toBeGreaterThan(0)
    expect(screen.getAllByText('No approved standard').length).toBeGreaterThan(0)
    expect(screen.getAllByText('80%').length).toBeGreaterThan(0)
    expect(screen.getAllByText('70%').length).toBeGreaterThan(0)
    expect(screen.queryByText('0%')).not.toBeInTheDocument()

    await user.click(screen.getByRole('radio', { name: 'Cost' }))
    expect(screen.getAllByText('No cost set').length).toBeGreaterThan(0)
    expect(screen.getAllByText('15.0000').length).toBeGreaterThan(0)
    expect(screen.queryByText('0.0000')).not.toBeInTheDocument()
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
  })

  it('names each hour of pace, including a shift with no target', async () => {
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/health/') {
        return json(200, { status: 'ok', database: 'ok', version: 'test' })
      }
      if (parsed.pathname === '/api/v1/dashboards/home/') {
        return json(200, {
          definition: 'OEE_V1',
          period: { key: 'today', label: 'Today', start: null, end: null, time_zone: 'UTC', as_of: '' },
          empty_reason: null,
          totals: row({ kind: 'site', id: 'site', name: 'Site' }),
          level: 'department',
          drill: { department: null, area: null },
          rows: [row()],
          hourly: {
            anchor_label: '08:00',
            grain: 'hour',
            reason: null,
            reason_label: null,
            points: [
              {
                label: '08:00', start: 's1', end: 'e1', good: 0, target: null,
                scrap: 0, downtime_seconds: 0, status: 'learning',
              },
              {
                label: '10:00', start: 's2', end: 'e2', good: 7, target: 13,
                scrap: 0, downtime_seconds: 0, status: 'below',
              },
            ],
          },
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderHome()
    expect(await screen.findByText(/Anchored to the first shift start at 08:00/)).toBeInTheDocument()
    const learning = screen.getByLabelText('08:00, 0 good, no target, 0 scrap, downtime 0 s')
    const below = screen.getByLabelText('10:00, 7 good, target 13, 0 scrap, downtime 0 s')
    expect(learning).toHaveAttribute('data-status', 'learning')
    expect(below).toHaveAttribute('data-status', 'below')
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
  })

  it('downloads the current filter as CSV', async () => {
    renderHome()
    const user = userEvent.setup()
    const link = await screen.findByRole('link', { name: 'Download CSV' })
    expect(link.getAttribute('href')).toContain('/api/v1/export/home/')
    expect(link.getAttribute('href')).toContain('format=csv')
    expect(link.getAttribute('href')).toContain('period=today')
    await user.click(screen.getByRole('radio', { name: 'Last 7 days' }))
    expect(screen.getByRole('link', { name: 'Download CSV' }).getAttribute('href'))
      .toContain('period=last_7_days')
    await user.click(await screen.findByRole('button', { name: 'Cutting' }))
    expect(screen.getByRole('link', { name: 'Download CSV' }).getAttribute('href'))
      .toContain('department=dept-1')
  })
})

describe('operator home', () => {
  it('keeps the area cards and does not request costs', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname.startsWith('/api/v1/dashboards/')) {
        throw new Error(`operator requested ${parsed.pathname}`)
      }
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, OPERATOR)
      if (parsed.pathname === '/api/v1/health/') {
        return json(200, { status: 'ok', database: 'ok', version: 'test' })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/']}>
          <AuthProvider><Home /></AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByRole('link', { name: 'Operator' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Site performance' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Site efficiency & profitability' })).not.toBeInTheDocument()
    expect(screen.queryByText('No cost set')).not.toBeInTheDocument()
  })
})
