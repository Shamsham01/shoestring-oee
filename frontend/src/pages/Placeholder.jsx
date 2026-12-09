import { Alert } from 'react-bootstrap'

export default function Placeholder({ title, phase, children }) {
  return (
    <>
      <h1 className="h3 mb-3">{title}</h1>
      <Alert variant="info">This area is part of the foundation build. Its features arrive in {phase}.</Alert>
      {children}
    </>
  )
}
