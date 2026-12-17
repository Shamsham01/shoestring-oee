import { AREA_ROLES } from '../auth/roles'

/** Screens the app already has. React routes use `to`. Django admin uses `href`. */
export const ADMIN_NAV = [
  {
    id: 'master-data',
    label: 'Master data',
    roles: AREA_ROLES.admin,
    items: [
      { label: 'Site organisation', to: '/admin/setup', icon: 'building' },
      { label: 'Sites', to: '/admin/setup#sites', icon: 'pin' },
      { label: 'Departments', to: '/admin/setup#departments', icon: 'building' },
      { label: 'Assembly areas', to: '/admin/setup#areas', icon: 'grid' },
      { label: 'Production cells', to: '/admin/setup#production-cells', icon: 'grid' },
      { label: 'Workstations', to: '/admin/setup#workstations', icon: 'station' },
      { label: 'Supervisors and managers', to: '/admin/ownership', icon: 'users' },
    ],
  },
  {
    id: 'catalogue',
    label: 'Product catalogue',
    roles: AREA_ROLES.admin,
    items: [
      { label: 'Catalogue imports', to: '/admin', icon: 'upload' },
      { label: 'Shift calendar', to: '/admin/calendar', icon: 'calendar' },
    ],
  },
  {
    id: 'production',
    label: 'Production',
    items: [
      { label: 'Production orders', to: '/admin/orders', icon: 'orders', roles: AREA_ROLES.production },
      { label: 'Manning board', to: '/admin/manning', icon: 'users', roles: AREA_ROLES.production },
    ],
  },
  {
    id: 'reporting',
    label: 'Reporting',
    roles: AREA_ROLES.dashboard,
    items: [
      {
        label: 'Labour productivity',
        to: '/reporting/labour',
        icon: 'activity',
        roles: AREA_ROLES.dashboard,
      },
    ],
  },
  {
    id: 'system',
    label: 'System / Advanced',
    roles: AREA_ROLES.admin,
    items: [
      { label: 'Django administration', href: '/django-admin/', icon: 'building' },
      { label: 'Users', href: '/django-admin/auth/user/', icon: 'users' },
      { label: 'Groups', href: '/django-admin/auth/group/', icon: 'groups' },
      { label: 'Operations', href: '/django-admin/masterdata/operation/', icon: 'list' },
      { label: 'Product families', href: '/django-admin/masterdata/productfamily/', icon: 'layers' },
      { label: 'Products', href: '/django-admin/masterdata/product/', icon: 'box' },
      { label: 'Reason codes', href: '/django-admin/masterdata/reasoncode/', icon: 'tag' },
      { label: 'Production events', href: '/django-admin/events/productionevent/', icon: 'activity', roles: AREA_ROLES.admin },
      { label: 'Production jobs', href: '/django-admin/jobs/productionjob/', icon: 'jobs', roles: AREA_ROLES.admin },
      { label: 'Quality policies', href: '/django-admin/quality/qualitypolicy/', icon: 'shield', roles: AREA_ROLES.admin },
    ],
  },
]

const CRUMB_BY_PATH = {
  '/admin': [
    { label: 'Administration' },
    { label: 'Product catalogue' },
    { label: 'Catalogue imports' },
  ],
  '/admin/orders': [
    { label: 'Administration' },
    { label: 'Production' },
    { label: 'Production orders' },
  ],
  '/admin/manning': [
    { label: 'Administration' },
    { label: 'Production' },
    { label: 'Manning board' },
  ],
  '/admin/calendar': [
    { label: 'Administration' },
    { label: 'Product catalogue' },
    { label: 'Shift calendar' },
  ],
  '/admin/ownership': [
    { label: 'Administration' },
    { label: 'Master data' },
    { label: 'Supervisors and managers' },
  ],
  '/reporting/labour': [
    { label: 'Reporting' },
    { label: 'Labour productivity' },
  ],
}

export const SETUP_CRUMBS = [
  { label: 'Administration' },
  { label: 'Site organisation' },
]

export function adminCrumbs(pathname) {
  if (pathname.startsWith('/admin/setup')) return SETUP_CRUMBS
  if (CRUMB_BY_PATH[pathname]) return CRUMB_BY_PATH[pathname]
  if (pathname.startsWith('/admin/orders')) return CRUMB_BY_PATH['/admin/orders']
  if (pathname === '/admin' || pathname.startsWith('/admin/')) {
    return [{ label: 'Administration' }]
  }
  return []
}

export function filterAdminNav(query, { roles = [] } = {}) {
  const seeAll = roles.length === 0
  const allowed = (item) => seeAll || !item.roles || item.roles.some((role) => roles.includes(role))
  const needle = query.trim().toLowerCase()
  const scoped = ADMIN_NAV.map((group) => {
    if (!seeAll && group.roles && !group.roles.some((role) => roles.includes(role))) {
      return { ...group, items: [] }
    }
    return { ...group, items: group.items.filter(allowed) }
  }).filter((group) => group.items.length > 0)
  if (!needle) return scoped
  return scoped.map((group) => {
    const groupMatch = group.label.toLowerCase().includes(needle)
    return {
      ...group,
      items: groupMatch
        ? group.items
        : group.items.filter((item) => item.label.toLowerCase().includes(needle)),
    }
  }).filter((group) => group.items.length > 0)
}
