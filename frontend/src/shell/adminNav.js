/** Screens the app already has. React routes use `to`. Django admin uses `href`. */
export const ADMIN_NAV = [
  {
    id: 'master-data',
    label: 'Master data',
    items: [
      { label: 'Site organisation', to: '/admin/setup', icon: 'building' },
      { label: 'Assembly areas', href: '/django-admin/masterdata/assemblycell/', icon: 'grid' },
      { label: 'Departments', href: '/django-admin/masterdata/department/', icon: 'building' },
      { label: 'Operations', href: '/django-admin/masterdata/operation/', icon: 'list' },
      { label: 'Product families', href: '/django-admin/masterdata/productfamily/', icon: 'layers' },
      { label: 'Products', href: '/django-admin/masterdata/product/', icon: 'box' },
      { label: 'Reason codes', href: '/django-admin/masterdata/reasoncode/', icon: 'tag' },
      { label: 'Sites', href: '/django-admin/masterdata/site/', icon: 'pin' },
      { label: 'Workstations', href: '/django-admin/masterdata/station/', icon: 'station' },
    ],
  },
  {
    id: 'catalogue',
    label: 'Product catalogue',
    items: [
      { label: 'Catalogue imports', to: '/admin', icon: 'upload' },
    ],
  },
  {
    id: 'production',
    label: 'Production',
    items: [
      { label: 'Production events', href: '/django-admin/events/productionevent/', icon: 'activity' },
      { label: 'Production jobs', href: '/django-admin/jobs/productionjob/', icon: 'jobs' },
      { label: 'Quality policies', href: '/django-admin/quality/qualitypolicy/', icon: 'shield' },
    ],
  },
  {
    id: 'access',
    label: 'Access',
    items: [
      { label: 'Users', href: '/django-admin/auth/user/', icon: 'users' },
      { label: 'Groups', href: '/django-admin/auth/group/', icon: 'groups' },
    ],
  },
]

export const ADMIN_CRUMBS = [
  { label: 'Administration' },
  { label: 'Product catalogue' },
  { label: 'Catalogue imports' },
]

export const SETUP_CRUMBS = [
  { label: 'Administration' },
  { label: 'Site organisation' },
]

export function adminCrumbs(pathname) {
  if (pathname.startsWith('/admin/setup')) return SETUP_CRUMBS
  return ADMIN_CRUMBS
}

export function filterAdminNav(query) {
  const needle = query.trim().toLowerCase()
  if (!needle) return ADMIN_NAV
  return ADMIN_NAV.map((group) => {
    const groupMatch = group.label.toLowerCase().includes(needle)
    return {
      ...group,
      items: groupMatch
        ? group.items
        : group.items.filter((item) => item.label.toLowerCase().includes(needle)),
    }
  }).filter((group) => group.items.length > 0)
}
