import { Fragment, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import './cellCockpit.css'

const LIVE_INTERVAL = 12_000
const STATUSES = { idle: 'Idle', running: 'Running', down: 'Down', unstaffed: 'Unstaffed', paused: 'Paused' }

function clock(value, timezone) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: timezone })
}

function count(value) {
  return value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString()
}

function measured(value, unit) {
  return value == null ? '—' : `${count(value)} ${unit || 'units'}`
}

function minutes(seconds) {
  return seconds == null ? '—' : `${count(Math.round(Number(seconds) / 60))} min`
}

function Stat({ label, children, detail }) {
  return <div><dt>{label}</dt><dd>{children}</dd>{detail && <span>{detail}</span>}</div>
}

function FlowStrip({ stations, wip, onBench }) {
  const links = new Map(wip.map((row) => [`${row.from_station_id}:${row.to_station_id}`, row.available]))
  return (
    <section className="op-cell-section" aria-labelledby="cell-flow-heading">
      <h2 id="cell-flow-heading">Workstation flow</h2>
      <ol className="op-cell-flow-strip">
        {stations.map((station, index) => {
          const previous = stations[index - 1]
          const available = previous && links.get(`${previous.id}:${station.id}`)
          const state = station.status?.toLowerCase()
          const progress = station.job
          return (
            <Fragment key={station.id}>
              {previous && <li className="op-cell-wip">
                <span aria-hidden="true">→</span>
                <span aria-label={`WIP from ${previous.name} to ${station.name}: ${available ?? 'unavailable'}`}>
                  {available == null ? '—' : count(available)} WIP
                </span>
                <span aria-hidden="true">→</span>
              </li>}
              <li>
                <button className="op-cell-station" type="button" onClick={() => onBench(station.id)}
                  aria-label={`Open ${station.name} bench`}>
                  <span className="op-cell-kicker">Step {station.step_sequence ?? index + 1}{station.is_output_station && ' · Output'}</span>
                  <strong>{station.name}</strong>
                  <span className={`op-cell-status op-cell-status-${state || 'unknown'}`}>{STATUSES[state] || 'Status unavailable'}</span>
                  <span className="op-cell-muted">{station.operators?.join(', ') || 'No operator on shift'}</span>
                  {progress ? <span>{progress.product_code && `${progress.product_code} · `}
                    {count(progress.processed_quantity ?? progress.good_quantity)}/{measured(progress.planned_quantity, progress.unit)}</span> : <span>No active job</span>}
                </button>
              </li>
            </Fragment>
          )
        })}
      </ol>
    </section>
  )
}

function Losses({ title, rows, stationNames, format, valueKey }) {
  return (
    <section className="op-cell-section">
      <h2>{title}</h2>
      {rows.length ? <ul className="op-cell-details">
        {rows.map((row, index) => (
          <li key={row.reason_id ?? index}>
            <strong>{row.reason || 'Reason not recorded'} · {format(row[valueKey], row.unit)}</strong>
            <span>{(row.stations || []).map((entry) => (
              `${stationNames.get(entry.station_id) || 'Workstation'}: ${format(entry[valueKey], row.unit)}`
            )).join(' · ')}</span>
          </li>
        ))}
      </ul> : <p className="op-cell-muted">None recorded in this shift.</p>}
    </section>
  )
}

function Orders({ orders, stationNames, openSchedule }) {
  return (
    <section className="op-cell-section" aria-labelledby="cell-schedule-heading">
      <header className="op-cell-section-header">
        <h2 id="cell-schedule-heading">Jobs &amp; Schedule</h2>
        {openSchedule && <button className="btn btn-sm btn-outline-secondary" type="button"
          onClick={openSchedule}>Open entry schedule</button>}
      </header>
      {orders.length ? <ul className="op-cell-details">
        {orders.map((order) => (
          <li key={order.id}>
            <strong>{[order.product_code, order.product_name].filter(Boolean).join(' · ') || order.order_number || 'Cell order'}</strong>
            <span>{count(order.good_quantity)} / {measured(order.planned_quantity, order.unit)} finished at output</span>
            <span>{(order.steps || []).map((step) => (
              `${stationNames.get(step.station_id) || 'Workstation'}: ${count(step.good_quantity)} good${step.scrap_quantity ? `, ${count(step.scrap_quantity)} scrap` : ''}`
            )).join(' · ')}</span>
          </li>
        ))}
      </ul> : <p className="op-cell-muted">No open cell orders.</p>}
    </section>
  )
}

