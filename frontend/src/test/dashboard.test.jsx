import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../auth/AuthContext'
import DashboardRecords from '../pages/DashboardRecords'

const SUPERVISOR = { username: 'sup', display_name: 'Sup Visor', roles: ['supervisor'] }
const REPORTING = { username: 'rep', display_name: 'Report', roles: ['reporting'] }

function json(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function page(results) {
  return { count: results.length, next: null, previous: null, results }
}

describe('recorded interruptions', () => {
  beforeEach(() => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, SUPERVISOR)
      if (parsed.pathname === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (parsed.pathname === '/api/v1/stations/') {
        return json(200, page([{ id: 'st-1', code: 'ST-01', name: 'Bench 1' }]))
      }
      if (parsed.pathname === '/api/v1/reason-codes/') {
        return json(200, page([{ id: 'reason-1', code: 'P-MAT', name: 'Waiting for material' }]))
      }
      if (parsed.pathname === '/api/v1/interruptions/summary/') {
        return json(200, {
          as_of: '2026-12-10T08:00:00.000Z',
          interruption_seconds: 300,
          by_reason: [
            { id: 'reason-1', code: 'P-MAT', name: 'Waiting for material', seconds: 180, count: 1 },
            { id: null, code: '', name: 'Unclassified', seconds: 120, count: 1 },
          ],
          unclassified_count: 1,
          data_quality: { RECORDED: 1, UNCLASSIFIED: 1, ONGOING: 1, ONGOING_UNCLASSIFIED: 0 },
          scheduled_non_production_seconds: 0,
        })
      }
      if (parsed.pathname === '/api/v1/interruptions/') {
        return json(200, page([{
          id: 'pause-1',
          job_number: 'J-100',
          workstation_code: 'ST-01',
          started_at: '2026-12-10T07:00:00.000Z',
          ended_at: '2026-12-10T07:03:00.000Z',
          duration_seconds: 180,
          reason: { name: 'Waiting for material' },
          data_quality: 'RECORDED',
          classification_status: 'UNVERIFIED',
        }]))
      }
      if (parsed.pathname === '/api/v1/jobs/lookup/') {
        return json(404, { error: { code: 'not_found', message: 'Unknown job.', details: null } })
      }
      if (parsed.pathname === '/api/v1/products/') {
        return json(200, page([{ id: 'product-1', code: 'WIDGET', name: 'Widget' }]))
      }
      if (parsed.pathname === '/api/v1/operations/') {
        return json(200, page([{ id: 'operation-1', code: 'OP20', name: 'Assemble' }]))
      }
      if (parsed.pathname === '/api/v1/quality/reasons/') {
        return json(200, page([{ id: 'scrap-1', code: 'DMG', name: 'Damaged component' }]))
      }
      if (parsed.pathname === '/api/v1/quality/policy/') {
        return json(200, {
          current: {
            id: 'policy-1', code: 'EXPLICIT_CONFIRMATION', version: 'FPY_V1',
            effective_at: '1970-01-01T00:00:00Z',
          },
          policies: [{
            id: 'policy-1', code: 'EXPLICIT_CONFIRMATION', version: 'FPY_V1',
            effective_at: '1970-01-01T00:00:00Z',
          }],
        })
      }
      if (parsed.pathname === '/api/v1/learning/review/') {
        return json(200, {
          min_observations: 10,
          standards: [{
            product_code: 'WIDGET', product_name: 'Widget', operation_name: 'Assemble',
            assembly_area: 'Cell 1', staffing_arrangement: 'ONE',
            valid_observations: 12, min_observations: 10, learning_mode: false,
            rolling_cycle_seconds: '11.500', approved_cycle_seconds: '12.000',
            approved_version: 1, proposal_id: 'prop-2',
          }],
          observations: [{
            id: 'obs-1', job_number: 'J-100', product_code: 'WIDGET',
            operation_name: 'Assemble', assembly_area: 'Cell 1',
            staffing_arrangement: 'ONE', completed_quantity: 20, weight: 1,
            productive_seconds: 60, excluded_pause_seconds: 0, excluded_rework_seconds: 0,
            occurred_at: '2026-12-10T08:00:00.000Z', flags: ['outlier_slow'], valid: false,
          }],
        })
      }
      if (parsed.pathname === '/api/v1/learning/proposals/prop-2/approve/') {
        return json(201, {
          version: {
            id: 'ver-2', version_number: 2, cycle_seconds: '11.500',
            effective_from: '2026-12-11T00:00:00.000Z', policy: 'MANUAL',
          },
        })
      }
      if (parsed.pathname === '/api/v1/dashboards/charts/') {
        return json(200, {
          scope: { kind: 'site', id: null, name: 'Site' },
          period: { label: 'Today' },
          trend: [],
          losses: {
            note: 'Downtime by reason is recorded interruption time. It is not an Availability loss.',
            downtime_by_reason: [],
            scrap_by_reason: [],
          },
        })
      }
      if (parsed.pathname === '/api/v1/dashboards/live/') {
        return json(200, { rows: [] })
      }
      if (parsed.pathname === '/api/v1/quality/summary/') {
        return json(200, {
          processed: 10, first_pass_good: 7, rework_required: 2, rework_accepted: 2,
          rework_scrap: 0, first_pass_scrap: 1, scrap: 1, final_accepted: 9,
          unclassified: 0, rework_unresolved: 0, unresolved: 0,
          first_pass_yield: { numerator: 7, denominator: 10 },
          final_yield: { numerator: 9, denominator: 10 },
          scrap_rate: { numerator: 1, denominator: 10 },
          rework_rate: { numerator: 2, denominator: 10 },
          flags: [], quality_definition: 'FPY_V1',
          by_reason: [{
            reason: 'scrap-1', code: 'DMG', name: 'Damaged component',
            category: 'Material', disposition: 'FIRST_PASS_SCRAP', quantity: 1,
          }],
        })
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
  })

  function renderDashboard() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AuthProvider><DashboardRecords /></AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('shows recorded totals and refuses to call them availability losses', async () => {
    renderDashboard()
    expect(await screen.findByTestId('summary-duration')).toHaveTextContent('Total recorded interruption: 5 min 0 s')
    expect(screen.getByTestId('summary-count')).toHaveTextContent('2 interruptions')
    expect(screen.getByTestId('summary-unclassified')).toHaveTextContent('1 without a reason')
    expect(screen.getByTestId('summary-open')).toHaveTextContent('1 still open')
    expect(screen.getAllByRole('cell', { name: 'Waiting for material' }).length).toBeGreaterThan(0)
    expect(screen.getByRole('cell', { name: 'J-100' })).toBeInTheDocument()
    expect(screen.getByText(/counts against availability immediately/)).toBeInTheDocument()
    expect(screen.queryByText(/\bOEE\b/)).not.toBeInTheDocument()
  })

  it('tells a reporting user that a supervisor reviews the records', async () => {
    globalThis.fetch.mockImplementation(async (url) => {
      const parsed = new URL(String(url), 'http://test')
      if (parsed.pathname === '/api/v1/auth/me/') return json(200, REPORTING)
      return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    })
    renderDashboard()
    expect(await screen.findByText(/A supervisor reviews recorded interruptions/)).toBeInTheDocument()
    expect(screen.queryByTestId('summary-duration')).not.toBeInTheDocument()
  })

  it('keeps the previous totals when the job number is unknown', async () => {
    renderDashboard()
    expect(await screen.findByTestId('summary-count')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Job number'), 'NO-SUCH')
    await user.click(screen.getByRole('button', { name: 'Apply filters' }))
    expect(await screen.findByText('Unknown job.')).toBeInTheDocument()
    expect(screen.getByTestId('summary-count')).toHaveTextContent('2 interruptions')
  })

  it('shows the quality figures the summary returns', async () => {
    renderDashboard()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Quality' }))
    expect(await screen.findByTestId('quality-processed')).toHaveTextContent('Processed: 10')
    expect(screen.getByTestId('quality-first-pass')).toHaveTextContent('First-pass accepted: 7')
    expect(screen.getByTestId('quality-final')).toHaveTextContent('Final accepted: 9')
    expect(screen.getByTestId('quality-unresolved')).toHaveTextContent('Unresolved: 0')
    expect(screen.getByTestId('quality-rates')).toHaveTextContent('First-pass yield 7 of 10')
    expect(screen.getByRole('cell', { name: 'Damaged component' })).toBeInTheDocument()
    expect(screen.getByText(/no correction workflow/i)).toBeInTheDocument()
    expect(screen.queryByText(/\bOEE\b/)).not.toBeInTheDocument()
  })

  it('describes automatic activation and keeps recalibration approval manual', async () => {
    renderDashboard()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Target Learning' }))
    expect(await screen.findByText(/activates automatically once there are 10 valid/i)).toBeInTheDocument()
    expect(screen.getByText('12 of 10')).toBeInTheDocument()
    expect(screen.getByText('12.000 s')).toBeInTheDocument()
    expect(screen.queryByText('Learning mode')).not.toBeInTheDocument()
    expect(screen.queryByText(/\bOEE\b/)).not.toBeInTheDocument()
    expect(screen.queryByText(/performance/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Approve recalibration' }))
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/learning/proposals/prop-2/approve/'),
        expect.objectContaining({ method: 'POST' }),
      )
    })
  })

  it('offers a CSV download for the trend filter', async () => {
    renderDashboard()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Trends and losses' }))
    const link = await screen.findByRole('link', { name: 'Download CSV' })
    expect(link.getAttribute('href')).toContain('/api/v1/export/charts/')
    expect(link.getAttribute('href')).toContain('format=csv')
    expect(link.getAttribute('href')).toContain('period=today')
    await user.click(screen.getByRole('radio', { name: 'Last 7 days' }))
    expect(screen.getByRole('link', { name: 'Download CSV' }).getAttribute('href'))
      .toContain('period=last_7_days')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Workstation' }), 'st-1')
    expect(screen.getByRole('link', { name: 'Download CSV' }).getAttribute('href'))
      .toContain('workstation=st-1')
  })
})
