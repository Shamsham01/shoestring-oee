import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as client from '../api/client'
import NotificationBell, { NOTIFICATION_POLL_MS } from '../components/NotificationBell'

const GAP = {
  id: 'n1', kind: 'idle_gap', title: 'Bench 1: 42 min unexplained idle',
  body: 'Planned time with no job open from 08:00 to 08:42.',
  link: '/interruptions/unexplained?scope=all&workstation=ws1&date=2026-06-02&gap=2026-06-02T08:00:00Z',
  escalated: false, created_at: '2026-06-02T08:43:00Z', read_at: null, resolved_at: null,
}
const OLD = { ...GAP, id: 'n2', title: 'Bench 2: 10 min unexplained idle', read_at: '2026-06-01T09:00:00Z', escalated: true }

function Where() {
  const location = useLocation()
  return <p data-testid="where">{location.pathname + location.search}</p>
}

function mount() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <NotificationBell />
        <Routes><Route path="*" element={<Where />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('NotificationBell', () => {
  it('shows the unread badge, lists alerts, and opens the gap from one', async () => {
    vi.spyOn(client.api, 'notifications').mockResolvedValue({ unread_count: 1, results: [GAP, OLD] })
    const read = vi.spyOn(client.api, 'readNotification').mockResolvedValue({ ...GAP, read_at: 'x' })
    mount()
    expect(await screen.findByTestId('notification-badge')).toHaveTextContent('1')
    await userEvent.click(screen.getByTestId('notification-bell'))
    const list = screen.getByTestId('notification-list')
    expect(within(list).getByText('Bench 1: 42 min unexplained idle')).toBeInTheDocument()
    expect(within(list).getByText(/Escalated/)).toBeInTheDocument()
    await userEvent.click(within(list).getByText('Bench 1: 42 min unexplained idle'))
    expect(read).toHaveBeenCalledWith('n1')
    expect(screen.getByTestId('where')).toHaveTextContent('gap=2026-06-02T08:00:00Z')
    expect(screen.queryByTestId('notification-list')).not.toBeInTheDocument()
  })

  it('marks all read and hides the badge when nothing is unread', async () => {
    const list = vi.spyOn(client.api, 'notifications')
      .mockResolvedValueOnce({ unread_count: 2, results: [GAP, { ...GAP, id: 'n3' }] })
      .mockResolvedValue({ unread_count: 0, results: [{ ...GAP, read_at: 'x' }] })
    const all = vi.spyOn(client.api, 'readAllNotifications').mockResolvedValue({ marked: 2 })
    mount()
    expect(await screen.findByTestId('notification-badge')).toHaveTextContent('2')
    await userEvent.click(screen.getByTestId('notification-bell'))
    await userEvent.click(screen.getByRole('button', { name: 'Mark all read' }))
    expect(all).toHaveBeenCalled()
    await vi.waitFor(() => expect(screen.queryByTestId('notification-badge')).not.toBeInTheDocument())
    expect(list).toHaveBeenCalledTimes(2)
  })

  it('polls about once a minute', () => {
    expect(NOTIFICATION_POLL_MS).toBe(60_000)
  })
})
