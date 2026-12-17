import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Alert } from 'react-bootstrap'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import ErrorAlert from '../components/ErrorAlert'
import { IconStation } from '../components/icons'
import Loading from '../components/Loading'
import ScheduleHistory from '../operator/ScheduleHistory'
import { scheduleWhen } from '../operator/SchedulePanel'
import { loadStation } from '../operator/queue'
import '../operator/operator.css'

export default function OperatorHistory() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const requestedStationId = params.get('station')
  const cellId = params.get('cell')
  const detail = useQuery({
    queryKey: ['station', requestedStationId],
    queryFn: ({ signal }) => api.station(requestedStationId, signal),
    enabled: Boolean(requestedStationId),
  })
  const station = requestedStationId ? detail.data : loadStation(localStorage)
  const operatorParams = new URLSearchParams()
  if (cellId) operatorParams.set('cell', cellId)
  if (requestedStationId) operatorParams.set('station', requestedStationId)
  const backHref = operatorParams.size ? `/operator?${operatorParams}` : '/operator'

  const scheduleQuery = useQuery({
    queryKey: ['schedule', station?.id],
    queryFn: ({ signal }) => api.currentSchedule(station.id, signal),
    enabled: Boolean(station?.id),
  })

  if (!user) return <Loading label="Checking your session" />

  function openJob(entry) {
    const id = entry?.job?.id
    if (!id) return
    operatorParams.set('job', id)
    navigate(`/operator?${operatorParams}`)
  }

  const schedule = scheduleQuery.data
  const when = scheduleWhen(schedule)

  return (
    <div className="operator screen-fit" data-testid="screen-fit">
      <div className="op-intro">
        <h1>Schedule history</h1>
        <p>Signed in as {user.display_name}.</p>
      </div>
      <section className="op-screen">
        <div className="op-panel">
          <Link to={backHref} className="btn btn-link op-back px-0">
            ← Back to Operator
          </Link>
          {requestedStationId && detail.isPending && <Loading label="Opening workstation" />}
          {requestedStationId && detail.error && <ErrorAlert error={detail.error} onRetry={() => detail.refetch()} />}
          {!requestedStationId && !station && (
            <Alert variant="info" className="mb-0">
              Ask a supervisor to choose the workstation on this device.
            </Alert>
          )}
          {station && (
            <>
              <div className="op-history-context">
                <span className="op-ws-icon" aria-hidden="true"><IconStation /></span>
                <div>
                  <p className="op-kicker mb-0">Workstation</p>
                  <p className="op-ws-name mb-0">
                    {station.name}{' '}
                    <span className="op-ws-code ss-mono">({station.code})</span>
                  </p>
                  <p className="op-scan-note mb-0">{when}</p>
                </div>
              </div>
              {scheduleQuery.isPending && <Loading label="Loading your schedule" />}
              {scheduleQuery.error && (
                <ErrorAlert error={scheduleQuery.error} onRetry={() => scheduleQuery.refetch()} />
              )}
              {!scheduleQuery.isPending && !scheduleQuery.error && (
                <ScheduleHistory
                  entries={schedule?.completed_entries}
                  busy={false}
                  onOpen={openJob}
                  showEmpty
                />
              )}
            </>
          )}
        </div>
      </section>
    </div>
  )
}