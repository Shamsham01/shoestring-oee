import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as client from '../api/client'
import NeedsAttention from '../home/NeedsAttention'

function mount() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter><NeedsAttention /></MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('NeedsAttention', () => {
  it('shows the count, total minutes, the top gaps and a link to the queue', async () => {
    vi.spyOn(client.api, 'notificationAttention').mockResolvedValue({
      count: 2, unexplained_seconds: 4500,
      results: [
        { id: 'a', link: '/interruptions/unexplained?gap=x', workstation_name: 'Bench 1', unexplained_seconds: 3600, escalated: true },
        { id: 'b', link: '/interruptions/unexplained?gap=y', workstation_name: 'Bench 2', unexplained_seconds: 900, escalated: false },
      ],
    })
    mount()
    expect(await screen.findByTestId('needs-attention-summary')).toHaveTextContent('2 unexplained gaps, 1 h 15 min in total.')
    expect(screen.getByRole('link', { name: 'Bench 1' })).toHaveAttribute('href', '/interruptions/unexplained?gap=x')
    expect(screen.getByText('Escalated')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the unexplained idle queue' }))
      .toHaveAttribute('href', '/interruptions/unexplained')
  })

  it('is not rendered at all when nothing needs attention', async () => {
    vi.spyOn(client.api, 'notificationAttention').mockResolvedValue({ count: 0, unexplained_seconds: 0, results: [] })
    mount()
    await waitFor(() => expect(client.api.notificationAttention).toHaveBeenCalled())
    expect(screen.queryByTestId('needs-attention')).not.toBeInTheDocument()
    expect(screen.queryByText('No unexplained idle time in your areas.')).not.toBeInTheDocument()
  })
})
