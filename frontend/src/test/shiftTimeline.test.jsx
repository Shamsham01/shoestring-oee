import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { shiftDate, timelineLanes } from '../components/operator/shiftTimelineModel'
import ShiftTimeline from '../components/operator/ShiftTimeline'
import { api } from '../api/client'

const BODY = {
  date: '2026-06-02',
  calendar_status: 'ok',
  window: { start: '2026-06-02T00:00:00Z', end: '2026-06-03T00:00:00Z' },
  shifts: [{
    id: 's1', name: 'Days', start: '2026-06-02T08:00:00Z', end: '2026-06-02T16:00:00Z',
    totals: { running_seconds: 3600, not_running_planned_seconds: 7200, idle_seconds: 3600 },
  }],
  segments: [
    { state: 'off_shift', start: '2026-06-02T00:00:00Z', end: '2026-06-02T08:00:00Z', local_start: '2026-06-02T01:00:00+01:00' },
    { state: 'idle', start: '2026-06-02T08:00:00Z', end: '2026-06-02T09:00:00Z', local_start: '2026-06-02T09:00:00+01:00' },
    { state: 'running', start: '2026-06-02T09:00:00Z', end: '2026-06-02T10:00:00Z', job: { job_number: 'J1' } },
    { state: 'downtime', start: '2026-06-02T10:00:00Z', end: '2026-06-02T11:00:00Z', reason: { name: 'Jam' }, job: { job_number: 'J1' } },
    { state: 'future', start: '2026-06-02T11:00:00Z', end: '2026-06-02T16:00:00Z' },
  ],
  markers: [{ id: 'm1', type: 'JOB_STARTED', at: '2026-06-02T09:00:00Z', job: { job_number: 'J1' } }],
  gaps: [],
}

describe('shift timeline model', () => {
  it('lays segments out inside each shift in the site zone', () => {
    const [lane] = timelineLanes(BODY)
    expect(lane.startClock).toBe('09:00')
    expect(lane.endClock).toBe('17:00')
    const idle = lane.segments.find((row) => row.state === 'idle')
    expect(idle.left).toBe(0)
    expect(idle.width).toBe(12.5)
    expect(lane.segments.some((row) => row.state === 'off_shift')).toBe(false)
    expect(lane.markers[0].left).toBe(12.5)
    expect(lane.totals.notRunning).toBe(120)
  })

  it('falls back to one lane without a calendar and steps dates', () => {
    const lanes = timelineLanes({ ...BODY, shifts: [], calendar_status: 'missing' })
    expect(lanes).toHaveLength(1)
    expect(shiftDate('2026-03-01', -1)).toBe('2026-02-28')
  })
})

describe('ShiftTimeline', () => {
  it('renders lanes, the events table and day navigation', async () => {
    const spy = vi.spyOn(api, 'workstationTimeline').mockImplementation(async (_ws, day) => ({ ...BODY, date: day || BODY.date }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ShiftTimeline workstationId="ws1" /></QueryClientProvider>)
    expect(await screen.findByTestId('ws-timeline-lane')).toBeInTheDocument()
    expect(screen.getByTestId('ws-timeline-table')).toHaveTextContent('Downtime: Jam')
    expect(screen.getByTestId('ws-timeline-table')).toHaveTextContent('Idle, no job')
    await userEvent.click(screen.getByRole('button', { name: 'Previous day' }))
    expect(await screen.findByText('2026-06-01')).toBeInTheDocument()
    expect(spy).toHaveBeenLastCalledWith('ws1', '2026-06-01', expect.anything())
    spy.mockRestore()
  })
})
