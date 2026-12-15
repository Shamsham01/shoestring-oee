import { factorPercent, percentLabel } from '../dashboard/metrics'

export default function AndonSummary({ summary }) {
  if (!summary) return null
  const status = summary.status || {}
  const oee = percentLabel(factorPercent(summary.oee))
  const processed = summary.processed
  const planned = summary.planned
  const uom = summary.unit_of_measure || 'pcs'
  const qtyLabel = processed != null && planned != null
    ? `${processed} / ${planned} ${uom}`
    : 'Not available'
  return (
    <div className="andon-ribbon" data-testid="andon-summary">
      <ul className="andon-ribbon-metrics">
        <li>
          <span className="andon-ribbon-label">Scope OEE</span>
          <span className="andon-ribbon-value">{oee}</span>
        </li>
        <li>
          <span className="andon-ribbon-label">Running</span>
          <span className="andon-ribbon-value is-good">{status.RUNNING ?? 0}</span>
        </li>
        <li>
          <span className="andon-ribbon-label">Down</span>
          <span className="andon-ribbon-value is-bad">{status.DOWNTIME ?? 0}</span>
        </li>
        <li>
          <span className="andon-ribbon-label">Idle</span>
          <span className="andon-ribbon-value">{status.IDLE ?? 0}</span>
        </li>
        <li>
          <span className="andon-ribbon-label">Processed</span>
          <span className="andon-ribbon-value">{qtyLabel}</span>
        </li>
        {summary.shift_target && (
          <li>
            <span className="andon-ribbon-label">
              Shift target ({summary.shift_target.covered}/{summary.shift_target.locations} locations)
            </span>
            <span className="andon-ribbon-value">
              {summary.shift_target.produced} / {summary.shift_target.planned} {summary.shift_target.unit}
            </span>
          </li>
        )}
      </ul>
      {(summary.active_stops ?? 0) > 0 && (
        <p className="andon-stops-pill" role="status">
          {summary.active_stops} active stop{summary.active_stops === 1 ? '' : 's'}
        </p>
      )}
    </div>
  )
}