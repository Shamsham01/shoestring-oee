import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useLocation } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'
import Home from '../pages/Home'

const SUPERVISOR = { username: 'sup', display_name: 'Sup Visor', roles: ['supervisor'] }

const OPTIONS = {
  product_families: [
    { id: 'fam-1', code: 'FAM', name: 'Widgets' },
    { id: 'fam-2', code: 'OTH', name: 'Other' },
  ],
  products: [
    { id: 'prod-1', code: 'P1', name: 'Widget', product_family_id: 'fam-1' },
    { id: 'prod-2', code: 'P2', name: 'Bolt', product_family_id: 'fam-2' },
  ],
  operations: [
    { id: 'op-1', code: 'OP10', name: 'Cut' },
  ],
}

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function homeBody() {
  return {
    definition: 'OEE_V1',
    period: { key: 'today', label: 'Today', start: null, end: null, time_zone: 'UTC', as_of: '' },
    empty_reason: null,
    filters: {},
    totals: null,
    level: 'department',
    drill: { department: null, area: null },
    rows: [],
  }
}

function overviewBody() {
  return {
    definition: 'OEE_V1',
    as_of: '2026-06-02T10:25:00.000Z',
    period: { key: 'current_shift', label: 'Current shift' },
    filters: {},
    empty_reason: null,
    site: { id: 'site-1', name: 'North Plant', counts: { processed: 0 } },
    departments: [{
      id: 'dept-1', code: 'CUT', name: 'Cutting', unassigned: false,
      counts: { processed: 1 },
    }],
    areas: [],
    workstations: [],
    charts: { scope: { name: 'North Plant' }, trend: [], losses: { downtime_by_reason: [], scrap_by_reason: [] } },
  }
}

function SearchProbe() {
  const location = useLocation()
  return <div data-testid="search">{location.search}</div>
}

