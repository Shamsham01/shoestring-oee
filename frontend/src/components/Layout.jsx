import { Button, Container, Nav, Navbar } from 'react-bootstrap'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { AREA_ROLES, hasAnyRole } from '../auth/roles'

const AREAS = [
  { to: '/operator', label: 'Operator', roles: AREA_ROLES.operator },
  { to: '/dashboard', label: 'Dashboard', roles: AREA_ROLES.dashboard },
  { to: '/admin', label: 'Administration', roles: AREA_ROLES.admin },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  async function handleLogout() {
    await logout.mutateAsync().catch(() => {})
    navigate('/login')
  }

  return (
    <>
      <Navbar bg="dark" data-bs-theme="dark" expand="md" className="mb-4">
        <Container>
          <Navbar.Brand as={NavLink} to="/">Shoestring OEE</Navbar.Brand>
          <Navbar.Toggle aria-controls="main-nav" />
          <Navbar.Collapse id="main-nav">
            <Nav className="me-auto">
              {AREAS.filter((area) => hasAnyRole(user, area.roles)).map((area) => (
                <Nav.Link key={area.to} as={NavLink} to={area.to}>{area.label}</Nav.Link>
              ))}
            </Nav>
            {user ? (
              <div className="d-flex align-items-center gap-3">
                <span className="text-light small" data-testid="current-user">
                  {user.display_name} · {user.roles.join(', ') || 'no role'}
                </span>
                <Button variant="outline-light" size="sm" onClick={handleLogout} disabled={logout.isPending}>
                  Log out
                </Button>
              </div>
            ) : (
              <Nav><Nav.Link as={NavLink} to="/login">Log in</Nav.Link></Nav>
            )}
          </Navbar.Collapse>
        </Container>
      </Navbar>
      <Container as="main" className="pb-5">
        <Outlet />
      </Container>
    </>
  )
}
