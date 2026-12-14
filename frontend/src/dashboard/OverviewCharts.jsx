import { quantityWithUnit } from '../lib/uom'
import { percentLabel, factorPercent } from './metrics'
import ParetoChart from './ParetoChart'

export default function OverviewCharts({ charts }) {
  const trend = charts?.trend || []
  const paretos = charts?.paretos || {}
  return (
    <section className="ov-charts" aria-labelledby="charts-heading">
      <h2 id="charts-heading">Trend and losses</h2>
      <p className="ov-note">
        {charts?.scope?.name || 'This selection'}. Each point is the OEE engine for that slice.
        Scrap, rework, and recorded downtime below use the same period.
      </p>
      {charts?.empty_reason_label ? (
        <p role="status">Not available. {charts.empty_reason_label}</p>
      ) : null}
      <Trend trend={trend} />
      <div className="ov-losses">
        <ParetoChart
          title="Scrap by reason"
          unit="quantity"
          series={paretos.scrap}
          empty="No scrap in this period."
          testId="pareto-scrap"
          tone="scrap"
        />
        <ParetoChart
          title="Rework by reason"
          unit="quantity"
          series={paretos.rework}
          empty="No rework in this period."
          testId="pareto-rework"
          tone="rework"
        />
        <ParetoChart
          title="Downtime by reason"
          unit="minutes"
          series={paretos.downtime}
          empty="No downtime in this period."
          testId="pareto-downtime"
          tone="downtime"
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

function outputText(output) {
  if (!output) return '0'
  if (output.mixed_units) {
    return (output.by_unit || []).map((row) => quantityWithUnit(row.quantity, row.unit)).join(' · ') || 'Mixed units'
  }
  if (output.quantity == null) return 'Not available'
  return quantityWithUnit(output.quantity, output.unit_of_measure || 'pcs')
}

