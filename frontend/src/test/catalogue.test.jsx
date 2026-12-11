import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import CatalogueImport from '../pages/CatalogueImport'

function json(status, body, headers = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

const EMPTY = { count: 0, next: null, previous: null, results: [] }

function previewOf(overrides) {
  return {
    file_name: 'synthetic.csv',
    checksum: 'abc',
    created: 1,
    updated: 0,
    unchanged: 0,
    families_created: 0,
    errors: 0,
    warnings: 0,
    committable: true,
    replayed: false,
    samples: {
      new: [{
        row: 2,
        item_number: 'SYN-1',
        description: 'Synthetic one',
        family: null,
        active: true,
        unit_cost: '2.5000',
        selling_price: '4.0000',
      }],
      updates: [],
      unchanged: [],
      new_families: [],
      errors: [],
      warnings: [],
    },
    ...overrides,
  }
}

function renderImport() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <CatalogueImport />
    </QueryClientProvider>,
  )
}

describe('product catalogue import', () => {
  it('previews a file and confirms it with one idempotency key', async () => {
    const keys = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/catalogue/imports/') return json(200, EMPTY)
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/catalogue/import/preview/') {
        expect(options.headers['Content-Type']).toBeUndefined()
        expect(options.body).toBeInstanceOf(FormData)
        return json(200, previewOf())
      }
      if (path === '/api/v1/catalogue/import/commit/') {
        keys.push(options.headers['Idempotency-Key'])
        if (keys.length === 1) throw new TypeError('Failed to fetch')
        return json(201, previewOf({ status: 'completed', id: 'import-1' }))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    expect(screen.getByText(/Choose a \.csv or \.xlsx catalogue file\./)).toBeInTheDocument()
    expect(screen.getByText(/unit_cost/)).toBeInTheDocument()
    expect(screen.getByText(/selling_price/)).toBeInTheDocument()
    const user = userEvent.setup()
    const input = await screen.findByLabelText('Catalogue file')
    const file = new File(['item_number,description\nSYN-1,Synthetic one\n'], 'synthetic.csv', { type: 'text/csv' })
    await user.upload(input, file)
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByTestId('import-counts')).toHaveTextContent('New products')
    expect(screen.getByRole('columnheader', { name: 'Item number' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Description' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Unit cost' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Selling price' })).toBeInTheDocument()
    expect(screen.getByText('New product')).toBeInTheDocument()
    expect(screen.getByText('2.5000')).toBeInTheDocument()
    expect(screen.getByText('4.0000')).toBeInTheDocument()
    expect(screen.getByText('Synthetic one')).toBeInTheDocument()
    expect(screen.getByText('Unassigned')).toBeInTheDocument()
    expect(screen.getByText('Row 2: SYN-1 — Synthetic one')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Import this file' }))
    expect(await screen.findByText('Cannot reach the server. Check the connection and try again.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Import this file' }))
    expect(await screen.findByText('Imported.')).toBeInTheDocument()
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
    expect(keys[0].length).toBeGreaterThanOrEqual(8)
  })

  it('does not offer confirm when the preview has errors', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/catalogue/imports/') return json(200, EMPTY)
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/catalogue/import/preview/') {
        return json(200, previewOf({
          created: 0,
          errors: 1,
          committable: false,
          samples: {
            new: [], updates: [], unchanged: [], new_families: [], warnings: [],
            errors: [{ row: 2, item_number: '', message: 'Item number is required.' }],
          },
        }))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    const user = userEvent.setup()
    await user.upload(
      await screen.findByLabelText('Catalogue file'),
      new File(['item_number,description\n,Missing\n'], 'bad.csv', { type: 'text/csv' }),
    )
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    expect(await screen.findByText('Item number is required.')).toBeInTheDocument()
    expect(screen.getByTestId('import-errors-section')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Import this file' })).toBeDisabled()
  })

  it('lists blocking errors above truncated new-product samples', async () => {
    const manyNew = Array.from({ length: 20 }, (_, index) => ({
      row: index + 2,
      item_number: `SYN-${index}`,
      description: `Synthetic ${index}`,
      family: null,
      active: true,
    }))
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const path = new URL(String(url), 'http://test').pathname
      if (path === '/api/v1/catalogue/imports/') return json(200, EMPTY)
      if (path === '/api/v1/auth/csrf/') return new Response(null, { status: 204 })
      if (path === '/api/v1/catalogue/import/preview/') {
        return json(200, previewOf({
          created: 9079,
          families_created: 231,
          errors: 3,
          committable: false,
          samples: {
            new: manyNew,
            updates: [],
            unchanged: [],
            new_families: [{ code: 'FAM-A', description: 'Family A' }],
            warnings: [],
            errors: [
              {
                row: 120,
                item_number: 'BAD-1',
                description: 'Broken one',
                family: 'FAM-X',
                message: 'Item number must be 1–64 letters, digits, or . _ - /, and must start with a letter or digit.',
              },
              {
                row: 4500,
                item_number: '',
                description: 'No code',
                family: null,
                message: 'Item number is required.',
              },
              {
                row: 9000,
                item_number: 'DUP',
                description: 'Duplicate',
                family: null,
                message: 'This item number appears more than once in the file.',
              },
            ],
          },
        }))
      }
      return json(404, { error: { code: 'not_found', message: 'Not found.' } })
    })
    renderImport()
    const user = userEvent.setup()
    await user.upload(
      await screen.findByLabelText('Catalogue file'),
      new File(['item_number,description\nSYN-0,Zero\n'], 'big.csv', { type: 'text/csv' }),
    )
    await user.click(screen.getByRole('button', { name: 'Preview' }))
    const errorsSection = await screen.findByTestId('import-errors-section')
    expect(screen.getByText('Broken one')).toBeInTheDocument()
    expect(screen.getByText('FAM-X')).toBeInTheDocument()
    expect(screen.getByText('Item number is required.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Errors (3)', pressed: true })).toBeInTheDocument()
    expect(screen.queryByTestId('import-sample-note-new')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'All', pressed: false }))
    const truncatedNote = await screen.findByTestId('import-sample-note-new')
    expect(truncatedNote).toHaveTextContent('Showing 20 of 9079 new products.')
    expect(errorsSection.compareDocumentPosition(truncatedNote) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy()
    expect(screen.getByTestId('import-errors-section')).toBeInTheDocument()
  })
})
