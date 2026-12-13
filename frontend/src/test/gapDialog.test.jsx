import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import * as client from '../api/client'
import GapDialog from '../components/operator/GapDialog'
import { freeIntervals, promptGap } from '../components/operator/shiftTimelineModel'

const GAP = {
  start: '2026-06-02T10:00:00Z', end: '2026-06-02T11:00:00Z',
  local_start: '2026-06-02T11:00:00+01:00', local_end: '2026-06-02T12:00:00+01:00',
  minutes: 60, seconds: 3600, above_threshold: true, unexplained_seconds: 3600, declarations: [],
}

describe('gap helpers', () => {
  it('finds undeclared parts and the gap that just ended', () => {
    const free = freeIntervals({ ...GAP, declarations: [{ start: '2026-06-02T10:00:00Z', end: '2026-06-02T10:20:00Z' }] })
    expect(free).toHaveLength(1)
    expect(free[0].localStart).toBe('2026-06-02T11:20')
    expect(free[0].ms).toBe(40 * 60000)
    const body = { gaps: [GAP] }
    expect(promptGap(body, Date.parse('2026-06-02T11:01:00Z'))).toBe(GAP)
    expect(promptGap(body, Date.parse('2026-06-02T13:00:00Z'))).toBeNull()
    expect(promptGap({ gaps: [{ ...GAP, above_threshold: false }] }, Date.parse(GAP.end))).toBeNull()
  })
})

describe('GapDialog', () => {
  it('splits the gap across two reasons and posts both parts', async () => {
    vi.spyOn(client.api, 'reasons').mockResolvedValue({ results: [
      { id: 'r1', name: 'Changeover', classification: 'UNPLANNED_DOWNTIME', operator_selectable: true },
      { id: 'r2', name: 'No material', classification: 'UNPLANNED_DOWNTIME', operator_selectable: true },
    ] })
    const post = vi.spyOn(client, 'request').mockResolvedValue({ created: true })
    const onClose = vi.fn()
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={queryClient}>
      <GapDialog gap={GAP} workstationId="ws1" onClose={onClose} />
    </QueryClientProvider>)
    expect(screen.getByText('What happened in the last 60 min?')).toBeInTheDocument()
    await screen.findByRole('option', { name: 'Changeover' })
    await userEvent.click(screen.getByRole('button', { name: 'Split time' }))
    const selects = screen.getAllByTestId('gap-reason')
    await userEvent.selectOptions(selects[0], 'r1')
    await userEvent.selectOptions(selects[1], 'r2')
    await userEvent.click(screen.getByRole('button', { name: 'Save reasons' }))
    expect(post).toHaveBeenCalledWith('/production/idle-reason/', expect.objectContaining({
      method: 'POST',
      body: { workstation: 'ws1', parts: [
        { start: '2026-06-02T10:00:00.000Z', end: '2026-06-02T10:30:00.000Z', reason: 'r1' },
        { start: '2026-06-02T10:30:00.000Z', end: '2026-06-02T11:00:00.000Z', reason: 'r2' },
      ] },
    }))
    expect(onClose).toHaveBeenCalled()
  })
})
