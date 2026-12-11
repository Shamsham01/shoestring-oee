import { quantityWithUnit } from '../lib/uom'
import { percentLabel, factorPercent } from './metrics'

export default function OverviewCharts({ charts }) {
  const trend = charts?.trend || []
  const losses = charts?.losses || {}
  const downtime = [...(losses.downtime_by_reason || [])].sort((a, b) => b.seconds - a.seconds)
  const scrap = [...(losses.scrap_by_reason || [])].sort((a, b) => b.quantity - a.quantity)
  const maxDown = Math.max(1, ...downtime.map((row) => row.seconds || 0))
  const maxScrap = Math.max(1, ...scrap.map((row) => row.quantity || 0))
  return (
    <section className="ov-charts" aria-labelledby="charts-heading">
      <h2 id="charts-heading">Trend and losses</h2>
      <p className="ov-note">
        {charts?.scope?.name || 'This selection'}. Each point is the OEE engine for that slice.
        Recorded downtime and scrap are counts, not an Availability figure.
      </p>
      {charts?.empty_reason_label ? (
        <p role="status">Not available. {charts.empty_reason_label}</p>
      ) : null}
      <Trend trend={trend} />
      <div className="ov-losses">
        <Pareto
          title="Recorded downtime by reason"
          empty="No recorded downtime in this period."
          rows={downtime}
          max={maxDown}
          widthOf={(row) => row.seconds}
          valueOf={(row) => formatSeconds(row.seconds)}
          tone="bad"
        />
        <Pareto
          title="Recorded scrap by reason"
          empty="No recorded scrap in this period."
          rows={scrap}
          max={maxScrap}
          widthOf={(row) => row.quantity}
          valueOf={(row) => String(row.quantity)}
          tone="warn"
        />
      </div>
    </section>
  )
}

function Trend({ trend }) {
  const width = 640
  const height = 220
  const padLeft = 36
  const padBottom = 36
  const padTop = 16
  const inner = width - padLeft - 12
  const plot = height - padBottom - padTop
  const slot = trend.length ? inner / trend.length : inner
  return (
    <figure className="ov-trend">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby="overview-trend-title">
        <title id="overview-trend-title">Hourly OEE and output</title>
        {[0, 50, 100].map((mark) => {
          const y = padTop + plot - (plot * mark) / 100
          return (
            <g key={mark}>
              <line x1={padLeft} x2={width - 8} y1={y} y2={y} className="ov-chart-grid" />
              <text x={padLeft - 8} y={y + 4} className="ov-chart-axis" textAnchor="end">{mark}</text>
            </g>
          )
        })}
        {trend.map((point, index) => {
          const percent = factorPercent(point.oee)
          const available = percent != null
          const barHeight = available ? Math.max(4, (plot * Math.min(100, percent)) / 100) : 8
          const x = padLeft + index * slot + slot * 0.18
          const barWidth = Math.max(8, slot * 0.64)
          const y = padTop + plot - barHeight
          return (
            <g key={`${point.start}-${point.label}`}>
              <rect
                x={x}
                y={y}
                width={barWidth}
                height={barHeight}
                rx="4"
                className={available ? 'ov-chart-bar' : 'ov-chart-bar is-missing'}
              >
                <title>{`${point.label}: ${percentLabel(percent)}. Output ${outputText(point.output)}`}</title>
              </rect>
              <text x={x + barWidth / 2} y={height - 12} className="ov-chart-axis" textAnchor="middle">
                {point.label}
              </text>
            </g>
          )
        })}
      </svg>
      <div className="ov-table-wrap" tabIndex={0}>
        <table className="ov-table">
          <caption>OEE and output for each slice. A missing OEE is not shown as 0%.</caption>
          <thead>
            <tr>
              <th scope="col">Period</th>
              <th scope="col">OEE</th>
              <th scope="col">Output</th>
            </tr>
          </thead>
          <tbody>
            {trend.length === 0 ? (
              <tr><td colSpan={3}>Not available</td></tr>
            ) : trend.map((point) => (
              <tr key={`${point.start}-row`}>
                <th scope="row">{point.label}</th>
                <td>{percentLabel(factorPercent(point.oee))}</td>
                <td>{outputText(point.output)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

function Pareto({ title, empty, rows, max, widthOf, valueOf, tone }) {
  const heading = title.toLowerCase().replace(/[^a-z]+/g, '-')
  return (
    <section aria-labelledby={heading}>
      <h3 id={heading}>{title}</h3>
      {rows.length === 0 ? <p>{empty}</p> : (
        <ul className="ov-bars">
          {rows.map((row) => (
            <li key={row.id || row.name}>
              <span>{row.name}</span>
              <span className="ov-track" aria-hidden="true">
                <span
                  className={`ov-fill is-${tone}`}
                  style={{ inlineSize: `${(100 * widthOf(row)) / max}%` }}
                />
              </span>
              <span className="ss-mono">{valueOf(row)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function outputText(output) {
  if (!output) return '0'
  if (output.mixed_units) {
    return (output.by_unit || []).map((row) => quantityWithUnit(row.quantity, row.unit)).join(' · ') || 'Mixed units'
  }
  if (output.quantity == null) return 'Not available'
  return quantityWithUnit(output.quantity, output.unit_of_measure || 'pcs')
}

function formatSeconds(seconds) {
  const whole = Math.max(0, Math.trunc(seconds || 0))
  if (whole < 60) return `${whole} s`
  const minutes = Math.floor(whole / 60)
  const rest = whole % 60
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`
}
