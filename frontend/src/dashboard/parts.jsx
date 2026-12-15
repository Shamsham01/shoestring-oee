import { factorPercent, factorTone, percentLabel } from './metrics'

const STATUS = [
  ['running', 'Running', 'good'],
  ['paused', 'Paused', 'warn'],
  ['downtime', 'Down', 'bad'],
  ['idle', 'Idle', 'idle'],
]

/** Availability, performance, and quality as labelled bars with meters. */
export function FactorBars({ availability, performance, quality, compact = false }) {
  return (
    <div className={compact ? 'ov-factors is-compact' : 'ov-factors'}>
      <FactorBar label="Availability" short="A" factor={availability} />
      <FactorBar label="Performance" short="P" factor={performance} />
      <FactorBar label="Quality" short="Q" factor={quality} />
    </div>
  )
}

function FactorBar({ label, short, factor }) {
  const percent = factorPercent(factor)
  const tone = factorTone(percent)
  const width = percent == null ? 0 : Math.max(0, Math.min(100, percent))
  return (
    <div className="ov-factor">
      <div className="ov-factor-label">
        <span><abbr title={label}>{short}</abbr> {label}</span>
        <span>{percentLabel(percent)}</span>
      </div>
      {percent == null ? (
        <div className="ov-track" aria-hidden="true">
          <span className="ov-fill is-neutral" style={{ inlineSize: '0%' }} />
        </div>
      ) : (
        <div
          className="ov-track"
          role="meter"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(percent)}
        >
          <span className={`ov-fill is-${tone}`} style={{ inlineSize: `${width}%` }} />
        </div>
      )}
    </div>
  )
}

/** How many workstations are running, paused, down, or idle. */
export function StatusPills({ status }) {
  const counts = status || {}
  return (
    <ul className="ov-pills" aria-label="Workstation status">
      {STATUS.map(([key, label, tone]) => (
        <li key={key} className={`ov-pill is-${tone}`}>
          <span className="ov-pill-count">{counts[key] ?? 0}</span>
          {label}
        </li>
      ))}
    </ul>
  )
}
