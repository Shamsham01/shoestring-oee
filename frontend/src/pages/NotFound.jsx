import { Link } from 'react-router-dom'

export default function NotFound() {
  return (
    <>
      <h1 className="h3">Page not found</h1>
      <p><Link to="/">Back to the start page</Link></p>
    </>
  )
}
