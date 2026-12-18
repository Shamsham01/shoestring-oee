import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import PullQueue from '../operator/PullQueue'

vi.mock('../api/client', () => ({
  api: { pullQueue: vi.fn(), pullOrder: vi.fn(), scanCellSchedule: vi.fn(), operations: vi.fn() },
  pageRows: (data) => data?.results ?? [],
}))

const cell = { id: 'cell-1', code: 'C1', name: 'Cell 1' }
const first = { id: 'ws1', code: 'WS1', name: 'Entry', step_sequence: 1 }
const second = { id: 'ws2', code: 'WS2', name: 'Assembly', step_sequence: 2 }
const order = {
  id: 'order-id', order_number: 'ORD-1', product_code: 'ITEM-A',
  product_name: 'Item A', planned_quantity: 5, step_processed: 1,
  available_quantity: 4, job_id: null,
}
const packet = (overrides = {}) => ({
  production_cell: cell, station: first, upstream: null, items: [order],
  links: [{ from: first, to: second, available_quantity: 2 }], ...overrides,
})

function mount(props = {}) {
  const query = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onPulled = vi.fn()
  render(
    <QueryClientProvider client={query}>
      <PullQueue stationId={first.id} onPulled={onPulled} {...props} />
    </QueryClientProvider>,
  )
  return { onPulled, user: userEvent.setup() }
}

beforeEach(() => vi.resetAllMocks())

