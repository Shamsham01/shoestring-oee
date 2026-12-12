import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ScheduleImport from '../pages/ScheduleImport'

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const EMPTY = { count: 0, next: null, previous: null, results: [] }

function previewOf(overrides) {
  return {
    file_name: 'schedule.csv',
    checksum: 'abc',
    created: 1,
    updated: 0,
    unchanged: 0,
    jobs_created: 1,
    jobs_updated: 0,
    cancelled: 0,
    errors: 0,
    warnings: 0,
    row_count: 1,
    committable: true,
    commit_mode: 'reject_file',
    replayed: false,
    samples: {
      new: [{
        row: 2,
        order_number: 'SYN-ORD-100',
        item_number: 'SYN-WIDGET-100',
        planned_quantity: 40,
        operation: 'OP20',
        workstation: 'ST-01',
        job: 'create',
      }],
      updates: [],
      unchanged: [],
      errors: [],
      warnings: [],
    },
    ...overrides,
  }
}

function renderImport() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <ScheduleImport />
    </QueryClientProvider>,
  )
}

describe('schedule CSV import', () => {
  it('documents the columns and the downloadable template', () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/orders/schedule/imports/') return json(200, EMPTY)
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    expect(screen.getByTestId('schedule-import')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Import schedule CSV' })).toBeInTheDocument()
    const template = screen.getByTestId('schedule-template')
    expect(template).toHaveAttribute('href', '/api/v1/orders/schedule/template/')
    expect(screen.getByText(/order_number/)).toBeInTheDocument()
    expect(screen.getByText(/planned_quantity/)).toBeInTheDocument()
    expect(screen.getByText(/Excel workbooks are not part of this release/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Import this file' })).toBeDisabled()
  })

  it('previews a file and commits it with one idempotency key', async () => {
    const keys = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/orders/schedule/imports/') return json(200, EMPTY)
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/orders/schedule/import/preview/') {
        expect(options.body).toBeInstanceOf(FormData)
        return json(200, previewOf())
      }
      if (path === '/api/v1/orders/schedule/import/commit/') {
        keys.push(options.headers['Idempotency-Key'])
        if (keys.length === 1) throw new TypeError('Failed to fetch')
        return json(201, previewOf({ status: 'completed', id: 'import-1' }))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    const user = userEvent.setup()
    const file = new File(['order_number,item_number,planned_quantity\n'], 'schedule.csv', {
      type: 'text/csv',
    })
    await user.upload(screen.getByLabelText('Schedule file'), file)
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByTestId('schedule-counts')).toHaveTextContent('New orders')
    expect(screen.getByTestId('schedule-preview-table')).toHaveTextContent('SYN-ORD-100')
    expect(screen.getByText('Plan a job')).toBeInTheDocument()
    await user.click(screen.getByTestId('schedule-commit'))
    expect(await screen.findByText('Cannot reach the server. Check the connection and try again.')).toBeInTheDocument()
    await user.click(screen.getByTestId('schedule-commit'))
    expect(await screen.findByText('Imported.')).toBeInTheDocument()
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    expect(keys[0].length).toBeGreaterThanOrEqual(8)
  })

  it('keeps commit disabled when a row has an error', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/orders/schedule/imports/') return json(200, EMPTY)
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/orders/schedule/import/preview/') {
        return json(200, previewOf({
          created: 0,
          jobs_created: 0,
          errors: 1,
          committable: false,
          samples: {
            new: [],
            updates: [],
            unchanged: [],
            warnings: [],
            errors: [{
              row: 2,
              order_number: 'SYN-ORD-100',
              item_number: 'MISSING',
              planned_quantity: 40,
              message: 'Unknown item number MISSING.',
            }],
          },
        }))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    const user = userEvent.setup()
    const file = new File(['order_number,item_number,planned_quantity\n'], 'bad.csv', { type: 'text/csv' })
    await user.upload(screen.getByTestId('schedule-file'), file)
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByText('Unknown item number MISSING.')).toBeInTheDocument()
    expect(screen.getByTestId('schedule-commit')).toBeDisabled()
    expect(screen.getByText(/will not be imported/)).toBeInTheDocument()
  })
})
