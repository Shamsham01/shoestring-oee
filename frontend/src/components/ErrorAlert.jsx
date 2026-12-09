import { Alert, Button } from 'react-bootstrap'

export default function ErrorAlert({ error, onRetry, title = 'Something went wrong' }) {
  if (!error) return null
  return (
    <Alert variant="danger" role="alert">
      <Alert.Heading as="h2" className="h5">{title}</Alert.Heading>
      <p className="mb-0">{error.message}</p>
      {onRetry && (
        <Button variant="outline-danger" size="sm" className="mt-2" onClick={() => onRetry()}>
          Try again
        </Button>
      )}
    </Alert>
  )
}
