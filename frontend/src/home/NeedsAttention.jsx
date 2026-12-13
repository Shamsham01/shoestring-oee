import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'

function minutesLabel(seconds) {
  const minutes = Math.floor((seconds || 0) / 60)
  if (minutes < 60) return minutes + ' min'
  return Math.floor(minutes / 60) + ' h ' + String(minutes % 60).padStart(2, '0') + ' min'
}

/** Open unexplained idle gaps alerted to this supervisor or manager. */
export default function NeedsAttention() {
  const query = useQuery({
    queryKey: ['notifications-attention'],
    queryFn: ({ signal }) => api.notificationAttention(signal),
    refetchInterval: 60_000,
  })
  if (!query.data) return null
  const { count, unexplained_seconds: seconds, results } = query.data
  return (
    <section className="ss-attention" data-testid="needs-attention" aria-labelledby="needs-attention-title">
      <h2 id="needs-attention-title" className="h6 mb-1">Needs your attention</h2>
      {count === 0 ? (
        <p className="mb-0 text-secondary">No unexplained idle time in your areas.</p>
      ) : (
        <>
          <p className="mb-1" data-testid="needs-attention-summary">
            {count} unexplained gap{count === 1 ? '' : 's'}, {minutesLabel(seconds)} in total.
          </p>
          <ul className="ss-attention-list">
            {results.map((row) => (
              <li key={row.id}>
                <Link to={row.link || '/interruptions/unexplained'}>
                  {row.workstation_name || 'Workstation'}
                </Link>
                {' · '}{minutesLabel(row.unexplained_seconds)}
                {row.escalated && <span className="ss-attention-flag"> Escalated</span>}
              </li>
            ))}
          </ul>
          <Link to="/interruptions/unexplained">Open the unexplained idle queue</Link>
        </>
      )}
    </section>
  )
}
