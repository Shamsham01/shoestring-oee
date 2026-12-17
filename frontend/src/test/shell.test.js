import { describe, expect, it } from 'vitest'
import { filterAdminNav } from '../shell/adminNav'
import { initials, primaryRole, roleLabels } from '../shell/user'

describe('administration navigation', () => {
  it('keeps every section when the search is empty', () => {
    expect(filterAdminNav('').map((group) => group.label)).toEqual([
      'Master data', 'Product catalogue', 'Production', 'Reporting', 'Access',
    ])
  })

  it('matches a screen or its section', () => {
    expect(filterAdminNav('calendar').flatMap((group) => group.items.map((item) => item.label)))
      .toEqual(['Shift calendar'])
    expect(filterAdminNav('orders').flatMap((group) => group.items.map((item) => item.label)))
      .toEqual(['Production orders'])
    expect(filterAdminNav('jobs').flatMap((group) => group.items.map((item) => item.label)))
      .toEqual(['Production jobs'])
    expect(filterAdminNav('ACCESS').flatMap((group) => group.items.map((item) => item.label)))
      .toEqual(['Users', 'Groups'])
    expect(filterAdminNav('labour').flatMap((group) => group.items.map((item) => item.label)))
      .toEqual(['Labour productivity'])
    expect(filterAdminNav('no-such-screen')).toEqual([])
  })

  it('shows labour productivity to reporting readers and keeps master data for administrators', () => {
    const labels = (roles) => filterAdminNav('', { roles }).flatMap(
      (group) => group.items.filter((item) => item.to !== '/admin/manning').map((item) => item.label),
    )
    expect(labels(['reporting'])).toEqual(['Labour productivity'])
    expect(labels(['operator'])).toEqual(['Labour productivity'])
    expect(labels(['supervisor'])).toEqual(['Production orders', 'Labour productivity'])
    expect(labels(['administrator'])).toContain('Labour productivity')
    expect(labels(['administrator'])).toContain('Sites')
  })
})

describe('signed-in user labels', () => {
  it('shows the highest role and initials from the display name', () => {
    const roles = ['operator', 'administrator', 'supervisor']
    expect(primaryRole(roles)).toBe('Administrator')
    expect(roleLabels(roles)).toEqual(['Administrator', 'Supervisor', 'Shift operator'])
    expect(primaryRole([])).toBe('no role')
    expect(initials('Operator A')).toBe('OA')
    expect(initials('Admin')).toBe('AD')
  })
})