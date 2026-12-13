import { useEffect } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { AREA_ROLES, ROLES, adminEntryPath, hasAnyRole } from '../auth/roles'
import { initials, primaryRole, roleLabels } from '../shell/user'
import { IconAdmin, IconDashboard, IconMenu, IconOperator, IconSearch, IconTv } from './icons'
import NotificationBell from './NotificationBell'
import ThemeToggle from './ThemeToggle'
import Wordmark from './Wordmark'

const AREAS = [
  { to: '/operator', label: 'Operator', roles: AREA_ROLES.operator, icon: IconOperator },
  { to: '/dashboard', label: 'Dashboard', roles: AREA_ROLES.dashboard, icon: IconDashboard },
  { to: '/tv', label: 'Andon TV', roles: AREA_ROLES.andon, icon: IconTv },
  {
    to: '/admin', label: 'Administration',
    roles: [...AREA_ROLES.admin, ...AREA_ROLES.production, ROLES.REPORTING], icon: IconAdmin,
  },
]

function adminTarget(user) {
  return adminEntryPath(user)
}

export default function AppHeader({
  showSearch = false, search = '', onSearch, onToggleSections, sectionsOpen = false,
}) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    if (!showSearch) return undefined
    function onKey(event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        document.getElementById('admin-search')?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [showSearch])

  async function handleLogout() {
    await logout.mutateAsync().catch(() => {})
    navigate('/login')
  }

  const roles = roleLabels(user?.roles)
  return (
    <header className="ss-header">
      <div className="ss-header-lead">
        {onToggleSections && (
          <button
            type="button"
            className="ss-icon-btn"
            aria-expanded={sectionsOpen}
            aria-controls="admin-sidebar"
            onClick={onToggleSections}
          >
            <IconMenu />
            <span className="visually-hidden">{sectionsOpen ? 'Hide sections' : 'Show sections'}</span>
          </button>
        )}
        <Wordmark />
      </div>
      <nav className="ss-nav" aria-label="Primary">
        {AREAS.filter((area) => hasAnyRole(user, area.roles)).map((area) => {
          const Glyph = area.icon
          const to = area.to === '/admin' ? adminTarget(user) : area.to
          return (
            <NavLink key={area.to} to={to} className="ss-nav-link" end={area.to === '/admin'}>
              <Glyph />
              {area.label}
            </NavLink>
          )
        })}
      </nav>
      {showSearch && (
        <form className="ss-search" role="search" onSubmit={(event) => event.preventDefault()}>
          <IconSearch />
          <label className="visually-hidden" htmlFor="admin-search">Search admin</label>
          <input
            id="admin-search"
            type="search"
            placeholder="Search admin"
            autoComplete="off"
            aria-keyshortcuts="Control+K"
            value={search}
            onChange={(event) => onSearch(event.target.value)}
          />
          <kbd className="ss-kbd">Ctrl K</kbd>
        </form>
      )}
      <div className="ss-header-user">
        {user ? (
          <>
            <span className="ss-user" data-testid="current-user">
              <span className="ss-user-text">
                <span className="ss-user-name">{user.display_name}</span>
                <span className="ss-user-role">{primaryRole(user.roles)}</span>
              </span>
              <span className="ss-avatar" aria-hidden="true">{initials(user.display_name)}</span>
              {roles.length > 1 && (
                <span className="visually-hidden">All roles: {roles.join(', ')}</span>
              )}
            </span>
            <NotificationBell />
            <ThemeToggle />
            <button type="button" className="ss-logout" onClick={handleLogout} disabled={logout.isPending}>
              Log out
            </button>
          </>
        ) : (
          <NavLink to="/login" className="ss-nav-link">Log in</NavLink>
        )}
      </div>
    </header>
  )
}
