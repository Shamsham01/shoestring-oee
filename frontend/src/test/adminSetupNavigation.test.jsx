import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import AdminSidebar from '../components/AdminSidebar'

vi.mock('../auth/AuthContext', () => ({
  useAuth: () => ({ user: { roles: ['administrator'] } }),
}))

const destinations = [
  ['Sites', '#sites'],
  ['Departments', '#departments'],
  ['Assembly areas', '#areas'],
  ['Production cells', '#production-cells'],
  ['Workstations', '#workstations'],
]

function CurrentLocation() {
  const { pathname, hash } = useLocation()
  return <output>{pathname}{hash}</output>
}

describe('site organisation navigation', () => {
  it('uses one app screen and selects its exact section on navigation', async () => {
    render(
      <MemoryRouter initialEntries={['/admin/setup#production-cells']}>
        <AdminSidebar query="" open />
        <CurrentLocation />
      </MemoryRouter>,
    )

    const master = within(screen.getByRole('group', { name: 'Master data' }))
    for (const [label, hash] of destinations) {
      const link = master.getByRole('link', { name: label })
      expect(link).toHaveAttribute('href', `/admin/setup${hash}`)
      if (label === 'Production cells') expect(link).toHaveAttribute('aria-current', 'page')
      else expect(link).not.toHaveAttribute('aria-current')
    }

    await userEvent.setup().click(master.getByRole('link', { name: 'Workstations' }))
    expect(screen.getByText('/admin/setup#workstations')).toBeVisible()
    expect(master.getByRole('link', { name: 'Workstations' })).toHaveAttribute('aria-current', 'page')
    expect(master.getByRole('link', { name: 'Production cells' })).not.toHaveAttribute('aria-current')
  })

  it('keeps low-level Django tools in System / Advanced', () => {
    render(<MemoryRouter><AdminSidebar query="" open /></MemoryRouter>)
    const advanced = within(screen.getByRole('group', { name: 'System / Advanced' }))
    expect(advanced.getByRole('link', { name: 'Django administration' })).toHaveAttribute(
      'href', '/django-admin/',
    )
    expect(advanced.getByRole('link', { name: 'Production events' })).toHaveAttribute(
      'href', '/django-admin/events/productionevent/',
    )
    expect(advanced.queryByRole('link', { name: 'Workstations' })).not.toBeInTheDocument()
  })
})
