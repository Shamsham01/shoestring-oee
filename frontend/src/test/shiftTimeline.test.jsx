import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { categoryOf, legendFor, markerClusters, shiftDate, summarise, timelineLanes } from '../components/operator/shiftTimelineModel'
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
  as_of: '2026-06-02T10:30:00Z',
  segments: [
    { state: 'off_shift', start: '2026-06-02T00:00:00Z', end: '2026-06-02T08:00:00Z', local_start: '2026-06-02T01:00:00+01:00' },
    { state: 'idle', loss: true, start: '2026-06-02T08:00:00Z', end: '2026-06-02T09:00:00Z', local_start: '2026-06-02T09:00:00+01:00' },
    { state: 'running', start: '2026-06-02T09:00:00Z', end: '2026-06-02T10:00:00Z', job: { job_number: 'J1' } },
    { state: 'downtime', start: '2026-06-02T10:00:00Z', end: '2026-06-02T11:00:00Z', reason: { name: 'Jam', classification: 'UNPLANNED_DOWNTIME' }, job: { job_number: 'J1', product: { code: 'P1', name: 'Widget' } } },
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
    expect(timelineLanes(BODY, 'day')[0].endClock).toBe('24:00')
    const idle = lane.segments.find((row) => row.state === 'idle')
    expect(idle.left).toBe(0)
    expect(idle.width).toBe(12.5)
    expect(lane.segments.some((row) => row.state === 'off_shift')).toBe(false)
    expect(lane.markers[0].left).toBe(12.5)
    expect(lane.totals.notRunning).toBe(120)
  })

  it('groups idle time into unexplained, declared and short gaps', () => {
    expect(categoryOf({ state: 'idle', loss: true })).toBe('idle_unexplained')
    expect(categoryOf({ state: 'idle', loss: true, declaration_id: 'd1' })).toBe('idle_declared')
    expect(categoryOf({ state: 'idle', loss: false })).toBe('idle_short')
    expect(categoryOf({ state: 'running' })).toBe('running')
  })

  it('summarises minutes and availability from the segments', () => {
    const [lane] = timelineLanes(BODY)
    expect(lane.summary.running).toBe(60)
    expect(lane.summary.downtime).toBe(60)
    expect(lane.summary.unexplained).toBe(60)
    // 180 planned minutes so far, 120 of them lost.
    expect(lane.summary.availability).toBe(33)
    expect(summarise([]).availability).toBeNull()
  })

  it('puts a now marker and hourly ticks on the lane', () => {
    const [lane] = timelineLanes(BODY)
    expect(lane.now.clock).toBe('11:30')
    expect(lane.now.left).toBeCloseTo(31.25, 1)
    expect(lane.ticks.filter((tick) => tick.major).length).toBeLessThanOrEqual(8)
    expect(lane.ticks.length).toBe(9)
  })

  it('zooms to the whole day with shift bands', () => {
    const [lane] = timelineLanes(BODY, 'day')
    expect(lane.wholeDay).toBe(true)
    expect(lane.bands).toHaveLength(1)
    expect(lane.bands[0].name).toBe('Days')
    expect(lane.bands[0].left).toBeCloseTo(33.33, 1)
    expect(lane.bands[0].width).toBeCloseTo(33.33, 1)
    const legend = legendFor([lane])
    expect(legend.find((row) => row.key === 'downtime_unplanned').minutes).toBe(60)
    expect(legend.find((row) => row.key === 'running').percent).toBe(33)
  })

  it('clusters markers that sit close together', () => {
    const body = { ...BODY, markers: [
      { id: 'a', type: 'JOB_STARTED', at: '2026-06-02T09:00:00Z' },
      { id: 'b', type: 'SCRAP_RECORDED', at: '2026-06-02T09:01:00Z' },
      { id: 'c', type: 'JOB_COMPLETED', at: '2026-06-02T12:00:00Z' },
    ] }
    const [lane] = timelineLanes(body)
    const clusters = markerClusters(lane.markers, 3)
    expect(clusters).toHaveLength(2)
    expect(clusters[0].items).toHaveLength(2)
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
    expect(screen.getByRole('list', { name: 'Legend' })).toHaveTextContent('Unplanned downtime')
    expect(screen.getByText('Availability')).toBeInTheDocument()
    expect(screen.getByTestId('ws-timeline-table')).toHaveTextContent('Downtime: Jam')
    expect(screen.getByTestId('ws-timeline-table')).toHaveTextContent('Idle, no job')
    await userEvent.click(screen.getByRole('button', { name: 'Previous day' }))
    expect(await screen.findByText('2026-06-01')).toBeInTheDocument()
    expect(spy).toHaveBeenLastCalledWith('ws1', '2026-06-01', expect.anything())
    spy.mockRestore()
  })

  it('shows a tooltip on keyboard focus, hides it on Escape and zooms to the whole day', async () => {
    const spy = vi.spyOn(api, 'workstationTimeline').mockResolvedValue(BODY)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ShiftTimeline workstationId="ws1" /></QueryClientProvider>)
    await screen.findByTestId('ws-timeline-lane')
    const jam = screen.getByRole('img', { name: /Downtime: Jam, 11:00 to 12:00, 60 min, job J1/ })
    jam.focus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Job J1 · Widget')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Whole day' }))
    expect(screen.getByRole('list', { name: 'Shift summaries' })).toHaveTextContent('Days')
    spy.mockRestore()
  })

  it('opens the declare dialog from an unexplained gap on the track', async () => {
    const body = { ...BODY, gaps: [{ start: '2026-06-02T08:00:00Z', end: '2026-06-02T09:00:00Z', seconds: 3600, minutes: 60, above_threshold: true, declared_seconds: 0, unexplained_seconds: 3600, declarations: [], local_start: '2026-06-02T09:00:00+01:00' }] }
    vi.spyOn(api, 'workstationTimeline').mockResolvedValue(body)
    vi.spyOn(api, 'reasons').mockResolvedValue({ results: [] })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ShiftTimeline workstationId="ws1" /></QueryClientProvider>)
    await screen.findByTestId('ws-timeline-lane')
    const [onTrack] = screen.getAllByRole('button', { name: /Declare reason/ })
    await userEvent.click(onTrack)
    expect(await screen.findByTestId('gap-dialog')).toBeInTheDocument()
    vi.restoreAllMocks()
  })

  it('explains a calendar conflict instead of claiming there is no calendar', async () => {
    vi.spyOn(api, 'workstationTimeline').mockResolvedValue({ ...BODY, shifts: [], calendar_status: 'conflict' })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><ShiftTimeline workstationId="ws1" /></QueryClientProvider>)
    expect(await screen.findByText(/Two shifts overlap on this day/)).toBeInTheDocument()
    vi.restoreAllMocks()
  })
})
