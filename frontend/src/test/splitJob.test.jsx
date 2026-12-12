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
  current_planned_quantity: 10,
  status: 'OPEN',
  source: 'MANUAL',
  external_reference: '',
  due_date: null,
  priority: 0,
  created_at: '2026-12-10T09:00:00Z',
  created_by: 'user-1',
  quantity: {
    original_ordered: 10,
    current_ordered: 10,
    allocated: 10,
    processed: 4,
    final_accepted: 3,
    scrap: 1,
    outstanding: 6,
    cancelled: 0,
  },
}

function job(status, processed = 4, planned = 10) {
  return {
    id: 'job-1',
    job_number: 'J-1',
    product: PRODUCT_ID,
    product_code: 'WIDGET-A100',
    product_unit_of_measure: 'pcs',
    operation: 'op-1',
    operation_code: 'OP20',
    station: 'st-1',
    station_code: 'ST-01',
    workstation: 'st-1',
    workstation_code: 'ST-01',
    planned_quantity: planned,
    current_planned_quantity: planned,
    processed_total: processed,
    status,
  }
}

function renderOrders() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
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

describe('split remaining plan from production orders', () => {
  let role
  let status
  let processed
  let planned
  let posts

  beforeEach(() => {
    role = 'supervisor'
    status = 'SUSPENDED'
    processed = 4
    planned = 10
    posts = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const parsed = new URL(String(url), 'http://test')
      const path = parsed.pathname
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/auth/me/') {
        return json(200, { id: 1, username: role, roles: [role] })
      }
      if (path === '/api/v1/orders/') return json(200, page([ORDER]))
      if (path === `/api/v1/orders/${ORDER_ID}/`) return json(200, ORDER)
      if (path === `/api/v1/orders/${ORDER_ID}/jobs/`) {
        return json(200, { order: ORDER_ID, jobs: [job(status, processed, planned)] })
      }
      if (path === '/api/v1/orders/schedule/imports/') return json(200, page([]))
      if (path === '/api/v1/stations/') {
        return json(200, page([
          { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
          { id: 'st-2', code: 'ST-02', name: 'Bench 2' },
        ]))
      }
      if (path === '/api/v1/jobs/job-1/split/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({ body, key: options.headers['Idempotency-Key'] })
        const sourcePlan = planned - body.split_quantity
        return json(201, {
          source_job: { ...job(status, processed, sourcePlan), current_planned_quantity: sourcePlan },
          job: {
            ...job('NOT_STARTED', 0, body.split_quantity),
            id: 'job-2',
            job_number: 'J-1-S2',
            station: body.target_workstation_id || 'st-1',
          },
          revision: {
            reason: body.reason,
            quantity: sourcePlan,
            split_quantity: body.split_quantity,
          },
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  it('splits the remaining plan onto a new job at the chosen workstation', async () => {
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    await user.click(await screen.findByRole('button', { name: 'Split remaining plan' }))
    const dialog = await screen.findByRole('dialog', { name: 'Split remaining plan' })
    expect(within(dialog).getByTestId('split-remaining')).toHaveTextContent('6 pcs')
    expect(within(dialog).getByTestId('split-quantity')).toHaveValue(6)
    expect(within(dialog).getByTestId('split-preview')).toHaveTextContent('J-1 plan becomes 4 pcs')
    expect(within(dialog).getByTestId('split-preview')).toHaveTextContent('New job plan 6 pcs')
    await user.clear(within(dialog).getByTestId('split-quantity'))
    await user.type(within(dialog).getByTestId('split-quantity'), '2')
    expect(within(dialog).getByTestId('split-preview')).toHaveTextContent('J-1 plan becomes 8 pcs')
    expect(within(dialog).getByTestId('split-preview')).toHaveTextContent('New job plan 2 pcs')
    await user.selectOptions(within(dialog).getByLabelText('Workstation for the new job'), 'st-2')
    await user.type(within(dialog).getByLabelText('Reason'), 'Finish the rest at bench 2')
    await user.click(within(dialog).getByTestId('review-split'))
    expect(await screen.findByRole('dialog', { name: 'Confirm split' })).toHaveTextContent(
      'J-1 plan becomes 8 pcs',
    )
    expect(screen.getByRole('dialog', { name: 'Confirm split' })).toHaveTextContent(
      'planned for 2 pcs',
    )
    await user.click(screen.getByTestId('confirm-split'))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({
      reason: 'Finish the rest at bench 2',
      split_quantity: 2,
      target_workstation_id: 'st-2',
    })
    expect(posts[0].key).toEqual(expect.any(String))
    expect(posts[0].key.length).toBeGreaterThan(8)
  })

  it('hides split when nothing remains or the job is completed', async () => {
    processed = 10
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    expect(await screen.findByTestId('order-jobs-table')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Split remaining plan' })).not.toBeInTheDocument()
  })

  it('hides split from a reporting user', async () => {
    role = 'reporting'
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    expect(await screen.findByTestId('order-jobs-table')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Split remaining plan' })).not.toBeInTheDocument()
  })

  it('offers a partial split for a job that has not started', async () => {
    status = 'NOT_STARTED'
    processed = 0
    planned = 10
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    await user.click(await screen.findByRole('button', { name: 'Split remaining plan' }))
    const dialog = await screen.findByRole('dialog', { name: 'Split remaining plan' })
    expect(within(dialog).getByTestId('split-quantity')).toHaveValue(9)
    expect(within(dialog).getByTestId('split-preview')).toHaveTextContent('J-1 plan becomes 1 pcs')
  })
})