function ActivityRail({ data, timezone, stations, cellId }) {
  const client = useQueryClient()
  const [filter, setFilter] = useState('all')
  const [message, setMessage] = useState('')
  const [stationId, setStationId] = useState('')
  const post = useMutation({
    mutationFn: () => api.postWorkstationChat(stationId, { body: message.trim() }),
    onSuccess: () => {
      setMessage('')
      client.invalidateQueries({ queryKey: ['operator-cell-cockpit', cellId] })
      client.invalidateQueries({ queryKey: ['location-chat', stationId] })
    },
  })
  const feed = useMemo(() => [
    ...(data?.events || []).map((row) => ({ ...row, kind: 'event', timestamp: row.occurred_at })),
    ...(data?.messages || []).map((row) => ({ ...row, kind: 'chat', timestamp: row.created_at })),
  ].sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp)), [data])
  const selected = feed.filter((row) => filter === 'all' || row.kind === filter)
  return (
    <aside className="op-cell-section op-cell-rail" aria-labelledby="cell-activity-heading">
      <header className="op-cell-section-header">
        <h2 id="cell-activity-heading">Cell chat &amp; events</h2>
      </header>
      <div className="op-cell-filter" role="group" aria-label="Filter activity">
        {[['all', 'All'], ['chat', 'Chat'], ['event', 'Events']].map(([value, text]) => (
          <button className={`btn btn-sm ${filter === value ? 'btn-primary' : 'btn-outline-secondary'}`}
            key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)}>{text}</button>
        ))}
      </div>
      {selected.length ? <ol className="op-cell-feed">
        {selected.map((row) => (
          <li key={`${row.kind}:${row.id}`}>
            <span className="op-cell-muted">
              <span className="op-cell-station-tag">{row.station_name}</span>{' '}
              <time dateTime={row.timestamp}>{clock(row.timestamp, timezone)}</time>{' '}
              {row.kind === 'chat' && (typeof row.author === 'string' ? row.author : row.author?.display_name || row.author_name)}
            </span>
            <p>{row.kind === 'chat' ? row.body : (row.description || row.type)}</p>
            {row.image_url && <a href={row.image_url} target="_blank" rel="noreferrer">View attached photo</a>}
          </li>
        ))}
      </ol> : <p className="op-cell-muted">Nothing to show yet.</p>}
      <form className="op-cell-handover" onSubmit={(event) => {
        event.preventDefault()
        if (stationId && message.trim() && !post.isPending) post.mutate()
      }}>
        <h3 className="h6">Leave a handover note</h3>
        <label htmlFor="cell-chat-station">Workstation</label>
        <select className="form-select form-select-sm" id="cell-chat-station" value={stationId}
          disabled={post.isPending} onChange={(event) => setStationId(event.target.value)}>
          <option value="">Choose a workstation</option>
          {stations.map((station) => <option value={station.id} key={station.id}>{station.name}</option>)}
        </select>
        <label htmlFor="cell-handover-note">Message</label>
        <textarea id="cell-handover-note" className="form-control" rows={2} value={message} maxLength={2000}
          disabled={post.isPending} onChange={(event) => setMessage(event.target.value)} />
        {post.error && <ErrorAlert error={post.error} />}
        <button type="submit" className="btn btn-sm btn-primary"
          disabled={!stationId || !message.trim() || post.isPending}>Post note</button>
      </form>
    </aside>
  )
}

