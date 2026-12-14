function formatShare(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '0%'
  const rounded = Math.round(number * 10) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

function formatValue(value, unit) {
  const number = Number(value) || 0
  if (unit === 'minutes') {
    const rounded = Math.round(number * 10) / 10
    const shown = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)
    return `${shown} min`
  }
  return String(number)
}

function tip(row, unit) {
  return `${row.name}: ${formatValue(row.value, unit)} (${formatShare(row.percent)})`
}

function shortName(name) {
  if (!name || name.length <= 12) return name || ''
  return `${name.slice(0, 11)}…`
}

export default function ParetoChart({ title, unit, series, empty, testId, tone }) {
  const rows = series?.rows || []
  const headingId = `${testId}-heading`
  return (
    <section className="ov-pareto" aria-labelledby={headingId} data-testid={testId}>
      <h3 id={headingId}>{title}</h3>
      <p className="ov-pareto-unit">{unit === 'minutes' ? 'Minutes' : 'Quantity'}</p>
      {rows.length === 0 ? (
        <p className="ov-pareto-empty" role="status">{empty}</p>
      ) : (
        <>
          <Chart rows={rows} unit={unit} tone={tone} />
          <table className="visually-hidden" aria-label={title}>
            <caption>{title}. {unit === 'minutes' ? 'Minutes' : 'Quantity'}, share, and cumulative share.</caption>
            <thead>
              <tr>
                <th scope="col">Reason</th>
                <th scope="col">{unit === 'minutes' ? 'Minutes' : 'Quantity'}</th>
                <th scope="col">Share</th>
                <th scope="col">Cumulative</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id || row.name}>
                  <th scope="row">{row.name}</th>
                  <td>{formatValue(row.value, unit)}</td>
                  <td>{formatShare(row.percent)}</td>
                  <td>{formatShare(row.cumulative_percent)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}

function Chart({ rows, unit, tone }) {
  const width = 480
  const height = 210
  const padLeft = 28
  const padRight = 36
  const padTop = 16
  const padBottom = 52
  const plotW = width - padLeft - padRight
  const plotH = height - padTop - padBottom
  const maxValue = Math.max(1, ...rows.map((row) => Number(row.value) || 0))
  const slot = plotW / rows.length
  const barWidth = Math.max(8, slot * 0.62)
  const line = rows.map((row, index) => {
    const cx = padLeft + index * slot + slot / 2
    const share = Math.min(100, Number(row.cumulative_percent) || 0)
    const cy = padTop + plotH - (plotH * share) / 100
    return `${cx},${cy}`
  }).join(' ')
  const refY = padTop + plotH * 0.2
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="ov-pareto-chart" aria-hidden="true">
      <line x1={padLeft} x2={width - padRight} y1={refY} y2={refY} className="ov-pareto-ref" />
      <text x={width - padRight + 4} y={refY + 3} className="ov-chart-axis">80%</text>
      {rows.map((row, index) => {
        const value = Number(row.value) || 0
        const barHeight = Math.max(2, (plotH * value) / maxValue)
        const x = padLeft + index * slot + (slot - barWidth) / 2
        const y = padTop + plotH - barHeight
        const labelX = padLeft + index * slot + slot / 2
        return (
          <g key={row.id || row.name}>
            <rect
              x={x}
              y={y}
              width={barWidth}
              height={barHeight}
              rx="3"
              className={`ov-chart-bar is-${tone}`}
            >
              <title>{tip(row, unit)}</title>
            </rect>
            <text
              x={labelX}
              y={padTop + plotH + 14}
              className="ov-chart-axis"
              textAnchor="end"
              transform={`rotate(-40 ${labelX} ${padTop + plotH + 14})`}
            >
              {shortName(row.name)}
            </text>
          </g>
        )
      })}
      <polyline points={line} className="ov-pareto-line" />
      {rows.map((row, index) => {
        const cx = padLeft + index * slot + slot / 2
        const share = Math.min(100, Number(row.cumulative_percent) || 0)
        const cy = padTop + plotH - (plotH * share) / 100
        return (
          <circle key={`${row.id || row.name}-dot`} cx={cx} cy={cy} r="3" className="ov-pareto-dot">
            <title>{tip(row, unit)}</title>
          </circle>
        )
      })}
    </svg>
  )
}
