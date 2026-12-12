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
    allocated: 8,
    processed: 4,
    final_accepted: 3,
    scrap: 1,
    outstanding: 7,
    cancelled: 0,
  },
}

function job(status) {
  return {
    id: 'job-1',
    job_number: 'J-1',
    product: PRODUCT_ID,
    product_code: 'WIDGET-A100',
    operation: 'op-1',
    operation_code: 'OP20',
    station: 'st-1',
    station_code: 'ST-01',
    workstation: 'st-1',
    workstation_code: 'ST-01',
    planned_quantity: 8,
    current_planned_quantity: 8,
    processed_total: 4,
    status,
  }
}

function renderOrders(role) {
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

describe('transfer a suspended job from production orders', () => {
  let role
  let status
  let posts

  beforeEach(() => {
    role = 'supervisor'
    status = 'SUSPENDED'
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
        return json(200, { order: ORDER_ID, jobs: [job(status)] })
      }
      if (path === '/api/v1/orders/schedule/imports/') return json(200, page([]))
      if (path === '/api/v1/stations/') {
        return json(200, page([
          { id: 'st-1', code: 'ST-01', name: 'Bench 1' },
          { id: 'st-2', code: 'ST-02', name: 'Bench 2' },
        ]))
      }
      if (path === '/api/v1/production/start/' && options.method === 'POST') {
        const body = JSON.parse(options.body)
        posts.push({
          body,
          key: options.headers['Idempotency-Key'],
        })
        return json(201, {
          job: { ...job('IN_PROGRESS'), workstation: 'st-2', workstation_code: 'ST-02' },
          session: { id: 'sess-2', station: body.workstation_id, state: 'ACTIVE' },
          events: [],
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  it('resumes a suspended job at the chosen workstation', async () => {
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    await user.click(await screen.findByRole('button', { name: 'Transfer / Resume at workstation' }))
    const dialog = await screen.findByRole('dialog', { name: 'Transfer / Resume at workstation' })
    expect(within(dialog).getByText(/Processed quantity stays/)).toBeInTheDocument()
    expect(within(dialog).queryByRole('option', { name: /ST-01/ })).not.toBeInTheDocument()
    await user.selectOptions(within(dialog).getByLabelText('Workstation'), 'st-2')
    await user.click(within(dialog).getByTestId('confirm-transfer'))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({
      job: 'job-1',
      workstation_id: 'st-2',
      trigger: 'MANUAL',
    })
    expect(posts[0].key).toEqual(expect.any(String))
    expect(posts[0].key.length).toBeGreaterThan(8)
  })

  it('hides transfer when the job is not suspended', async () => {
    status = 'IN_PROGRESS'
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    expect(await screen.findByTestId('order-jobs-table')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Transfer / Resume at workstation' })).not.toBeInTheDocument()
  })

  it('hides transfer from a reporting user', async () => {
    role = 'reporting'
    renderOrders()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    expect(await screen.findByTestId('order-jobs-table')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Transfer / Resume at workstation' })).not.toBeInTheDocument()
  })
})