function renderHome(path = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <Home />
          <SearchProbe />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function renderDashboard(path = '/dashboard') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
          <SearchProbe />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('dashboard and home filters', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/health/') {
        return json(200, { status: 'ok', database: 'ok', version: 'test' })
      }
      if (parsed.pathname === '/api/v1/dashboards/filter-options/') return json(200, OPTIONS)
      if (parsed.pathname === '/api/v1/dashboards/home/') return json(200, homeBody())
      if (parsed.pathname === '/api/v1/dashboards/charts/') {
        return json(200, {
          scope: { name: 'Site' },
          period: { label: 'Today' },
          trend: [],
          losses: { downtime_by_reason: [], scrap_by_reason: [] },
        })
      }
      if (parsed.pathname === '/api/v1/dashboards/live/') return json(200, { rows: [] })
      if (parsed.pathname === '/api/v1/dashboards/overview/') return json(200, overviewBody())
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  it('renders the filter bar, syncs it to the URL, and resets it', async () => {
    renderHome('/')
    const user = userEvent.setup()
    const bar = await screen.findByTestId('dashboard-filters')
    expect(bar).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Today' })).toBeChecked()
    expect(screen.getByRole('radio', { name: 'Last 30 days' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Custom range' })).toBeInTheDocument()
    expect(screen.queryByLabelText('From')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('To')).not.toBeInTheDocument()
    expect(await screen.findByRole('option', { name: 'FAM — Widgets' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'P2 — Bolt' })).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Product family'), 'fam-1')
    expect(screen.getByTestId('search')).toHaveTextContent('product_family_id=fam-1')
    expect(screen.queryByRole('option', { name: 'P2 — Bolt' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'P1 — Widget' })).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Product'), 'prod-1')
    await user.selectOptions(screen.getByLabelText('Operation'), 'op-1')
    await user.type(screen.getByLabelText('Find a product'), 'wid')
    expect(screen.getByLabelText('Find a product')).toHaveValue('wid')

    await user.click(screen.getByRole('radio', { name: 'Last 7 days' }))
    const search = screen.getByTestId('search').textContent
    expect(search).toContain('period=last_7_days')
    expect(search).toContain('product_id=prod-1')
    expect(search).toContain('operation_id=op-1')
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map(([url]) => String(url))
      expect(calls.some((url) => (
        url.includes('/dashboards/home/')
        && url.includes('product_id=prod-1')
        && url.includes('product_family_id=fam-1')
        && url.includes('operation_id=op-1')
        && url.includes('period=last_7_days')
      ))).toBe(true)
    })
    expect(screen.getByRole('link', { name: 'Download CSV' }).getAttribute('href'))
      .toContain('product_id=prod-1')

    await user.click(screen.getByRole('button', { name: /Family: Widgets/ }))
    expect(screen.getByTestId('search').textContent).not.toContain('product_family_id')

    await user.click(screen.getByRole('button', { name: 'Reset filters' }))
    const reset = screen.getByTestId('search').textContent
    expect(reset).not.toContain('product_id')
    expect(reset).not.toContain('operation_id')
    expect(reset).not.toContain('period=')
    expect(screen.getByRole('radio', { name: 'Today' })).toBeChecked()
  })

  it('keeps a shared filter URL and applies a custom range', async () => {
    renderHome('/?period=last_30_days&product_id=prod-1&product_family_id=fam-1&operation_id=op-1')
    expect(await screen.findByRole('option', { name: 'P1 — Widget' })).toBeInTheDocument()
    expect(screen.getByLabelText('Product')).toHaveValue('prod-1')
    expect(screen.getByLabelText('Product family')).toHaveValue('fam-1')
    expect(screen.getByLabelText('Operation')).toHaveValue('op-1')
    expect(screen.getByRole('radio', { name: 'Last 30 days' })).toBeChecked()
    expect(screen.getByRole('button', { name: /Product: Widget/ })).toBeInTheDocument()
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map(([url]) => String(url))
      expect(calls.some((url) => url.includes('period=last_30_days') && url.includes('product_id=prod-1'))).toBe(true)
    })

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Hide filters' }))
    expect(screen.getByRole('button', { name: 'Show filters' })).toHaveAttribute('aria-expanded', 'false')
    expect(document.getElementById('home-filters')).toHaveAttribute('hidden')
    await user.click(screen.getByRole('button', { name: 'Show filters' }))
    expect(document.getElementById('home-filters')).not.toHaveAttribute('hidden')
    await user.click(screen.getByRole('radio', { name: 'Custom range' }))
    expect(screen.getByLabelText('From')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-06-01' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-06-02' } })
    await waitFor(() => {
      const search = screen.getByTestId('search').textContent
      expect(search).toContain('start=2026-06-01')
      expect(search).toContain('end=2026-06-02')
      expect(search).toContain('period=custom')
    })
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map(([url]) => String(url))
      expect(calls.some((url) => (
        url.includes('/dashboards/home/')
        && url.includes('start=2026-06-01')
        && url.includes('end=2026-06-02')
        && url.includes('period=custom')
      ))).toBe(true)
    })
  })

  it('filters the dashboard overview and keeps the filters on drill links', async () => {
    renderDashboard('/dashboard?product_id=prod-1&product_family_id=fam-1')
    expect(await screen.findByRole('heading', { name: 'Live overview' })).toBeInTheDocument()
    const user = userEvent.setup()
    // The hero leads the page; the filters sit in a secondary row that starts collapsed.
    await user.click(await screen.findByRole('button', { name: 'Show filters' }))
    expect(await screen.findByLabelText('Product')).toHaveValue('prod-1')
    expect(screen.getByRole('radio', { name: 'Current shift' })).toBeChecked()
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.map(([url]) => String(url))
      expect(calls.some((url) => (
        url.includes('/dashboards/overview/')
        && url.includes('product_id=prod-1')
        && url.includes('product_family_id=fam-1')
      ))).toBe(true)
    })
    const cutting = await screen.findByRole('link', { name: /Cutting/ })
    expect(cutting.getAttribute('href')).toContain('product_id=prod-1')
    expect(cutting.getAttribute('href')).toContain('product_family_id=fam-1')

    await user.click(screen.getByRole('radio', { name: 'Custom range' }))
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-05-01' } })
    expect(await screen.findByText('Choose a start and end date.')).toBeInTheDocument()
    const beforeBoth = globalThis.fetch.mock.calls.length
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-05-02' } })
    await waitFor(() => {
      const calls = globalThis.fetch.mock.calls.slice(beforeBoth).map(([url]) => String(url))
      expect(calls.some((url) => (
        url.includes('/dashboards/overview/')
        && url.includes('period=custom')
        && url.includes('start=2026-05-01')
        && url.includes('end=2026-05-02')
      ))).toBe(true)
    })

    await user.click(screen.getByRole('button', { name: 'Reset filters' }))
    expect(screen.getByTestId('search').textContent).not.toContain('product_id')
    expect(screen.getByRole('radio', { name: 'Current shift' })).toBeChecked()
    expect(screen.getByTestId('screen-fit')).toBeInTheDocument()
  })
})
