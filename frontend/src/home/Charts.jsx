import Figure from './Figure'
import { ratioText } from './format'

export function TrendChart({ points }) {
  const width = 640
  const height = 220
  const padLeft = 36
  const padBottom = 36
  const padTop = 16
  const inner = width - padLeft - 12
  const plot = height - padBottom - padTop
  const slot = points.length ? inner / points.length : inner
  const described = points.map((point) => {
    const text = ratioText(point.oee)
    return `${point.label}: ${text.primary}${text.detail ? `, ${text.detail}` : ''}`
  }).join('. ')
  return (
    <figure className="home-chart">
      <svg role="img" viewBox={`0 0 ${width} ${height}`} aria-labelledby="oee-trend-title oee-trend-desc">
        <title id="oee-trend-title">OEE trend</title>
        <desc id="oee-trend-desc">{described || 'No OEE trend for this period.'}</desc>
        {[0, 50, 100].map((mark) => {
          const y = padTop + plot - (plot * mark) / 100
          return (
            <g key={mark}>
              <line x1={padLeft} x2={width - 8} y1={y} y2={y} className="home-chart-grid" />
              <text x={padLeft - 8} y={y + 4} className="home-chart-axis" textAnchor="end">{mark}</text>
            </g>
          )
        })}
        {points.map((point, index) => {
          const text = ratioText(point.oee)
          const available = text.kind === 'value'
          const percent = available
            ? Math.min(100, (100 * point.oee.numerator) / point.oee.denominator)
            : 0
          const barHeight = available ? Math.max(4, (plot * percent) / 100) : 10
          const x = padLeft + index * slot + slot * 0.2
          const barWidth = Math.max(8, slot * 0.6)
          const y = padTop + plot - barHeight
          return (
            <g key={`${point.start}-${point.label}`}>
              <rect
                x={x}
                y={y}
                width={barWidth}
                height={barHeight}
                rx="4"
                className={available ? 'home-chart-bar' : 'home-chart-bar is-missing'}
              >
                <title>{`${point.label}: ${text.primary}${text.detail ? ` (${text.detail})` : ''}`}</title>
              </rect>
              <text x={x + barWidth / 2} y={height - 12} className="home-chart-axis" textAnchor="middle">
                {point.label}
              </text>
            </g>
          )
        })}
      </svg>
      <figcaption className="visually-hidden">OEE for each part of the period. Missing inputs are not shown as 0%.</figcaption>
      <div className="home-table-wrap" tabIndex={0} role="region" aria-labelledby="oee-trend-caption">
        <table className="home-table">
          <caption id="oee-trend-caption">OEE trend</caption>
          <thead>
            <tr><th scope="col">Period</th><th scope="col">OEE</th></tr>
          </thead>
          <tbody>
            {points.length === 0 ? (
              <tr><td colSpan={2}>Not available<span className="home-missing-detail">No planned production time</span></td></tr>
            ) : points.map((point) => (
              <tr key={`${point.start}-row`}>
                <th scope="row" data-label="Period">{point.label}</th>
                <td data-label="OEE"><Figure figure={ratioText(point.oee)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

export function LossChart({ losses }) {
  const downtime = losses?.downtime_by_reason ?? []
  const scrap = losses?.scrap_by_reason ?? []
  const maxDown = Math.max(1, ...downtime.map((row) => row.seconds))
  const maxScrap = Math.max(1, ...scrap.map((row) => row.quantity))
  return (
    <div className="home-losses">
      <section aria-labelledby="loss-downtime">
        <h3 id="loss-downtime">Recorded downtime by reason</h3>
        <p className="home-note">{losses?.note}</p>
        {downtime.length === 0 ? <p>No recorded downtime in this period.</p> : (
          <ul className="home-bars">
            {downtime.map((row) => (
              <li key={row.id || row.name}>
                <span>{row.name}</span>
                <span className="home-bar-track" aria-hidden="true">
                  <span className="home-bar-fill" style={{ width: `${(100 * row.seconds) / maxDown}%` }} />
                </span>
                <span className="ss-mono">{formatSeconds(row.seconds)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="loss-scrap">
        <h3 id="loss-scrap">Recorded scrap by reason</h3>
        {scrap.length === 0 ? <p>No recorded scrap in this period.</p> : (
          <ul className="home-bars">
            {scrap.map((row) => (
              <li key={row.id || row.name}>
                <span>{row.name}</span>
                <span className="home-bar-track" aria-hidden="true">
                  <span className="home-bar-fill is-scrap" style={{ width: `${(100 * row.quantity) / maxScrap}%` }} />
                </span>
                <span className="ss-mono">{row.quantity}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

function formatSeconds(seconds) {
  const whole = Math.max(0, Math.trunc(seconds || 0))
  if (whole < 60) return `${whole} s`
  const minutes = Math.floor(whole / 60)
  const rest = whole % 60
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`
}
