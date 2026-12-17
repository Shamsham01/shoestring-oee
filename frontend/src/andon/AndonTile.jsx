import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FactorBars } from '../dashboard/parts'
import { factorPercent, factorTone, percentLabel } from '../dashboard/metrics'
import { computeRaceMetrics } from '../operator/runPerformanceRace'
import { formatWhen } from '../operator/words'
import { elapsedSeconds, formatElapsed } from './downtimeTimer'

const STATUS_LABEL = {
  RUNNING: 'RUNNING',
  DOWNTIME: 'DOWNTIME',
  SUSPENDED: 'SUSPENDED',
  IDLE: 'IDLE',
}

const STATUS_CLASS = {
  RUNNING: 'running',
  DOWNTIME: 'downtime',
  SUSPENDED: 'suspended',
  IDLE: 'idle',
}

export function tileKey(tile) {
  return tile.kind === 'cell' ? `cell-${tile.id}` : `workstation-${tile.workstation.id}`
}

export default function AndonTile(props) {
  return props.tile.kind === 'cell'
    ? <AndonCellTile {...props} />
    : <WorkstationTile {...props} />
}

function AndonCellTile({ tile, options = {}, kiosk = false, spotlight = false }) {
  const [now, setNow] = useState(Date.now)
  const alert = options.show_reason_needed === true && tile.benches.some((bench) => bench.status === 'DOWNTIME')
  const reasonNeeded = options.show_reason_needed === true
    && tile.benches.some((bench) => bench.status === 'DOWNTIME' && bench.downtime?.reason_missing)
  const showTimer = options.show_reason_needed === true || options.show_downtime_timer !== false
  useEffect(() => {
    if (!showTimer || !tile.benches.some((bench) => bench.status === 'DOWNTIME' && bench.downtime?.started_at)) return undefined
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [tile.benches, showTimer])
  const oee = factorPercent(tile.oee)
  const finished = tile.finished_output
  return (
    <article
      className={`andon-tile andon-cell-tile${spotlight ? ' is-spotlight' : ''}${alert ? ' is-demo-down' : ''}${reasonNeeded ? ' is-reason-needed' : ''}`}
      data-testid={`andon-cell-${tile.id}`}
    >
      <header className="andon-cell-head">
        <div>
          <p className="andon-cell-eyebrow">Cell · {tile.code}</p>
          <h3 className="andon-tile-name">{tile.name}</h3>
          <p className="andon-tile-place">{tile.department_name} · {tile.zone_name}</p>
        </div>
        {oee != null && <strong className={`andon-oee is-${factorTone(oee)}`} aria-label="Cell OEE">
          {percentLabel(oee)}
        </strong>}
      </header>
      <div className="andon-cell-metrics">
        <span>{tile.partial
          ? `${tile.benches.length} of ${tile.total_workstations} workstations in view`
          : `${tile.benches.length} workstation${tile.benches.length === 1 ? '' : 's'}`}</span>
        {finished?.quantity != null && <strong>Finished: {finished.quantity} {finished.unit_of_measure}</strong>}
        {finished?.mixed_units && <strong>Finished: {finished.by_unit.map(
          ({ quantity, unit }) => `${quantity} ${unit}`,
        ).join(' · ')}</strong>}
      </div>
      {!tile.partial && options.show_shift_target === true && <ShiftTarget target={tile.shift_target} />}
      <ul className="andon-cell-benches" aria-label={`${tile.name} workstations`}>
        {tile.benches.map((bench) => {
          const status = bench.status || 'IDLE'
          const missing = options.show_reason_needed === true && bench.downtime?.reason_missing
          const details = status === 'DOWNTIME' ? (missing ? 'Reason needed' : bench.downtime?.reason)
            : bench.job?.product_name || (status === 'IDLE' ? 'No active job' : '')
          const line = <>
            <span className="andon-cell-bench-name">
              {bench.step_sequence != null && <small>Step {bench.step_sequence} · </small>}
              {bench.workstation.name}
            </span>
            <span className={`andon-status-badge is-${STATUS_CLASS[status] || 'idle'}`}>
              ● {STATUS_LABEL[status] || status}
            </span>
            {details && <span className="andon-cell-bench-detail">{details}
              {status === 'DOWNTIME' && showTimer && bench.downtime?.started_at && (
                <> · {formatElapsed(elapsedSeconds(bench.downtime.started_at, now))}</>
              )}
            </span>}
          </>
          return <li key={bench.workstation.id} data-testid={`andon-tile-${bench.workstation.id}`}>
            {kiosk ? <div className="andon-cell-bench">{line}</div> : (
              <Link className="andon-cell-bench" to={`/operator?cell=${tile.id}&station=${bench.workstation.id}`}>{line}</Link>
            )}
          </li>
        })}
      </ul>
    </article>
  )
}

function WorkstationTile({ tile, options = {}, kiosk = false, spotlight = false }) {
  const [now, setNow] = useState(Date.now())
  const status = tile.status || 'IDLE'
  const cls = STATUS_CLASS[status] || 'idle'
  const oeePct = factorPercent(tile.oee)
  const job = tile.job
  const alertEnabled = options.show_reason_needed === true && status === 'DOWNTIME'
  const reasonNeeded = alertEnabled && tile.downtime?.reason_missing === true
  const showTimer = (alertEnabled || options.show_downtime_timer !== false) && tile.downtime?.started_at
    && (status === 'DOWNTIME' || status === 'SUSPENDED')
  useEffect(() => {
    if (!showTimer) return undefined
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [showTimer])
  const metrics = job && tile.run_performance
    ? computeRaceMetrics(tile.run_performance)
    : null
  const planned = Number(job?.planned) || 0
  const processed = Number(job?.processed) || 0
  const good = Number.isInteger(job?.good) ? job.good : processed
  const progress = planned > 0 ? Math.min(100, (100 * good) / planned) : 0
  const inner = (
    <article
      className={`andon-tile is-${cls}${spotlight ? ' is-spotlight' : ''}${alertEnabled ? ' is-demo-down' : ''}${reasonNeeded ? ' is-reason-needed' : ''}`}
      data-testid={`andon-tile-${tile.workstation.id}`}
    >
      {status === 'RUNNING' && <div className="andon-accent is-running" aria-hidden />}
      <header className="andon-tile-head">
        <span className={`andon-status-badge is-${cls}`}>● {STATUS_LABEL[status]}</span>
        {status !== 'IDLE' && (
          <span className={`andon-oee is-${factorTone(oeePct)}`}>{percentLabel(oeePct)}</span>
        )}
      </header>
      <h3 className="andon-tile-name">{tile.cellName || tile.workstation.name}</h3>
      <p className="andon-tile-code ss-mono">{tile.cellCode || tile.workstation.code}</p>
      <p
        className="andon-tile-place"
        title={`${tile.workstation.department_name} · ${tile.workstation.zone_name}`}
      >
        {tile.workstation.department_name} · {tile.workstation.zone_name}
      </p>
      {options.show_shift_target === true && <ShiftTarget target={tile.shift_target} />}
      {status === 'IDLE' && <p className="andon-idle-msg">No active job</p>}
      {status === 'DOWNTIME' && tile.downtime && (
        <div className="andon-alert" role="alert">
          <p className="andon-alert-reason">
            {reasonNeeded ? <><span aria-hidden="true">⚠ </span>Reason needed</> : tile.downtime.reason}
          </p>
          {showTimer && (
            <p className="andon-alert-timer ss-mono" data-testid="downtime-timer">
              {alertEnabled && "Down for "}
              {formatElapsed(elapsedSeconds(tile.downtime.started_at, now))}
            </p>
          )}
        </div>
      )}
      {status === 'SUSPENDED' && (
        <div className="andon-suspend-banner">
          <p>{job?.job_number ? `Job ${job.job_number} suspended` : 'Suspended'}</p>
          {job?.remaining != null && (
            <p className="andon-remaining">{job.remaining} {job.unit_of_measure || 'pcs'} left</p>
          )}
        </div>
      )}
      {job && status === 'RUNNING' && (
        <div className="andon-job-block">
          <p className="andon-job-line">
            <span className="ss-mono">{job.job_number}</span>
            {' · '}
            {job.product_name}
          </p>
          <p className="andon-job-op">{job.operation_name || job.operation_code}</p>
          <div className="andon-progress" aria-hidden>
            <div className="andon-progress-bar" style={{ width: `${progress}%` }} />
          </div>
          <p className="andon-qty">
            {good} / {planned} <u>{job.unit_of_measure || 'pcs'}</u>
          </p>
          {options.show_eta !== false && metrics?.deltaLabel && (
            <p className="andon-pace">
              <span className={`andon-pace-pill is-${metrics.status}`}>{metrics.deltaLabel}</span>
              {metrics.paceEta?.finish_at && (
                <span className="andon-eta">Act ETA {formatWhen(metrics.paceEta.finish_at)}</span>
              )}
            </p>
          )}
          {options.show_oee_breakdown !== false && (
            <FactorBars
              compact
              availability={tile.availability}
              performance={tile.performance}
              quality={tile.quality}
            />
          )}
        </div>
      )}
      {tile.top_losses?.length > 0 && (
        <ul className="andon-losses" aria-label="Top losses">
          {tile.top_losses.map((row) => (
            <li key={row.reason || row.label}>
              {row.label || row.reason}: {row.seconds ?? row.minutes}s
            </li>
          ))}
        </ul>
      )}
    </article>
  )
  if (kiosk) return inner
  return (
    <Link className="andon-tile-link" to={`/operator?workstation=${tile.workstation.id}`}>
      {inner}
    </Link>
  )
}

function ShiftTarget({ target }) {
  if (!target) return <p className="andon-target">Shift pace · No standard or plan</p>
  const difference = target.produced - target.planned
  const tone = difference > 0 ? 'ahead' : difference < 0 ? 'behind' : 'on'
  const label = difference > 0 ? `↑ Ahead +${difference}`
    : difference < 0 ? `↓ Behind ${difference}` : '✓ On target'
  return (
    <p className="andon-target" data-testid="andon-shift-target">
      Shift: {target.produced} produced / {target.planned} planned {target.unit}
      {' '}<strong className={`andon-target-${tone}`}>{label}</strong>
    </p>
  )
}