export default function CellLiveCockpit({ cell, onSwitch, onBench }) {
  const query = useQuery({
    queryKey: ['operator-cell-cockpit', cell.id],
    queryFn: ({ signal }) => api.operatorCellCockpit(cell.id, signal),
    refetchInterval: LIVE_INTERVAL,
    refetchIntervalInBackground: false,
  })
  const data = query.data
  const stations = data?.stations || []
  const stationNames = new Map(stations.map((station) => [station.id, station.code || station.name]))
  const metrics = data?.metrics
  const shift = data?.shift
  const timezone = shift?.time_zone || data?.cell?.time_zone
  const jumpTo = (id) => document.getElementById(id)?.focus()
  const difference = metrics?.planned_quantity == null ? null : Number(metrics.good_quantity) - Number(metrics.planned_quantity)
  return (
    <section className="op-cell-cockpit" aria-label="Cell live cockpit">
      <header className="op-cell-header">
        <div>
          <p className="op-cell-kicker">{cell.area_name || 'Production cell'}</p>
          <h1>{cell.name}</h1>
          {data && <p className="op-cell-muted">{shift
            ? `${shift.name || 'Active shift'} · ${clock(shift.starts_at, timezone)}–${clock(shift.ends_at, timezone)}`
            : data.shift_status === 'conflict' ? 'Conflicting shifts' : 'No active shift'}</p>}
        </div>
        <nav aria-label="Cell tools">
          <button className="btn btn-outline-secondary" type="button" aria-label="Change production cell" onClick={onSwitch}>Switch</button>
          <button className="btn btn-outline-secondary" type="button" disabled={!data} onClick={() => jumpTo('cell-handover-note')}>Handover</button>
          <button className="btn btn-outline-secondary" type="button" disabled={!data}
            onClick={() => jumpTo('cell-schedule-focus')}>Jobs &amp; Schedule</button>
        </nav>
      </header>
      {query.isPending && <Loading label="Loading live cell cockpit" />}
      {query.error && <ErrorAlert error={query.error} onRetry={() => query.refetch()} />}
      {query.error && data && <p className="op-cell-muted" role="status">Showing the last available update.</p>}
      {data && (
        <>
          <FlowStrip stations={stations} wip={data.wip || []} onBench={onBench} />
          <div className="op-cell-columns">
            <div className="op-cell-content">
              <section className="op-cell-section">
                <h2>Cell performance · This shift</h2>
                <dl className="op-cell-stats">
                  <Stat label="Cell OEE">{metrics?.oee == null ? '—' : `${count(Math.round(Number(metrics.oee)))}%`}</Stat>
                  <Stat label="Finished good" detail={metrics?.mixed_units ? "Mixed units" : "Output workstation only"}>{measured(metrics?.good_quantity, metrics?.unit)}</Stat>
                  <Stat label="Standard vs actual" detail={difference == null ? (metrics?.mixed_units ? 'Mixed units' : 'Target unavailable')
                    : difference === 0 ? 'On pace' : `${measured(Math.abs(difference), metrics?.unit)} ${difference > 0 ? 'ahead' : 'behind'}`}>
                    {count(metrics?.planned_quantity)} / {measured(metrics?.good_quantity, metrics?.unit)}
                  </Stat>
                  <Stat label="Downtime" detail="All workstations">{minutes(metrics?.downtime_seconds)}</Stat>
                  <Stat label="Scrap" detail="All workstations">{measured(metrics?.scrap_quantity, metrics?.scrap_unit)}</Stat>
                </dl>
              </section>
              <div tabIndex={-1} id="cell-schedule-focus">
                <Orders orders={data.orders || []} stationNames={stationNames}
                  openSchedule={stations[0] && (() => onBench(stations[0].id, true))} />
              </div>
              <div className="op-cell-losses">
                <Losses title="Downtime by reason" rows={data.downtime || []} stationNames={stationNames} format={minutes} valueKey="seconds" />
                <Losses title="Scrap by reason" rows={data.scrap || []} stationNames={stationNames}
                  format={measured} valueKey="quantity" />
              </div>
              <section className="op-cell-section">
                <h2>Hour by hour · Finished output</h2>
                {data.hourly?.length ? <div className="op-cell-hours">
                  <table className="table table-sm mb-0">
                    <thead><tr><th scope="col">Shift hour</th><th scope="col">Good output</th></tr></thead>
                    <tbody>{data.hourly.map((hour) => <tr key={hour.starts_at}>
                      <th scope="row">{clock(hour.starts_at, timezone)}–{clock(hour.ends_at, timezone)}</th>
                      <td>{measured(hour.good_quantity, metrics?.unit)}</td>
                    </tr>)}</tbody>
                  </table>
                </div> : <p className="op-cell-muted">No hourly data for this shift.</p>}
              </section>
            </div>
            <ActivityRail data={data} timezone={timezone} stations={stations} cellId={cell.id} />
          </div>
        </>
      )}
    </section>
  )
}
