import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../auth/AuthContext'
import Orders from '../pages/Orders'

const ORDER_ID = '11111111-1111-1111-1111-111111111111'
const PRODUCT_ID = '22222222-2222-2222-2222-222222222222'

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function page(results) {
  return { count: results.length, next: null, previous: null, results }
}

const ORDER = {
  id: ORDER_ID,
  order_number: 'ORD-100',
  site: 'site-1',
  product: PRODUCT_ID,
  product_code: 'WIDGET-A100',
  product_name: 'Example widget',
  planned_quantity: 10,
  current_planned_quantity: 12,
  status: 'OPEN',
  source: 'MANUAL',
  external_reference: '',
  due_date: null,
  priority: 0,
  created_at: '2026-12-10T09:00:00Z',
  created_by: 'user-1',
  quantity: {
    original_ordered: 10,
    current_ordered: 12,
    allocated: 8,
    processed: 4,
    final_accepted: 4,
    scrap: 0,
    outstanding: 8,
    cancelled: 0,
  },
}

const JOBS = {
  order: ORDER_ID,
  jobs: [{
    id: 'job-1',
    job_number: 'J-1',
    product: PRODUCT_ID,
    product_code: 'WIDGET-A100',
    operation: 'op-1',
    operation_code: 'OP20',
    station: 'st-1',
    station_code: 'ST-01',
    planned_quantity: 6,
    current_planned_quantity: 8,
    processed_total: 4,
    status: 'SUSPENDED',
  }],
}

describe('production orders screen', () => {
  beforeEach(() => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const parsed = new URL(String(url), 'http://test')
      const path = parsed.pathname
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/auth/me/') {
        return json(200, { id: 1, username: 'supervisor', roles: ['supervisor'] })
      }
      if (path === '/api/v1/orders/') {
        if (options.method === 'POST') {
          return json(201, { ...ORDER, order_number: JSON.parse(options.body).order_number })
        }
        const search = parsed.searchParams.get('search')
        const results = search === 'NONE' ? [] : [ORDER]
        return json(200, page(results))
      }
      if (path === `/api/v1/orders/${ORDER_ID}/`) {
        return json(200, ORDER)
      }
      if (path === `/api/v1/orders/${ORDER_ID}/jobs/`) {
        return json(200, JOBS)
      }
      if (path === `/api/v1/orders/${ORDER_ID}/planned-quantity/`) {
        const body = JSON.parse(options.body)
        return json(201, {
          revision: {
            id: 'rev-1',
            order: ORDER_ID,
            previous_quantity: 12,
            quantity: body.quantity,
            reason: body.reason,
            revised_at: '2026-12-11T10:00:00Z',
            revised_by: 'user-1',
          },
          order: {
            ...ORDER,
            current_planned_quantity: body.quantity,
            quantity: { ...ORDER.quantity, current_ordered: body.quantity, outstanding: 11 },
          },
        })
      }
      if (path === '/api/v1/products/') {
        return json(200, page([{ id: PRODUCT_ID, code: 'WIDGET-A100', name: 'Example widget' }]))
      }
      if (path === '/api/v1/orders/schedule/imports/') {
        return json(200, page([]))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  function renderOrders() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter>
            <Orders />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    )
  }

  it('lists orders with processed and outstanding quantities', async () => {
    renderOrders()
    expect(await screen.findByTestId('orders-table')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Outstanding' })).toBeInTheDocument()
    expect(screen.getByRole('row', { name: /ORD-100/ })).toHaveTextContent('4')
    expect(screen.getByTestId(`outstanding-${ORDER_ID}`)).toHaveTextContent('8')
  })

  it('opens detail with linked jobs and submits a plan revision', async () => {
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    expect(await screen.findByTestId('order-detail-header')).toBeInTheDocument()
    expect(screen.getByTestId('order-outstanding')).toHaveTextContent('8')
    expect(screen.getByTestId('order-jobs-table')).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'ST-01' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Split remaining plan' })).toBeInTheDocument()

    await user.clear(screen.getByTestId('revise-quantity'))
    await user.type(screen.getByTestId('revise-quantity'), '14')
    await user.type(screen.getByTestId('revise-reason'), 'Customer added a release')
    await user.click(screen.getByRole('button', { name: 'Review revision' }))

    const dialog = await screen.findByRole('dialog', { name: 'Confirm plan revision' })
    await user.click(within(dialog).getByTestId('confirm-revision'))

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining(`/api/v1/orders/${ORDER_ID}/planned-quantity/`),
        expect.objectContaining({
          method: 'POST',
          headers: expect.objectContaining({ 'Idempotency-Key': expect.any(String) }),
        }),
      )
    })
    expect(await screen.findByTestId('order-current-planned')).toHaveTextContent('14')
  })

  it('filters the list when search is applied', async () => {
    renderOrders()
    const user = userEvent.setup()
    await user.type(await screen.findByTestId('orders-search'), 'NONE')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByText(/No production orders match/)).toBeInTheDocument()
  })
})