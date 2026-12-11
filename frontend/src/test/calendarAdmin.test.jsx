import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import CalendarAdmin from '../pages/CalendarAdmin'

const SITE_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const STATION_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
const SHIFT_ID = 'cccccccc-cccc-cccc-cccc-cccccccccccc'

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function list(results) {
  return { results }
}

const SHIFT = {
  id: SHIFT_ID,
  site: SITE_ID,
  name: 'Day shift',
  local_start: '06:00:00',
  local_end: '14:00:00',
  effective_from: '2026-01-01',
  effective_to: null,
  working_days: [1, 2, 3, 4, 5],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const STATION = {
  id: STATION_ID,
  code: 'ST-01',
  name: 'Bench 1',
  site: SITE_ID,
  site_detail: { id: SITE_ID, code: 'MAIN', name: 'Main site' },
  cell: null,
  area: null,
  is_active: true,
}

describe('shift calendar admin screen', () => {
  beforeEach(() => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const parsed = new URL(String(url), 'http://test')
      const path = parsed.pathname
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/stations/') {
        return json(200, {
          count: 1,
          next: null,
          previous: null,
          results: [STATION],
        })
      }
      if (path === '/api/v1/calendar/shifts/') {
        if (options.method === 'POST') {
          const body = JSON.parse(options.body)
          return json(201, { ...SHIFT, ...body, id: SHIFT_ID })
        }
        return json(200, list([SHIFT]))
      }
      if (path === '/api/v1/calendar/assignments/') return json(200, list([]))
      if (path === '/api/v1/calendar/breaks/') return json(200, list([]))
      if (path === '/api/v1/calendar/holidays/') return json(200, list([]))
      if (path === '/api/v1/calendar/exceptions/') return json(200, list([]))
      if (path === '/api/v1/calendar/planned/') {
        return json(200, {
          status: 'ok',
          planned_minutes: 450,
          time_zone: 'Europe/London',
          segments: [{
            kind: 'planned_production',
            start: '2026-01-13T06:00:00Z',
            end: '2026-01-13T14:00:00Z',
            minutes: 450,
            local_start: '2026-01-13T06:00:00+00:00',
            local_end: '2026-01-13T14:00:00+00:00',
            shift: { id: SHIFT_ID, name: 'Day shift' },
          }],
          conflicts: [],
          assignments: [],
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  function renderCalendar() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <CalendarAdmin />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('lists shifts and loads planned time preview', async () => {
    renderCalendar()
    await waitFor(() => {
      expect(screen.getByTestId('calendar-shifts-table')).toBeInTheDocument()
    })
    expect(screen.getByText('Day shift')).toBeInTheDocument()
    expect(screen.getByText('06:00 – 14:00')).toBeInTheDocument()

    await userEvent.click(screen.getByTestId('calendar-tab-preview'))
    await userEvent.selectOptions(screen.getByTestId('calendar-planned-workstation'), STATION_ID)
    await userEvent.click(screen.getByTestId('calendar-planned-run'))

    let result
    await waitFor(() => {
      result = screen.getByTestId('calendar-planned-result')
      expect(result).toBeInTheDocument()
    })
    const segments = within(result).getByTestId('calendar-planned-segments')
    expect(within(segments).getByText('Planned production')).toBeInTheDocument()
    expect(within(result).getByText('ok')).toBeInTheDocument()
  })
})