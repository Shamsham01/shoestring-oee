import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import LocationChat from '../operator/LocationChat'

/** One workstation's location chat, opened from a mention notification. */
export default function LocationChatPage() {
  const { workstationId } = useParams()
  const [params] = useSearchParams()
  const station = useQuery({
    queryKey: ['station', workstationId],
    queryFn: ({ signal }) => api.station(workstationId, signal),
  })
  return (
    <div className="records-page op-chat-page">
      <p className="mb-0"><Link to="/operator">Operator</Link></p>
      <h1 className="h4">Location chat{station.data ? ' · ' + station.data.name : ''}</h1>
      <LocationChat
        workstationId={workstationId}
        events={[]}
        initialTab="chat"
        focusMessageId={params.get('message') || ''}
      />
    </div>
  )
}
