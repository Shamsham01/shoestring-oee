import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button, Form, Table } from 'react-bootstrap'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import GapDialog from '../components/operator/GapDialog'
import Loading from '../components/Loading'
import { localClock, minutesOf } from '../components/operator/shiftTimelineModel'

function hoursLabel(seconds) {
  const minutes = minutesOf(seconds)
  if (minutes < 60) return minutes + ' min'
  return Math.floor(minutes / 60) + ' h ' + String(minutes % 60).padStart(2, '0') + ' min'
}

/** Supervisor queue: planned idle time above the threshold that nobody has explained. */
export default function UnexplainedIdle() {
  const queryClient = useQueryClient()
  const [params] = useSearchParams()
  const linked = {
    workstation: params.get('workstation') || '',
    date_from: params.get('date') || '',
    date_to: params.get('date') || '',
  }
  const [draft, setDraft] = useState(linked)
  const [applied, setApplied] = useState(() => {
    const first = {}
    for (const [key, value] of Object.entries(linked)) if (value) first[key] = value
    return first
  })
  const [scope, setScope] = useState(params.get('scope') === 'all' ? 'all' : 'mine')
  const [open, setOpen] = useState(null)
  const [focusGap, setFocusGap] = useState(params.get('gap') || '')

  const stations = useQuery({
    queryKey: ['stations', 'summary'],
    queryFn: ({ signal }) => api.stations({ page_size: 100 }, signal),
  })
  const queue = useQuery({
    queryKey: ['unexplained-idle', applied, scope],
    queryFn: ({ signal }) => api.unexplainedIdle(
      scope === 'all' ? { ...applied, scope } : applied, signal),
  })

  // A notification links here with ?gap=<start>: open that gap's dialog once.
  useEffect(() => {
    if (!focusGap || !queue.data) return
    const row = (queue.data.results ?? []).find((item) => item.start === focusGap)
    if (row) setOpen(row)
    setFocusGap('')
  }, [focusGap, queue.data])

  function apply(event) {
    event.preventDefault()
    const next = {}
    for (const [key, value] of Object.entries(draft)) if (value) next[key] = value
    if (next.date_from && !next.date_to) next.date_to = next.date_from
    if (next.date_to && !next.date_from) next.date_from = next.date_to
    setApplied(next)
  }

  const body = queue.data
  const rows = body?.results ?? []
  return (
    <div className="records-page">
      <p className="mb-0"><Link to="/dashboard/records">Review records</Link></p>
      <h1>Unexplained idle time</h1>
      <p>
        Planned production time with no job open, longer than the workstation threshold. It
        already counts against Availability. Declaring a reason explains it and does not
        change the figure.
      </p>
      <Form className="d-flex flex-wrap gap-2 align-items-end mb-3" onSubmit={apply}>
        <Form.Group controlId="unexplained-workstation">
          <Form.Label>Workstation</Form.Label>
          <Form.Select
            value={draft.workstation}
            onChange={(event) => setDraft({ ...draft, workstation: event.target.value })}
          >
            <option value="">All workstations</option>
            {pageRows(stations.data).map((station) => (
              <option key={station.id} value={station.id}>{station.name} ({station.code})</option>
            ))}
          </Form.Select>
        </Form.Group>
        <Form.Group controlId="unexplained-from">
          <Form.Label>From</Form.Label>
          <Form.Control
            type="date"
            value={draft.date_from}
            onChange={(event) => setDraft({ ...draft, date_from: event.target.value })}
          />
        </Form.Group>
        <Form.Group controlId="unexplained-to">
          <Form.Label>To</Form.Label>
          <Form.Control
            type="date"
            value={draft.date_to}
            onChange={(event) => setDraft({ ...draft, date_to: event.target.value })}
          />
        </Form.Group>
        <Form.Check
          type="switch"
          id="unexplained-scope"
          label="Show all areas"
          checked={scope === 'all'}
          onChange={(event) => setScope(event.target.checked ? 'all' : 'mine')}
        />
        <Button type="submit">Apply</Button>
      </Form>
      {body?.scope?.hint && <p className="text-secondary" data-testid="unexplained-scope-hint">{body.scope.hint}</p>}
      {body?.scope?.applied === 'mine' && (
        <p className="text-secondary mb-2">Showing the areas you supervise or manage.</p>
      )}
      {queue.error && <ErrorAlert error={queue.error} />}
      {queue.isPending && <Loading label="Loading idle time" />}
      {body && (
        <p data-testid="unexplained-summary">
          {body.count === 0
            ? 'Nothing to explain from ' + body.date_from + ' to ' + body.date_to + '.'
            : body.count + ' gap' + (body.count === 1 ? '' : 's') + ', '
              + hoursLabel(body.unexplained_seconds) + ' unexplained ('
              + body.date_from + ' to ' + body.date_to + ').'}
        </p>
      )}
      {rows.length > 0 && (
        <Table responsive size="sm" data-testid="unexplained-table">
          <thead>
            <tr>
              <th>Workstation</th>
              <th>Day</th>
              <th>From</th>
              <th>To</th>
              <th>Length</th>
              <th>Explained</th>
              <th>Unexplained</th>
              <th><span className="visually-hidden">Action</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.workstation.name} ({row.workstation.code})</td>
                <td>{row.date}</td>
                <td>{localClock(row.local_start)}</td>
                <td>{localClock(row.local_end)}</td>
                <td>{hoursLabel(row.seconds)}</td>
                <td>{hoursLabel(row.declared_seconds)}</td>
                <td>{hoursLabel(row.unexplained_seconds)}</td>
                <td>
                  <Button size="sm" variant="outline-primary" onClick={() => setOpen(row)}>
                    Declare reason
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <GapDialog
        gap={open}
        workstationId={open?.workstation.id}
        operatorOnly={false}
        past
        onClose={() => setOpen(null)}
        onSaved={() => queryClient.invalidateQueries({ queryKey: ['unexplained-idle'] })}
      />
    </div>
  )
}
