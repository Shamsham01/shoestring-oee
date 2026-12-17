import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthProvider } from '../auth/AuthContext'

const OPERATOR = { username: 'op1', display_name: 'Op One', roles: ['operator'] }
const ADMIN = { username: 'admin', display_name: 'Admin', roles: ['operator', 'supervisor', 'administrator', 'reporting'] }

function json(status, body) {
  return new Response(body === null ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function mockBackend({ user = null, loginUser = null } = {}) {
  let current = user
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    switch (url) {
      case '/api/v1/health/':
        return json(200, { status: 'ok', database: 'ok', version: 'test' })
      case '/api/v1/auth/me/':
        return current ? json(200, current) : json(401, { error: { code: 'not_authenticated', message: 'Log in.', details: null } })
      case '/api/v1/auth/csrf/':
        document.cookie = 'csrftoken=t; path=/'
        return new Response(null, { status: 204 })
      case '/api/v1/auth/login/':
        if (loginUser && JSON.parse(options.body).password === 'right') {
          current = loginUser
          return json(200, loginUser)
        }
        return json(401, { error: { code: 'invalid_credentials', message: 'Invalid username or password.', details: null } })
      case '/api/v1/auth/logout/':
        current = null
        return new Response(null, { status: 204 })
      case '/api/v1/system/status/':
        return json(200, { version: 'test', database_vendor: 'postgresql', database_server_version: 170009, debug: false })
      case '/api/v1/catalogue/imports/':
        return json(200, { count: 0, next: null, previous: null, results: [] })
      default:
        return json(404, { error: { code: 'not_found', message: 'Not found.', details: null } })
    }
  })
}

function renderAt(path) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider><App /></AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('App shell', () => {
  it('shows server health on the start page', async () => {
    mockBackend()
    renderAt('/')
    expect(await screen.findByTestId('health')).toHaveTextContent('ok')
  })

  it('redirects anonymous users from protected routes to login', async () => {
    mockBackend()
    renderAt('/operator')
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()
  })

  it('shows an error for wrong credentials and returns to the requested page after login', async () => {
    mockBackend({ loginUser: OPERATOR })
    renderAt('/operator')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Username'), 'op1')
    await user.type(screen.getByLabelText('Password'), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByText('Invalid username or password.')).toBeInTheDocument()

    await user.clear(screen.getByLabelText('Password'))
    await user.type(screen.getByLabelText('Password'), 'right')
    await user.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByRole('link', { name: 'Operator' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByTestId('current-user')).toHaveTextContent('Op One')
    expect(screen.getByTestId('current-user')).toHaveTextContent('Shift operator')
    expect(screen.getByRole('link', { name: 'Operator' })).toHaveAttribute('aria-current', 'page')
  })

  it('logging out returns to the login page and ends the session', async () => {
    const fetchMock = mockBackend({ user: OPERATOR })
    renderAt('/operator')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Log out' }))
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()
    expect(screen.queryByTestId('current-user')).not.toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/logout/', expect.objectContaining({ method: 'POST' }))
  })

  it('blocks areas the role may not open', async () => {
    mockBackend({ user: OPERATOR })
    renderAt('/admin')
    expect(await screen.findByText('Not available for your role')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Administration' })).not.toBeInTheDocument()
  })

  it.each([
    '/dashboard', '/dashboard/departments/dep-1', '/dashboard/zones/zone-1',
    '/dashboard/records', '/reporting/labour',
  ])('blocks the protected route %s for an operator', async (path) => {
    const calls = mockBackend({ user: OPERATOR })
    renderAt(path)
    expect(await screen.findByText('Not available for your role')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Dashboard' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Labour productivity' })).not.toBeInTheDocument()
    expect(calls.mock.calls.some(([url]) => /\/dashboards\/|\/reporting\/labour/.test(url))).toBe(false)
  })

  it('keeps the operator and Andon links but removes the Home dashboard tile', async () => {
    mockBackend({ user: OPERATOR })
    renderAt('/')
    expect(await screen.findByRole('heading', { name: 'Operator' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Andon TV' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Dashboard' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Labour productivity' })).not.toBeInTheDocument()
  })

  it('lets administrators see system status', async () => {
    mockBackend({ user: ADMIN })
    renderAt('/admin')
    expect(await screen.findByTestId('system-status')).toHaveTextContent('postgresql 170009')
  })

  it('renders the dashboard route for permitted roles', async () => {
    mockBackend({ user: ADMIN })
    renderAt('/dashboard')
    expect(await screen.findByRole('heading', { name: 'Live overview' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByTestId('current-user')).toHaveTextContent('Administrator')
  })

  it('shows the administration shell, breadcrumbs, and section search', async () => {
    mockBackend({ user: ADMIN })
    renderAt('/admin')
    expect(await screen.findByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Catalogue imports')
    expect(screen.getByRole('link', { name: 'Catalogue imports' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Site organisation' })).toHaveAttribute('href', '/admin/setup')
    expect(screen.getByRole('link', { name: 'Workstations' })).toHaveAttribute('href', '/django-admin/masterdata/station/')
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Search admin'), 'sites')
    expect(screen.getByRole('link', { name: 'Sites' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Catalogue imports' })).not.toBeInTheDocument()
    await user.clear(screen.getByLabelText('Search admin'))
    await user.type(screen.getByLabelText('Search admin'), 'zzzz')
    expect(screen.getByText('No matching screens.')).toBeInTheDocument()
  })

  it('switches to the dark theme and back', async () => {
    mockBackend({ user: OPERATOR })
    renderAt('/operator')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Dark theme' }))
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
    expect(screen.getByRole('button', { name: 'Light theme' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: 'Light theme' }))
    expect(document.documentElement).not.toHaveAttribute('data-theme')
  })
})
