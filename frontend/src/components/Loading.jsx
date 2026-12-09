import { Spinner } from 'react-bootstrap'

export default function Loading({ label = 'Loading' }) {
  return (
    <div className="d-flex align-items-center gap-2 py-4 text-secondary" role="status" aria-live="polite">
      <Spinner animation="border" size="sm" aria-hidden="true" />
      <span>{label}…</span>
    </div>
  )
}
