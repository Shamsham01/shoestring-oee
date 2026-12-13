import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as client from '../api/client'
import UnexplainedIdle from '../pages/UnexplainedIdle'

const ROW = {
  id: 'ws1:2026-06-02T08:00:00Z',
  workstation: { id: 'ws1', code: 'ST-Q1', name: 'Bench ST-Q1' },
  date: '2026-06-02', time_zone: 'Europe/London',
  start: '2026-06-02T08:00:00Z', end: '2026-06-02T16:00:00Z',
  local_start: '2026-06-02T09:00:00+01:00', local_end: '2026-06-02T17:00:00+01:00',
  seconds: 28800, minutes: 480, above_threshold: true,
  declared_seconds: 0, unexplained_seconds: 28800, declarations: [],
}

function mount() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter><UnexplainedIdle /></MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('UnexplainedIdle', () => {
  it('lists the queue, filters it, and declares with the same dialog and endpoint', async () => {
    vi.spyOn(client.api, 'stations').mockResolvedValue({ results: [
      { id: 'ws1', code: 'ST-Q1', name: 'Bench ST-Q1' }, { id: 'ws2', code: 'ST-Q2', name: 'Bench ST-Q2' },
    ] })
    vi.spyOn(client.api, 'reasons').mockResolvedValue({ results: [
      { id: 'r1', name: 'Changeover', classification: 'UNPLANNED_DOWNTIME', operator_selectable: false },
    ] })
    const queue = vi.spyOn(client.api, 'unexplainedIdle').mockResolvedValue({
      date_from: '2026-06-02', date_to: '2026-06-02', count: 1,
      unexplained_seconds: 28800, declared_seconds: 0, results: [ROW],
    })
    const post = vi.spyOn(client, 'request').mockResolvedValue({ created: true })
    mount()

    expect(await screen.findByTestId('unexplained-summary')).toHaveTextContent('1 gap, 8 h 00 min unexplained')
    const table = screen.getByTestId('unexplained-table')
    expect(within(table).getByText('Bench ST-Q1 (ST-Q1)')).toBeInTheDocument()
    expect(within(table).getByText('09:00')).toBeInTheDocument()

    await screen.findByRole('option', { name: 'Bench ST-Q2 (ST-Q2)' })
    await userEvent.selectOptions(screen.getByLabelText('Workstation'), 'ws2')
    await userEvent.type(screen.getByLabelText('From'), '2026-06-02')
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await vi.waitFor(() => expect(queue).toHaveBeenLastCalledWith(
      { workstation: 'ws2', date_from: '2026-06-02', date_to: '2026-06-02' }, expect.anything()))

    await userEvent.click(screen.getByRole('button', { name: 'Declare reason' }))
    expect(await screen.findByText('What happened during these 480 min?')).toBeInTheDocument()
    // A supervisor can use reasons that operators cannot.
    await screen.findByRole('option', { name: 'Changeover' })
    await userEvent.selectOptions(screen.getByTestId('gap-reason'), 'r1')
    await userEvent.click(screen.getByRole('button', { name: 'Save reasons' }))
    expect(post).toHaveBeenCalledWith('/production/idle-reason/', expect.objectContaining({
      method: 'POST',
      body: { workstation: 'ws1', parts: [
        { start: '2026-06-02T08:00:00.000Z', end: '2026-06-02T16:00:00.000Z', reason: 'r1' },
      ] },
    }))
    await vi.waitFor(() => expect(queue.mock.calls.length).toBeGreaterThan(2))
  })

  it('says when nothing is left to explain', async () => {
    vi.spyOn(client.api, 'stations').mockResolvedValue({ results: [] })
    vi.spyOn(client.api, 'unexplainedIdle').mockResolvedValue({
      date_from: '2026-06-02', date_to: '2026-06-02', count: 0,
      unexplained_seconds: 0, declared_seconds: 0, results: [],
    })
    mount()
    expect(await screen.findByTestId('unexplained-summary')).toHaveTextContent('Nothing to explain')
    expect(screen.queryByTestId('unexplained-table')).toBeNull()
  })
})
