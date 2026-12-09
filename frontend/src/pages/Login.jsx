import { useEffect, useState } from 'react'
import { Alert, Button, Card, Form } from 'react-bootstrap'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'

export default function Login() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [signedIn, setSignedIn] = useState(false)
  const destination = location.state?.from ?? '/'

  // Session updates reach components asynchronously, so navigate only once the
  // rendered auth state holds the user; otherwise RequireAuth would bounce back here.
  useEffect(() => {
    if (signedIn && user) navigate(destination, { replace: true })
  }, [signedIn, user, destination, navigate])

  if (signedIn) return <Loading label="Signing in" />
  if (user && !login.isPending) {
    return (
      <Alert variant="info" className="mx-auto" style={{ maxWidth: '24rem' }}>
        You are logged in as {user.display_name}. <Link to={destination}>Continue</Link>
      </Alert>
    )
  }

  async function handleSubmit(event) {
    event.preventDefault()
    try {
      await login.mutateAsync({ username, password })
      setSignedIn(true)
    } catch {
      // The mutation error is rendered below.
    }
  }

  return (
    <Card className="mx-auto" style={{ maxWidth: '24rem' }}>
      <Card.Body>
        <h1 className="h4 mb-3">Log in</h1>
        <ErrorAlert error={login.error} title="Login failed" />
        <Form onSubmit={handleSubmit}>
          <Form.Group className="mb-3" controlId="username">
            <Form.Label>Username</Form.Label>
            <Form.Control autoComplete="username" value={username} required
              onChange={(e) => setUsername(e.target.value)} />
          </Form.Group>
          <Form.Group className="mb-3" controlId="password">
            <Form.Label>Password</Form.Label>
            <Form.Control type="password" autoComplete="current-password" value={password} required
              onChange={(e) => setPassword(e.target.value)} />
          </Form.Group>
          <Button type="submit" className="w-100" disabled={login.isPending}>
            {login.isPending ? 'Logging in…' : 'Log in'}
          </Button>
        </Form>
      </Card.Body>
    </Card>
  )
}
