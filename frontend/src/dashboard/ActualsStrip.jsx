import { factorPercent, factorTone, percentLabel, quantityFigure } from './metrics'

const STATUS = [
  ['running', 'Running', 'good'],
  ['paused', 'Paused', 'warn'],
  ['downtime', 'Down', 'bad'],
  ['idle', 'Idle', 'idle'],
]

export function Gauge({ factor, label = 'OEE' }) {
  const percent = factorPercent(factor)
  const tone = factorTone(percent)
  const radius = 42
  const circumference = 2 * Math.PI * radius
  const shown = percent == null ? 0 : Math.max(0, Math.min(100, percent))
  const dash = (shown / 100) * circumference
  return (
    <div className={`ov-gauge is-${tone}`}>
      <svg viewBox="0 0 120 120" role="img" aria-label={`${label} ${percentLabel(percent)}`}>
        <circle className="ov-gauge-track" cx="60" cy="60" r={radius} />
        <circle
          className="ov-gauge-value"
          cx="60"
          cy="60"
          r={radius}
          strokeDasharray={`${dash} ${circumference}`}
          transform="rotate(-90 60 60)"
        />
      </svg>
      <div className="ov-gauge-readout">
        <strong>{percent == null ? '—' : percentLabel(percent)}</strong>
        <span>{label}</span>
      </div>
    </div>
  )
}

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

export function OutputPair({ counts }) {
  const output = quantityFigure(counts, 'processed')
  const scrap = quantityFigure(counts, 'scrap')
  const good = quantityFigure(counts, 'good')
  return (
    <dl className="ov-output">
      <div>
        <dt>Output</dt>
        <dd>{output.primary}</dd>
      </div>
      <div>
        <dt>Good</dt>
        <dd>{good.primary}</dd>
      </div>
      <div>
        <dt>Scrap</dt>
        <dd>{scrap.primary}</dd>
      </div>
    </dl>
  )
}

export default function ActualsStrip({ kicker, title, subtitle, actuals }) {
  if (!actuals) return null
  return (
    <section className="ov-actuals" data-testid="actuals-strip" aria-labelledby="actuals-heading">
      <div className="ov-actuals-name">
        <p className="ov-kicker">{kicker}</p>
        <h2 id="actuals-heading">{title}</h2>
        {subtitle ? <p className="ov-subtitle">{subtitle}</p> : null}
      </div>
      <Gauge factor={actuals.oee} />
      <FactorBars
        availability={actuals.availability}
        performance={actuals.performance}
        quality={actuals.quality}
      />
      <OutputPair counts={actuals.counts} />
      <StatusPills status={actuals.status} />
    </section>
  )
}
