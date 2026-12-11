import { NavLink } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { filterAdminNav } from '../shell/adminNav'
import EmptyState from './EmptyState'
import { SIDE_ICONS } from './icons'

export default function AdminSidebar({ query, open, onNavigate }) {
  const { user } = useAuth()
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
        Site organisation is managed on this app. Other master data still opens in <a href="/django-admin/">Django admin</a>.
      </p>
    </nav>
  )
}
