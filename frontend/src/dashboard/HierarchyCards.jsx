import { Link } from 'react-router-dom'
import { FactorBars } from './ActualsStrip'
import { entityKey, factorPercent, factorTone, percentLabel, quantityFigure } from './metrics'

export function DepartmentStrip({ departments, hrefFor }) {
  return (
    <section data-testid="departments-strip" aria-labelledby="departments-heading">
      <div className="ov-section-head">
        <h2 id="departments-heading">Departments</h2>
      </div>
      {departments.length === 0 ? <p>No departments on this site yet.</p> : (
        <div className="ov-grid">
          {departments.map((row) => (
            <Link key={entityKey(row)} className="ov-card" to={hrefFor(row)}>
              <CardHead name={row.name} code={row.code} oee={row.oee} />
              <FactorBars
                compact
                availability={row.availability}
                performance={row.performance}
                quality={row.quality}
              />
              <CardFoot counts={row.counts} status={row.status} />
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

export function ZoneStrip({ zones, departmentName, hrefFor }) {
  return (
    <section data-testid="zones-strip" aria-labelledby="zones-heading">
      <div className="ov-section-head">
        <h2 id="zones-heading">Zones</h2>
      </div>
      {zones.length === 0 ? <p>No zones in this view.</p> : (
        <div className="ov-grid">
          {zones.map((row) => (
            <Link key={entityKey(row)} className="ov-card" to={hrefFor(row)}>
              <CardHead name={row.name} code={row.code} oee={row.oee} />
              <p className="ov-tag">{departmentName(row) || 'Unassigned'}</p>
              <div className="ov-zone-oee" aria-hidden="true">
                <span className={`ov-fill is-${factorTone(factorPercent(row.oee))}`} style={{
                  inlineSize: `${Math.max(0, Math.min(100, factorPercent(row.oee) || 0))}%`,
                }} />
              </div>
              <CardFoot counts={row.counts} status={row.status} dots />
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}

function CardHead({ name, code, oee }) {
  const percent = factorPercent(oee)
  const tone = factorTone(percent)
  return (
    <div className="ov-card-head">
      <h3>{name}</h3>
      <span className={`ov-badge is-${tone}`}>{percentLabel(percent)}</span>
      {code ? <p className="ov-code ss-mono">{code}</p> : null}
    </div>
  )
}

function CardFoot({ counts, status, dots = false }) {
  const output = quantityFigure(counts, 'processed')
  return (
    <div className="ov-card-foot">
      <p>Output {output.primary}</p>
      {dots ? <StatusDots status={status} /> : (
        <p>{status?.running ?? 0} running · {status?.downtime ?? 0} down</p>
      )}
    </div>
  )
}

function StatusDots({ status }) {
  const items = [
    ['running', 'Running', 'good'],
    ['paused', 'Paused', 'warn'],
    ['downtime', 'Down', 'bad'],
    ['idle', 'Idle', 'idle'],
  ]
  return (
    <p className="ov-dots">
      {items.map(([key, label, tone]) => (
        <span key={key}>
          <span className={`ov-dot is-${tone}`} aria-hidden="true" />
          {status?.[key] ?? 0} {label.toLowerCase()}
        </span>
      ))}
    </p>
  )
}
