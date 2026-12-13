import { Card, Col, Row } from 'react-bootstrap'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { AREA_ROLES, ROLES, hasAnyRole } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import NeedsAttention from '../home/NeedsAttention'
import PerformanceHome from '../home/PerformanceHome'

const AREAS = [
  { to: '/operator', title: 'Operator', roles: AREA_ROLES.operator,
    text: 'Start, pause and complete jobs and record quantities at a workstation.' },
  { to: '/dashboard', title: 'Dashboard', roles: AREA_ROLES.dashboard,
    text: 'Live site, department, zone and workstation overview, with a one-click jump to a workstation.' },
  { to: '/admin', title: 'Administration', roles: AREA_ROLES.admin,
    text: 'Master data, users, standards and system status.' },
]

function HealthBadge() {
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => api.health(signal), refetchInterval: 30_000 })
  if (health.isPending) return <Loading label="Checking server" />
  if (health.error) return <ErrorAlert error={health.error} onRetry={health.refetch} title="Server unreachable" />
  const ok = health.data.status === 'ok'
  return (
    <p className="ss-health-bar" data-testid="health">
      Server <StatusBadge tone={ok ? 'good' : 'error'}>{health.data.status}</StatusBadge>
      {' · '}
      database <StatusBadge tone={health.data.database === 'ok' ? 'good' : 'error'}>{health.data.database}</StatusBadge>
      {' · '}
      <span className="text-secondary">v{health.data.version}</span>
    </p>
  )
}

export default function Home() {
  const { user } = useAuth()
  if (hasAnyRole(user, [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR])) {
    return (
      <div className="screen-fit home-shell" data-testid="screen-fit">
        <NeedsAttention />
        <PerformanceHome />
        <HealthBadge />
      </div>
    )
  }
  return (
    <div className="screen-fit home-shell" data-testid="screen-fit">
      <h1 className="h3 mb-3">Shoestring OEE</h1>
      <HealthBadge />
      {!user && <p>Please <Link to="/login">log in</Link> to continue.</p>}
      <Row xs={1} md={3} className="g-3">
        {AREAS.filter((area) => hasAnyRole(user, area.roles)).map((area) => (
          <Col key={area.to}>
            <Card className="h-100">
              <Card.Body>
                <Card.Title as="h2" className="h5"><Link to={area.to}>{area.title}</Link></Card.Title>
                <Card.Text>{area.text}</Card.Text>
              </Card.Body>
            </Card>
          </Col>
        ))}
      </Row>
    </div>
  )
}
