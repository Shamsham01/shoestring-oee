import { Link, NavLink, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { filterAdminNav } from '../shell/adminNav'
import EmptyState from './EmptyState'
import { SIDE_ICONS } from './icons'

export default function AdminSidebar({ query, open, onNavigate }) {
  const { user } = useAuth()
  const { pathname, hash } = useLocation()
  const groups = filterAdminNav(query, { roles: user?.roles ?? [] })
  const count = groups.reduce((total, group) => total + group.items.length, 0)
  return (
    <nav id="admin-sidebar" className="ss-sidebar" aria-label="Administration" hidden={!open}>
      <p className="visually-hidden" aria-live="polite">
        {query.trim() ? `${count} matching ${count === 1 ? 'screen' : 'screens'}` : ''}
      </p>
      {groups.length === 0 && <EmptyState title="No matching screens." />}
      {groups.map((group) => (
        <div key={group.id} className="ss-side-group">
          <p className="ss-side-label" id={`side-${group.id}`}>{group.label}</p>
          <div role="group" aria-labelledby={`side-${group.id}`}>
            {group.items.map((item) => {
              const Glyph = SIDE_ICONS[item.icon]
              const body = (
                <>
                  {Glyph ? <Glyph /> : null}
                  {item.label}
                </>
              )
              // NavLink matches pathname only; organisation tabs also match the fragment.
              if (item.to?.startsWith('/admin/setup')) {
                return (
                  <Link key={item.label} to={item.to} className="ss-side-link" onClick={onNavigate}
                    aria-current={pathname + hash === item.to ? 'page' : undefined}>
                    {body}
                  </Link>
                )
              }
              if (item.to) {
                return (
                  <NavLink key={item.label} to={item.to} end className="ss-side-link" onClick={onNavigate}>
                    {body}
                  </NavLink>
                )
              }
              return (
                <a key={item.label} className="ss-side-link" href={item.href} onClick={onNavigate}>
                  {body}
                </a>
              )
            })}
          </div>
        </div>
      ))}
      <p className="ss-side-note">
        Manage the full site hierarchy in Site organisation.
      </p>
    </nav>
  )
}
