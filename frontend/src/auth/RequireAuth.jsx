import { Alert } from 'react-bootstrap'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from './AuthContext'
import { hasAnyRole } from './roles'
import Loading from '../components/Loading'
import ErrorAlert from '../components/ErrorAlert'

export default function RequireAuth({ roles, children }) {
  const { user, isLoading, error, retry } = useAuth()
  const location = useLocation()

  if (isLoading) return <Loading label="Checking your session" />
  if (error) return <ErrorAlert error={error} onRetry={retry} />
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (roles && !hasAnyRole(user, roles)) {
    return (
      <Alert variant="warning" role="alert">
        <Alert.Heading as="h2" className="h5">Not available for your role</Alert.Heading>
        Your account does not have access to this area. Ask an administrator if you need it.
      </Alert>
    )
  }
  return children
}
