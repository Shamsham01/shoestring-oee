import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import LocationChat from '../operator/LocationChat'

const WS_A = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const WS_B = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
}

describe('LocationChat', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows Location Chat heading and merges job events with messages', async () => {
    fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        messages: [{
          id: 'm1',
          body: 'Handover note',
          author_name: 'Sam',
          author_role: 'supervisor',
          created_at: '2026-12-11T12:30:00.000Z',
          image_url: null,
        }],
      }),
    })
    render(
      <LocationChat
        workstationId={WS_A}
        jobId="job-1"
        events={[{
          id: 'ev-1',
          event_type: 'QUANTITY_RECORDED',
          occurred_at: '2026-12-11T11:00:00.000Z',
          operator_name: 'Sam',
          quantity: 10,
          quantity_method: 'CUMULATIVE',
          quantity_entered: 10,
        }]}
        eventsLoading={false}
      />,
      { wrapper: wrapper() },
    )
    expect(screen.getByRole('heading', { name: 'Location Chat' })).toBeInTheDocument()
    expect(screen.getByText(/Quantity recorded/i)).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('tab', { name: /Chat/ }))
    await waitFor(() => {
      expect(screen.getByText('Handover note')).toBeInTheDocument()
    })
    expect(screen.queryByText(/Quantity recorded.*Quantity recorded/i)).not.toBeInTheDocument()
  })

  it('clears feed when workstation changes (isolated fetch per station)', async () => {
    fetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ messages: [{ id: 'a1', body: 'Station A only', author_name: 'A', created_at: '2026-12-11T13:00:00.000Z' }] }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ messages: [] }),
      })
    const { rerender } = render(
      <LocationChat workstationId={WS_A} jobId="job-1" events={[]} eventsLoading={false} />,
      { wrapper: wrapper() },
    )
    await userEvent.setup().click(await screen.findByRole('tab', { name: /Chat/ }))
    await waitFor(() => expect(screen.getByText('Station A only')).toBeInTheDocument())
    rerender(
      <LocationChat workstationId={WS_B} jobId="job-1" events={[]} eventsLoading={false} />,
    )
    await waitFor(() => expect(screen.queryByText('Station A only')).not.toBeInTheDocument())
    expect(fetch).toHaveBeenLastCalledWith(
      expect.stringContaining(`/workstations/${WS_B}/chat/`),
      expect.any(Object),
    )
  })

  it('groups consecutive quantity entries within five minutes', () => {
    fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ messages: [] }),
    })
    render(
      <LocationChat
        workstationId={WS_A}
        events={[
          {
            id: 'q1', event_type: 'QUANTITY_RECORDED', quantity_method: 'ADDITIONAL',
            quantity: 1, quantity_entered: 1, operator_name: 'desk-admin',
            occurred_at: '2026-12-12T10:40:00.000Z',
          },
          {
            id: 'q2', event_type: 'QUANTITY_RECORDED', quantity_method: 'ADDITIONAL',
            quantity: 1, quantity_entered: 1, operator_name: 'desk-admin',
            occurred_at: '2026-12-12T10:42:00.000Z',
          },
          {
            id: 'q3', event_type: 'QUANTITY_RECORDED', quantity_method: 'ADDITIONAL',
            quantity: 1, quantity_entered: 1, operator_name: 'desk-admin',
            occurred_at: '2026-12-12T10:44:00.000Z',
          },
        ]}
        eventsLoading={false}
      />,
      { wrapper: wrapper() },
    )
    expect(screen.getByText(/Quantity recorded · \+3 good \(3 entries\) · desk-admin/)).toBeInTheDocument()
    expect(screen.getAllByText(/Quantity recorded/)).toHaveLength(1)
  })
})