describe('Pull Queue', () => {
  it('shows item details and step without leaking legacy generated references', async () => {
    const oldOrder = 'CELL-deadbeefdeadbeefdead'
    const oldJob = 'P-2-deadbeefdeadbeefdeadbeefdeadbeef'
    api.pullQueue.mockResolvedValue(packet({
      station: second, upstream: first,
      items: [{ ...order, order_number: oldOrder, job_number: oldJob, step_sequence: 2 }],
    }))
    mount({ stationId: second.id })
    const queue = await screen.findByRole('region', { name: 'Pull Queue' })
    expect(within(queue).getByText('ITEM-A · Item A')).toBeVisible()
    expect(within(queue).getByRole('button', { name: 'Work on WIP ITEM-A · Item A' })).toBeVisible()
    expect(within(queue).getByText('Step 2', { exact: true })).toBeVisible()
    expect(queue).not.toHaveTextContent(oldOrder)
    expect(queue).not.toHaveTextContent(oldJob)
  })

  it('keeps a long explicit numeric order reference available', async () => {
    const external = '20261217000000000042'
    api.pullQueue.mockResolvedValue(packet({ items: [{ ...order, order_number: external }] }))
    mount()
    expect(await screen.findByRole('button', { name: `Pull & Start ${external}` })).toBeVisible()
    expect(screen.getByText(`Step 1 · Order ${external}`)).toBeVisible()
  })

  it('starts an entry schedule order with an idempotency key', async () => {
    api.pullQueue.mockResolvedValue(packet())
    api.pullOrder.mockResolvedValue({ job_id: 'job-1', session_id: 'session-1' })
    const { onPulled, user } = mount()
    expect(await screen.findByRole('heading', { name: 'Cell Schedule' })).toBeVisible()
    expect(screen.getByText('5 planned · 1 processed · 4 remaining')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Pull & Start ORD-1' }))
    await waitFor(() => expect(onPulled).toHaveBeenCalledWith('job-1'))
    expect(api.pullOrder).toHaveBeenCalledWith(first.id, order.id, expect.any(String))
  })

  it('pulls upstream WIP without scanning and shows the flow links', async () => {
    api.pullQueue.mockResolvedValue(packet({
      station: second, upstream: first, items: [{ ...order, available_quantity: 2 }],
    }))
    api.pullOrder.mockResolvedValue({ job_id: 'job-2', session_id: 'session-2' })
    const { user } = mount({ stationId: second.id, canSchedule: true })
    expect(await screen.findByRole('heading', { name: 'Available WIP from WS1' })).toBeVisible()
    expect(screen.getByText('2 units ready')).toBeVisible()
    const flow = screen.getByRole('region', { name: 'Cell Flow & WIP' })
    expect(within(flow).getByText('WS1 → WS2')).toBeVisible()
    expect(within(flow).getByText('2 units waiting')).toBeVisible()
    expect(screen.queryByLabelText('Scan to cell schedule')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Work on WIP ORD-1' }))
    await waitFor(() => expect(api.pullOrder).toHaveBeenCalledWith(second.id, order.id, expect.any(String)))
  })

  it('shows and resumes a suspended job even when no upstream WIP is ready', async () => {
    api.pullQueue.mockResolvedValue(packet({
      station: second, upstream: first,
      items: [{ ...order, available_quantity: 0, can_resume: true, job_id: 'job-2' }],
    }))
    api.pullOrder.mockResolvedValue({ job_id: 'job-2', session_id: 'resumed-session' })
    const { onPulled, user } = mount({ stationId: second.id })
    const resume = await screen.findByRole('button', { name: 'Resume ORD-1' })
    expect(screen.getByText('Suspended')).toBeVisible()
    expect(resume).toBeEnabled()
    await user.click(resume)
    await waitFor(() => expect(onPulled).toHaveBeenCalledWith('job-2'))
    expect(api.pullOrder).toHaveBeenCalledWith(second.id, order.id, expect.any(String))
  })

  it('reopens a suspended step for closure without asking for more WIP', async () => {
    api.pullQueue.mockResolvedValue(packet({
      station: second, upstream: first,
      items: [{ ...order, available_quantity: 0, can_reopen_to_close: true }],
    }))
    api.pullOrder.mockResolvedValue({ job_id: 'job-2', session_id: 'session-3' })
    const { onPulled, user } = mount({ stationId: second.id })
    await user.click(await screen.findByRole('button', { name: 'Reopen to close ORD-1' }))
    await waitFor(() => expect(onPulled).toHaveBeenCalledWith('job-2'))
  })

  it('offers a make-up run on the existing order instead of asking for a new job', async () => {
    api.pullQueue.mockResolvedValue(packet({
      items: [{ ...order, status: 'COMPLETED', planned_quantity: 15,
        step_processed: 15, available_quantity: 1, can_make_up: true, job_id: 'existing-job' }],
    }))
    api.pullOrder.mockResolvedValue({ job_id: 'existing-job', session_id: 'make-up-session' })
    const { onPulled, user } = mount()
    expect(await screen.findByText('15 planned · 15 processed · 1 remaining')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Make up shortage ORD-1' }))
    expect(api.pullOrder).toHaveBeenCalledWith(first.id, order.id, expect.any(String))
    await waitFor(() => expect(onPulled).toHaveBeenCalledWith('existing-job'))
  })

  it('lets a supervisor scan into the entry schedule without pulling', async () => {
    api.pullQueue.mockResolvedValue(packet())
    api.operations.mockResolvedValue({ results: [{ id: 'op-1', name: 'Pack' }] })
    api.scanCellSchedule.mockResolvedValue({ id: 'new-order' })
    const { user } = mount({ canSchedule: true, blocked: true })
    const scan = await screen.findByLabelText('Scan to cell schedule')
    await user.type(scan, 'ITEM-B')
    const amount = screen.getByLabelText('Planned quantity')
    await user.clear(amount)
    await user.type(amount, '10')
    await user.selectOptions(await screen.findByLabelText('Operation'), 'op-1')
    await user.click(screen.getByRole('button', { name: 'Add to schedule' }))
    await waitFor(() => expect(api.scanCellSchedule).toHaveBeenCalledWith(cell.id, 'ITEM-B', 10, 'op-1', expect.any(String)))
    expect(screen.getByRole('button', { name: 'Pull & Start ORD-1' })).toBeDisabled()
  })
})
