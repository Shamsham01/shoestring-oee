import { useEffect, useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { AREA_ROLES, hasAnyRole } from '../auth/roles'
import { adminCrumbs } from '../shell/adminNav'
import { useMatchMedia } from '../shell/media'
import AdminSidebar from './AdminSidebar'
import AppHeader from './AppHeader'
import Breadcrumbs from './Breadcrumbs'
import Wordmark from './Wordmark'

export default function Layout() {
  const { pathname } = useLocation()
  const { user } = useAuth()
  const wide = useMatchMedia('(min-width: 1100px)')
  const [sectionsOpen, setSectionsOpen] = useState(true)
  const [navQuery, setNavQuery] = useState('')
  const onAdminPath = pathname === '/admin' || pathname.startsWith('/admin/')
  const onReportingPath = pathname === '/reporting' || pathname.startsWith('/reporting/')
  const adminArea = (
    (onAdminPath && (hasAnyRole(user, AREA_ROLES.admin) || hasAnyRole(user, AREA_ROLES.production)))
    || (onReportingPath && hasAnyRole(user, AREA_ROLES.dashboard))
  )

  useEffect(() => {
    setSectionsOpen(wide)
  }, [wide])

  useEffect(() => {
    if (!navQuery) return undefined
    setSectionsOpen(true)
    return undefined
  }, [navQuery])

  useEffect(() => {
    if (wide || !sectionsOpen) return undefined
    function onKey(event) {
      if (event.key === 'Escape') setSectionsOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [wide, sectionsOpen])

  if (pathname === '/login') {
    return (
      <div className="ss-login-shell">
        <a className="ss-skip" href="#main">Skip to content</a>
        <Wordmark />
        <main id="main" className="ss-login-main">
          <Outlet />
        </main>
      </div>
    )
  }

  function closeIfNarrow() {
    if (!wide) setSectionsOpen(false)
  }

  return (
    <div className="ss-app">
      <a className="ss-skip" href="#main">Skip to content</a>
      <AppHeader
        showSearch={adminArea}
        search={navQuery}
        onSearch={setNavQuery}
        onToggleSections={adminArea ? () => setSectionsOpen((open) => !open) : null}
        sectionsOpen={sectionsOpen}
      />
      <div className="ss-body">
        {adminArea && !wide && sectionsOpen && (
          <button type="button" className="ss-backdrop" aria-label="Hide sections" onClick={() => setSectionsOpen(false)} />
        )}
        {adminArea && (
          <AdminSidebar query={navQuery} open={sectionsOpen} onNavigate={closeIfNarrow} />
        )}
        <main id="main" className="ss-main">
          {adminArea && <Breadcrumbs items={adminCrumbs(pathname)} />}
          <Outlet />
        </main>
      </div>
    </div>
  )
}
