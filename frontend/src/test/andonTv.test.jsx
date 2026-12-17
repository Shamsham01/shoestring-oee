import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import AndonTv from '../pages/AndonTv'
import { AuthProvider } from '../auth/AuthContext'

const SUPERVISOR = { username: 'sup', display_name: 'Sup', roles: ['supervisor'] }

function factor() {
  return { available: true, numerator: 85, denominator: 100, reason: null, reason_label: null }
}

function liveBody() {
  return {
    definition: 'ANDON_LIVE_V1',
    as_of: '2026-06-02T10:00:00.000Z',
    shift: { time_zone: 'UTC' },
    view: {
      layout_mode: 'SUMMARY_AND_GRID',
      theme: 'dark',
      display_options: { show_kiosk_clock: true },
    },
    summary: {
      oee: factor(),
      availability: factor(),
      performance: factor(),
      quality: factor(),
      status: { RUNNING: 1, DOWNTIME: 1, SUSPENDED: 0, IDLE: 0 },
      processed: 10,
      planned: 20,
      unit_of_measure: 'pcs',
      active_stops: 1,
    },
    tiles: [
      {
        workstation: {
          id: 'ws-1', code: 'ST-01', name: 'Cell 1',
          department_name: 'Cut', zone_name: 'Z1',
        },
        status: 'RUNNING',
        oee: factor(),
        availability: factor(),
        performance: factor(),
        quality: factor(),
        job: {
          job_number: 'J-1', product_name: 'Widget', planned: 20, processed: 10,
          unit_of_measure: 'pcs', operation_name: 'Assy',
        },
        run_performance: {
          progress: { done: 10, planned: 20 },
          oee: factor(),
          eta_at_current_pace: { available: true, finish_at: '2026-06-02T12:00:00.000Z' },
          eta_at_standard: { available: true, finish_at: '2026-06-02T11:00:00.000Z' },
        },
      },
      {
        workstation: {
          id: 'ws-2', code: 'ST-02', name: 'Cell 2',
          department_name: 'Cut', zone_name: 'Z1',
        },
        status: 'DOWNTIME',
        oee: factor(),
        availability: factor(),
        performance: factor(),
        quality: factor(),
        downtime: { reason: 'No material', started_at: '2026-06-02T09:58:00.000Z' },
      },
    ],
  }
}

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Andon TV', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async (input) => {
      const url = typeof input === 'string' ? input : input.url
      if (url.includes('/auth/me/')) return json(200, SUPERVISOR)
      if (url.includes('/andon-views/live')) return json(200, liveBody())
      if (url.includes('/andon-views/')) return json(200, [])
      return json(404, { error: { code: 'not_found', message: 'missing' } })
    }))
  })

  function renderPage() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/tv']}>
            <AndonTv />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    )
  }

  it('renders summary ribbon and downtime timer', async () => {
    renderPage()
    await waitFor(() => {
      expect(screen.getByTestId('andon-summary')).toBeInTheDocument()
    })
    expect(screen.getByTestId('andon-grid')).toBeInTheDocument()
    expect(screen.getByTestId('downtime-timer')).toBeInTheDocument()
    expect(screen.getByTestId('andon-view-switcher')).toBeInTheDocument()
  })

  it('paginates whole production cells beside standalone workstations', async () => {
    const body = liveBody()
    body.view.layout_mode = 'FOCUS_CAROUSEL'
    body.view.rotate_seconds = 0
    body.view.display_options.cards_per_page = 1
    const [one, two] = body.tiles
    body.tiles.push({
      ...one, workstation: { ...one.workstation, id: 'solo', name: 'Standalone bench' },
    })
    body.locations = [{
      id: 'line', kind: 'cell', name: 'Packing line', code: 'PK', total_workstations: 2,
      department_name: 'Packing', zone_name: 'Z1', oee: factor(),
      finished_output: { quantity: 4, unit_of_measure: 'pcs' },
      benches: [{ ...one, step_sequence: 1 }, { ...two, step_sequence: 2 }],
    }, { id: 'solo', kind: 'workstation' }]
    fetch.mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.url
      if (url.includes('/auth/me/')) return json(200, SUPERVISOR)
      if (url.includes('/andon-views/live')) return json(200, body)
      return json(200, [])
    })
    renderPage()
    const cell = await screen.findByTestId('andon-cell-line')
    expect(within(cell).getByText('Finished: 4 pcs')).toBeInTheDocument()
    expect(within(cell).getByText(/No material/)).toBeInTheDocument()
    expect(within(cell).getByRole('list', { name: 'Packing line workstations' }))
      .toHaveTextContent(/Step 1.*Cell 1.*Step 2.*Cell 2/)
    expect(screen.queryByText('Standalone bench')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Standalone bench')).toBeInTheDocument()
  })

  it('keeps the operator TV loss ticker to counts and time, even with money in a response', async () => {
    const body = liveBody()
    body.view.display_options.show_loss_ticker = true
    body.summary.costs = { scrap_cost: { available: true, amount: '999.00' } }
    body.loss_ticker = {
      downtime: [{ id: 'd', name: 'No material', value: 8, downtime_cost: '999.00' }],
      scrap_rework: [{ id: 's', name: 'Damaged part', value: 5, scrap_cost: '999.00' }],
    }
    fetch.mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.url
      if (url.includes('/auth/me/')) return json(200, { ...SUPERVISOR, roles: ['operator'] })
      if (url.includes('/andon-views/live')) return json(200, body)
      return json(200, [])
    })
    renderPage()
    const ticker = await screen.findByTestId('andon-loss-ticker')
    expect(ticker).toHaveTextContent('No material: 8 min')
    expect(ticker).toHaveTextContent('Damaged part: 5 pcs')
    expect(screen.getByTestId('andon-summary')).not.toHaveTextContent(/999|cost|£/i)
    expect(ticker).not.toHaveTextContent(/999|cost|£/i)
    expect(screen.queryByTestId('andon-customize')).not.toBeInTheDocument()
  })

  it('opens view builder for supervisors', async () => {
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getByTestId('andon-customize')).toBeInTheDocument())
    await user.click(screen.getByTestId('andon-customize'))
    await user.click(screen.getByTestId('andon-new-view'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByLabelText(/Name/i)).toBeInTheDocument()
  })
})