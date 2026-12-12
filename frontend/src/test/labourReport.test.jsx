import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import LabourReport from '../pages/LabourReport'

const STATION = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const FAMILY = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
const PRODUCT = 'cccccccc-cccc-cccc-cccc-cccccccccccc'
const OTHER = 'dddddddd-dddd-dddd-dddd-dddddddddddd'

function money(amount) {
  return { available: true, reason: null, reason_label: null, amount }
}

function rate(value) {
  return { available: true, value, reason: null, reason_label: null }
}

function missing(reason, label) {
  return { available: false, reason, reason_label: label, amount: null }
}

function metrics(overrides = {}) {
  return {
    labour_minutes: '60.0000',
    elapsed_minutes: '30.0000',
    good_units: 9,
    good_units_reason: null,
    scrap_units: 1,
    rework_units: 1,
    scrap_rework_units: 2,
    units_per_labour_hour: rate('9.0000'),
    labour_minutes_per_good_unit: rate('6.6667'),
    labour_cost: money('36.0000'),
    material_cost: money('22.5000'),
    material_unit_cost: money('2.5000'),
    labour_unit_cost: money('4.0000'),
    total_unit_cost: money('6.5000'),
    open_intervals: 0,
    uncertain_intervals: 0,
    ...overrides,
  }
}

function body(overrides = {}) {
  return {
    definition: 'LABOUR_V1',
    dataset: 'labour',
    scope_reason: null,
    scope_reason_label: null,
    summary: metrics(),
    by_workstation: [{
      workstation: { id: STATION, code: 'ST-01', name: 'Bench' },
      metrics: metrics(),
    }],
    by_product_operation: [{
      product: { id: PRODUCT, code: 'P1', name: 'Product 1' },
      operation: { id: 'op', code: 'OP10', name: 'Op 10' },
      metrics: metrics(),
    }],
    by_job: [{
      job: { id: 'job', job_number: 'J1' },
      order: { id: 'order', order_number: 'ORD-1' },
      product: { id: PRODUCT, code: 'P1', name: 'Product 1' },
      operation: { id: 'op', code: 'OP10', name: 'Op 10' },
      metrics: metrics(),
    }],
    options: {
      workstations: [{ id: STATION, code: 'ST-01', name: 'Bench' }],
      families: [{ id: FAMILY, code: 'FAM', name: 'Widgets' }],
      products: [
        { id: PRODUCT, code: 'P1', name: 'Product 1', family_id: FAMILY },
        { id: OTHER, code: 'P2', name: 'Product 2', family_id: 'other-family' },
      ],
      products_truncated: false,
    },
    ...overrides,
  }
}

function renderReport() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <LabourReport />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('labour productivity report', () => {
  beforeEach(() => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/reporting/labour/') {
        const station = parsed.searchParams.get('workstation_id')
        const payload = station
          ? body({ summary: metrics({ labour_minutes: '15.0000' }) })
          : body()
        return new Response(JSON.stringify(payload), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({ error: { code: 'not_found', message: 'Missing' } }), { status: 404 })
    })
  })

  it('shows summary figures, breakdowns, and a CSV export of the applied filters', async () => {
    renderReport()
    expect(await screen.findByRole('heading', { name: 'Labour productivity' })).toBeInTheDocument()
    expect((await screen.findAllByText('60.0000')).length).toBeGreaterThan(0)
    expect(screen.getByText(/30\.0000\s+elapsed/)).toBeInTheDocument()
    expect(screen.getAllByText('6.5000').length).toBeGreaterThan(0)
    const table = screen.getByRole('region', { name: 'Labour by workstation' })
    expect(within(table).getByRole('rowheader', { name: 'ST-01' })).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByRole('tab', { name: 'By job' }))
    expect(screen.getByRole('region', { name: 'Labour by job' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'ORD-1' })).toBeInTheDocument()

    const exported = screen.getByRole('link', { name: 'Export CSV' })
    expect(exported).toHaveAttribute('href', expect.stringContaining('format=csv'))
    expect(exported.getAttribute('href')).toContain('from=')
    expect(exported.getAttribute('href')).not.toContain('workstation_id')
  })

  it('applies a workstation filter only after Apply, and shows a missing cost as No cost set', async () => {
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      const station = parsed.searchParams.get('workstation_id')
      const payload = body({
        summary: metrics({
          labour_minutes: station ? '15.0000' : '60.0000',
          labour_cost: missing('no_cost_set', 'No cost set'),
          total_unit_cost: missing('no_cost_set', 'No cost set'),
        }),
      })
      return new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    renderReport()
    expect((await screen.findAllByText('No cost set')).length).toBeGreaterThan(0)
    const user = userEvent.setup()
    await user.selectOptions(screen.getByLabelText('Workstation'), STATION)
    expect(globalThis.fetch.mock.calls.some((call) => String(call[0]).includes(`workstation_id=${STATION}`))).toBe(false)
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(await screen.findByText('15.0000')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Export CSV' }).getAttribute('href'))
      .toContain(`workstation_id=${STATION}`)
  })

  it('keeps an end date before the start date off the request', async () => {
    renderReport()
    await screen.findByRole('heading', { name: 'Labour productivity' })
    const callsBefore = globalThis.fetch.mock.calls.length
    const user = userEvent.setup()
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-03-10' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-03-01' } })
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(screen.getByRole('alert')).toHaveTextContent('The end date must be on or after the start date.')
    expect(screen.getByLabelText('To')).toHaveAttribute('aria-invalid', 'true')
    expect(globalThis.fetch.mock.calls.length).toBe(callsBefore)
  })

  it('narrows products to the chosen family before the filter is applied', async () => {
    renderReport()
    await screen.findByRole('option', { name: 'P2 — Product 2' })
    const user = userEvent.setup()
    await user.selectOptions(screen.getByLabelText('Product family'), FAMILY)
    expect(screen.queryByRole('option', { name: 'P2 — Product 2' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'P1 — Product 1' })).toBeInTheDocument()
  })
})