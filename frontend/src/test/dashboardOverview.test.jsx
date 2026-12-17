import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'

const SUPERVISOR = { username: 'sup', display_name: 'Supervisor', roles: ['supervisor'] }
const OPERATOR = { username: 'op1', display_name: 'Op One', roles: ['operator'] }
const REPORTING = { username: 'rep', display_name: 'Report', roles: ['reporting'] }

function json(status, body) {
  return new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function page(results) {
  return { count: results.length, next: null, previous: null, results }
}

function factor(numerator, denominator) {
  return {
    available: true, numerator, denominator, reason: null, reason_label: null,
  }
}

function counts(processed, good, scrap) {
  return {
    processed,
    good,
    scrap,
    unit_of_measure: 'pcs',
    processed_mixed_units: false,
    good_mixed_units: false,
    scrap_mixed_units: false,
    processed_by_unit: [{ unit: 'pcs', quantity: processed }],
    good_by_unit: [{ unit: 'pcs', quantity: good }],
    scrap_by_unit: [{ unit: 'pcs', quantity: scrap }],
    good_unit_of_measure: 'pcs',
    scrap_unit_of_measure: 'pcs',
    reason: null,
    reason_label: null,
  }
}

function actuals(processed, good, scrap, status, percent = 85) {
  return {
    oee: factor(percent, 100),
    availability: factor(90, 100),
    performance: factor(95, 100),
    quality: factor(good, processed || 1),
    counts: counts(processed, good, scrap),
    status,
  }
}

function headline(processed, good, scrap, percent = 85) {
  return {
    oee: factor(percent, 100),
    // The server's good_output block puts the good figure in `output`, the way
    // the Home board reads it: only accepted units count.
    good_output: {
      ...counts(processed, good, scrap),
      output: good,
      output_by_unit: [{ unit: 'pcs', quantity: good }],
    },
    sales_value: { available: true, reason: null, reason_label: null, amount: '204.0000' },
    gross_margin: { available: true, reason: null, reason_label: null, amount: '120.0000' },
    manning: {
      active: 2,
      actual: '2.50',
      standard: '3.00',
      labour_efficiency: factor(80, 100),
      labour_seconds: 9000,
      configured: 2,
      stations: 2,
    },
    workstations: 2,
  }
}

function overviewBody(search) {
  const department = search.get('department')
  const area = search.get('area')
  let scope = { kind: 'site', id: 'site-1', name: 'North Plant' }
  let focus = headline(20, 17, 1)
  if (area === 'zone-1') {
    scope = { kind: 'area', id: 'zone-1', name: 'Red Zone' }
    focus = headline(10, 9, 0)
  } else if (department === 'dept-1') {
    scope = { kind: 'department', id: 'dept-1', name: 'Cutting' }
    focus = headline(10, 9, 0)
  }
  return {
    definition: 'OEE_V1',
    as_of: '2026-06-02T10:25:00.000Z',
    period: { key: 'current_shift', label: 'Current shift' },
    headline: focus,
    site: {
      id: 'site-1', code: 'NORTH', name: 'North Plant',
      ...actuals(20, 17, 1, { running: 1, paused: 0, downtime: 1, idle: 0 }),
    },
    departments: [
      {
        id: 'dept-1', code: 'CUT', name: 'Cutting', unassigned: false,
        ...actuals(10, 9, 0, { running: 1, paused: 0, downtime: 0, idle: 0 }),
      },
      {
        id: 'dept-2', code: 'FIN', name: 'Finishing', unassigned: false,
        ...actuals(10, 8, 1, { running: 0, paused: 0, downtime: 1, idle: 0 }, 40),
      },
    ],
    areas: [
      {
        id: 'zone-1', code: 'RED', name: 'Red Zone', unassigned: false, department_id: 'dept-1',
        ...actuals(10, 9, 0, { running: 1, paused: 0, downtime: 0, idle: 0 }),
      },
      {
        id: 'zone-2', code: 'BLU', name: 'Blue Zone', unassigned: false, department_id: 'dept-2',
        ...actuals(10, 8, 1, { running: 0, paused: 0, downtime: 1, idle: 0 }, 40),
      },
    ],
    workstations: [
      {
        id: 'st-1', code: 'ST-01', name: 'Bench 1',
        department_id: 'dept-1', area_id: 'zone-1',
        department_name: 'Cutting', area_name: 'Red Zone',
        state: 'running',
        job: {
          job_number: 'J-100', product_code: 'WIDGET', product_name: 'Widget',
          planned: 10, processed: 4, unit_of_measure: 'pcs',
        },
        operators: ['Sam Lee'],
        interruption: null,
        oee: factor(85, 100),
        availability: factor(90, 100),
        performance: factor(95, 100),
        quality: factor(9, 10),
      },
      {
        id: 'st-2', code: 'ST-02', name: 'Bench 2',
        department_id: 'dept-2', area_id: 'zone-2',
        department_name: 'Finishing', area_name: 'Blue Zone',
        state: 'downtime',
        job: {
          job_number: 'J-200', product_code: 'WIDGET', product_name: 'Widget',
          planned: 10, processed: 2, unit_of_measure: 'pcs',
        },
        operators: [],
        interruption: { classification: 'UNPLANNED_DOWNTIME', reason: 'Equipment fault' },
        oee: factor(40, 100),
        availability: factor(40, 100),
        performance: factor(80, 100),
        quality: factor(8, 10),
      },
    ],
    charts: {
      scope,
      empty_reason: null,
      empty_reason_label: null,
      trend: [{
        label: '10:00',
        start: '2026-06-02T10:00:00.000Z',
        end: '2026-06-02T11:00:00.000Z',
        oee: factor(85, 100),
        output: { quantity: 4, unit_of_measure: 'pcs', mixed_units: false, by_unit: [] },
      }],
      losses: {
        downtime_by_reason: [{ id: 'reason-1', name: 'Equipment fault', seconds: 120, count: 1 }],
        scrap_by_reason: [],
      },
      paretos: {
        scrap: {
          unit: 'quantity',
          total: 3,
          rows: [{
            id: 'scratch', name: 'Scratch', value: 3, percent: 100,
            cumulative_percent: 100, other: false,
          }],
        },
        rework: { unit: 'quantity', total: 0, rows: [] },
        downtime: { unit: 'minutes', total: 0, rows: [] },
      },
    },
    zone_choices: [
      { id: 'zone-1', code: 'RED', name: 'Red Zone', unassigned: false, department_id: 'dept-1' },
      { id: 'zone-2', code: 'BLU', name: 'Blue Zone', unassigned: false, department_id: 'dept-2' },
    ],
  }
}

function renderAt(path) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('live overview drill-down', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/dashboards/overview/') return json(200, overviewBody(parsed.searchParams))
      if (parsed.pathname === '/api/v1/stations/st-1/') {
        return json(200, {
          id: 'st-1', code: 'ST-01', name: 'Bench 1', site: 'site-1', cell: 'zone-1',
          current_session: null, unfinished_jobs: [],
        })
      }
      if (parsed.pathname === '/api/v1/jobs/') return json(200, page([]))
      if (parsed.pathname === '/api/v1/schedules/current/') {
        return json(200, {
          id: null,
          workstation: { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
          local_date: '2026-06-02',
          time_zone: 'UTC',
          period: 'day',
          shift: null,
          entries: [],
          completed_entries: [],
        })
      }
      if (parsed.pathname.startsWith('/api/v1/participation/')) {
        return json(200, { intervals: [], uncertain_intervals: [] })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  it('stacks the four site strips and drills into a department, then a zone, then a workstation', async () => {
    renderAt('/dashboard')
    expect(await screen.findByRole('heading', { name: 'Live overview' })).toBeInTheDocument()
    expect(await screen.findByTestId('actuals-strip')).toHaveTextContent('North Plant')
    expect(screen.getByTestId('departments-strip')).toHaveTextContent('Cutting')
    expect(screen.getByTestId('departments-strip')).toHaveTextContent('Finishing')
    expect(screen.getByTestId('zones-strip')).toHaveTextContent('Red Zone')
    expect(screen.getByTestId('zones-strip')).toHaveTextContent('Blue Zone')
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 2')
    expect(screen.getByTestId('screen-fit')).toBeInTheDocument()
    expect(screen.getByTestId('overview-board')).toContainElement(screen.getByTestId('workstations-strip'))
    expect(screen.getByText('Sam Lee')).toBeInTheDocument()
    expect(screen.getAllByText('Equipment fault').length).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: 'Review records' })).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(within(screen.getByTestId('departments-strip')).getByRole('link', { name: /Cutting/ }))
    expect(await screen.findByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Site')
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Cutting')
    expect(screen.getByTestId('actuals-strip')).toHaveTextContent('Cutting')
    expect(screen.queryByTestId('departments-strip')).not.toBeInTheDocument()
    expect(screen.getByTestId('zones-strip')).toHaveTextContent('Red Zone')
    expect(screen.getByTestId('zones-strip')).not.toHaveTextContent('Blue Zone')
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')
    expect(screen.getByTestId('workstations-strip')).not.toHaveTextContent('Bench 2')
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('department=dept-1'),
        expect.anything(),
      )
    })
    expect(await screen.findByText(/Cutting\. Each point/)).toBeInTheDocument()

    await user.click(within(screen.getByTestId('zones-strip')).getByRole('link', { name: /Red Zone/ }))
    const crumbs = await screen.findByRole('navigation', { name: 'Breadcrumb' })
    expect(crumbs).toHaveTextContent('Site')
    expect(crumbs).toHaveTextContent('Cutting')
    expect(crumbs).toHaveTextContent('Red Zone')
    expect(screen.getByTestId('actuals-strip')).toHaveTextContent('Red Zone')
    expect(screen.queryByTestId('departments-strip')).not.toBeInTheDocument()
    expect(screen.queryByTestId('zones-strip')).not.toBeInTheDocument()
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')
    expect(screen.queryByText('Bench 2')).not.toBeInTheDocument()
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map((call) => String(call[0]))
      expect(calls.some((url) => url.includes('area=zone-1') && !url.includes('department='))).toBe(true)
    })
    expect(await screen.findByText(/Red Zone\. Each point/)).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Open workstation Bench 1' }))
    expect(await screen.findByRole('region', { name: 'Current workstation' })).toHaveTextContent('Bench 1 (ST-01)')
    expect(screen.queryByText(/Ask a supervisor/)).not.toBeInTheDocument()
  })

  it('leads with a hero: site OEE, good output, sales value, and manning', async () => {
    renderAt('/dashboard')
    const hero = await screen.findByTestId('actuals-strip')
    expect(hero).toHaveTextContent('North Plant')
    expect(within(hero).getByTestId('hero-oee')).toHaveTextContent('85%')
    expect(within(hero).getByTestId('hero-good-output')).toHaveTextContent('17 pcs')
    expect(within(hero).getByTestId('hero-sales-value')).toHaveTextContent('204.0000')
    const manning = within(hero).getByTestId('hero-manning')
    expect(manning).toHaveTextContent('2')
    expect(manning).toHaveTextContent('2.50')
    expect(manning).toHaveTextContent('3.00')
    expect(manning).toHaveTextContent('80%')
    // The Availability, Performance, and Quality meters stay with the headline.
    expect(within(hero).getByRole('meter', { name: 'Availability' })).toBeInTheDocument()
  })

  it('keeps the filters in a secondary row that starts collapsed', async () => {
    renderAt('/dashboard')
    expect(await screen.findByTestId('actuals-strip')).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: 'Show filters' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(document.getElementById('overview-filters')).toHaveAttribute('hidden')
    await userEvent.setup().click(toggle)
    expect(screen.getByRole('button', { name: 'Hide filters' })).toHaveAttribute('aria-expanded', 'true')
    expect(document.getElementById('overview-filters')).not.toHaveAttribute('hidden')
    expect(screen.getByRole('radio', { name: 'Current shift' })).toBeChecked()
  })

  it('does not render a sales card when the headline does not contain financial figures', async () => {
    const body = overviewBody(new URLSearchParams())
    delete body.headline.sales_value
    delete body.headline.gross_margin
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/dashboards/overview/') return json(200, body)
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderAt('/dashboard')
    const hero = await screen.findByTestId('actuals-strip')
    expect(within(hero).getByTestId('hero-good-output')).toBeInTheDocument()
    expect(within(hero).getByTestId('hero-manning')).toBeInTheDocument()
    expect(within(hero).queryByTestId('hero-sales-value')).not.toBeInTheDocument()
    expect(within(hero).queryByText('Sales value')).not.toBeInTheDocument()
  })

  it('shows a missing OEE as not available with its reason, never as 0%', async () => {
    const body = overviewBody(new URLSearchParams())
    const missing = {
      available: false, numerator: null, denominator: null,
      reason: 'no_processed_quantity', reason_label: 'No processed quantity',
    }
    body.site.oee = missing
    body.headline.oee = missing
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/dashboards/overview/') return json(200, body)
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderAt('/dashboard')
    const oee = await screen.findByTestId('hero-oee')
    expect(oee).toHaveTextContent('Not available')
    expect(oee).toHaveTextContent('No processed quantity')
    expect(oee).not.toHaveTextContent('0%')
  })

  it('lets a reporting user open a department route', async () => {
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, REPORTING)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/dashboards/overview/') return json(200, overviewBody(parsed.searchParams))
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderAt('/dashboard/departments/dept-1')
    expect(await screen.findByRole('heading', { name: 'Live overview' })).toBeInTheDocument()
    expect(screen.queryByText('Not available for your role')).not.toBeInTheDocument()
    expect(await screen.findByTestId('actuals-strip')).toHaveTextContent('Cutting')
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')
    expect(screen.getByTestId('hero-sales-value')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Download CSV' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Review records' })).not.toBeInTheDocument()
  })

  it('keeps a zones query on the overview request and the workstation grid', async () => {
    renderAt('/dashboard?zones=zone-1')
    expect(await screen.findByRole('heading', { name: 'Live overview' })).toBeInTheDocument()
    expect(await screen.findByTestId('zones-strip')).toHaveTextContent('Red Zone')
    expect(screen.getByTestId('zones-strip')).not.toHaveTextContent('Blue Zone')
    expect(screen.getByTestId('departments-strip')).toHaveTextContent('Cutting')
    expect(screen.getByTestId('departments-strip')).not.toHaveTextContent('Finishing')
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')
    expect(screen.getByTestId('workstations-strip')).not.toHaveTextContent('Bench 2')
    expect(screen.getByRole('button', { name: 'Red Zone' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'All zones' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('heading', { name: 'Scrap by reason' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Rework by reason' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Downtime by reason' })).toBeInTheDocument()
    expect(document.querySelector('[data-testid="pareto-scrap"] text')?.textContent).toBe('80%')
    expect(screen.getByText('No rework in this period.')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Scrap by reason' })).toHaveTextContent('Scratch')
    expect(screen.getByRole('link', { name: 'Download CSV' })).toHaveAttribute(
      'href', expect.stringContaining('zones=zone-1'),
    )
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('zones=zone-1'),
        expect.anything(),
      )
    })

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Idle' }))
    expect(screen.getByRole('button', { name: 'Idle' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('No workstations match this status.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'All', exact: true }))
    expect(screen.getByTestId('workstations-strip')).toHaveTextContent('Bench 1')

    await user.click(screen.getByRole('button', { name: 'All zones' }))
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map((call) => String(call[0]))
      const overviewCalls = calls.filter((url) => url.includes('/dashboards/overview/'))
      expect(overviewCalls.some((url) => !url.includes('zones='))).toBe(true)
    })
    expect(screen.getByTestId('zones-strip')).toHaveTextContent('Blue Zone')
    expect(screen.getByRole('button', { name: 'All zones' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('lets a supervisor open a zone route directly', async () => {
    renderAt('/dashboard/zones/zone-1')
    expect(await screen.findByRole('heading', { name: 'Red Zone' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Red Zone')
    expect(screen.queryByText('Not available for your role')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open workstation Bench 1' })).toHaveAttribute(
      'href',
      '/operator?workstation=st-1',
    )
  })
  it('never renders financial figures or requests the dashboard for an operator', async () => {
    const backend = fetch.getMockImplementation()
    fetch.mockImplementation((url, ...args) => (String(url).includes('/auth/me/')
      ? json(200, OPERATOR) : backend(url, ...args)))
    renderAt('/dashboard/zones/zone-1')
    expect(await screen.findByText('Not available for your role')).toBeInTheDocument()
    expect(screen.queryByTestId('hero-sales-value')).not.toBeInTheDocument()
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/dashboards/'))).toBe(false)
  })
})
