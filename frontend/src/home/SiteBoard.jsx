import { useState } from 'react'
import { Link } from 'react-router-dom'
import Figure from './Figure'
import { countWithUnit } from '../lib/uom'
import { costText, durationText, ratioText } from './format'

export default function SiteBoard({ body, measure, onDrill }) {
  const view = viewModel(body)
  return (
    <div className="site-board">
      <KpiStrip view={view} periodLabel={body?.period?.label} />
      <HourlyPace series={body?.hourly} />
      <HierarchyTable body={body} measure={measure} onDrill={onDrill} />
    </div>
  )
}

function viewModel(body) {
  const summary = body?.summary
  const totals = body?.totals
  return {
    oee: summary?.oee || totals?.oee,
    availability: summary?.availability || totals?.availability,
    performance: summary?.performance || totals?.performance,
    quality: summary?.quality || totals?.quality,
    good: summary?.good_output || totals?.counts,
    sales: summary?.sales_value || totals?.costs?.potential_sales,
    margin: summary?.gross_margin || null,
    scrap: summary?.scrap_cost || totals?.costs?.scrap_cost,
    manning: summary?.manning || null,
    coverage: summary?.coverage || null,
  }
}

function KpiStrip({ view, periodLabel }) {
  const priced = view.coverage?.products_priced
  const costed = view.coverage?.products_costed
  const manned = view.coverage?.standard_manning
  const priceBadge = coverageBadge(priced, 'products priced')
  const costBadge = coverageBadge(costed, 'products costed')
  const manBadge = coverageBadge(manned, 'workstations with standard manning')
  return (
    <section className="kpi-strip" aria-label="Site efficiency and profitability" data-testid="kpi-strip">
      <article className="kpi-card" data-testid="site-kpi-oee">
        <p className="kpi-kicker">{periodLabel || 'Period'} · Site OEE</p>
        <Figure figure={ratioText(view.oee)} />
        <div className="kpi-factors" aria-label="Availability, performance, and quality">
          <FactorBar label="A" factor={view.availability} />
          <FactorBar label="P" factor={view.performance} />
          <FactorBar label="Q" factor={view.quality} />
        </div>
      </article>
      <article className="kpi-card" data-testid="site-kpi-output">
        <p className="kpi-kicker">Good output</p>
        <Figure figure={countWithUnit(view.good, 'output')} />
      </article>
      <article className="kpi-card" data-testid="site-kpi-sales">
        <p className="kpi-kicker">Sales value</p>
        <Figure figure={costText(view.sales)} />
        <dl className="kpi-sub">
          <div>
            <dt>Margin</dt>
            <dd><Figure figure={costText(view.margin)} /></dd>
          </div>
          <div>
            <dt>Scrap cost</dt>
            <dd><Figure figure={costText(view.scrap)} /></dd>
          </div>
        </dl>
        {(priceBadge || costBadge) && (
          <p className="kpi-badge">{[priceBadge, costBadge].filter(Boolean).join(' · ')}</p>
        )}
      </article>
      <article className="kpi-card" data-testid="site-kpi-manning">
        <p className="kpi-kicker">Manning</p>
        <ManningFigures manning={view.manning} />
        {manBadge && <p className="kpi-badge">{manBadge}</p>}
      </article>
    </section>
  )
}

function coverageBadge(pair, label) {
  if (!pair || !pair.total || pair.configured >= pair.total) return ''
  return `${pair.configured}/${pair.total} ${label}`
}

function FactorBar({ label, factor }) {
  const text = ratioText(factor)
  const known = text.kind === 'value' && factor?.denominator
  const percent = known
    ? Math.max(0, Math.min(100, (100 * factor.numerator) / factor.denominator))
    : 0
  return (
    <div className="factor-mini">
      <span className="factor-mini-label">{label}</span>
      <span className="factor-track" aria-hidden="true">
        <span className="factor-fill" style={{ width: `${percent}%` }} />
      </span>
      <span className="factor-mini-value">{text.primary}</span>
    </div>
  )
}

function ManningFigures({ manning }) {
  const efficiency = ratioText(manning?.labour_efficiency)
  return (
    <dl className="kpi-sub kpi-manning">
      <div>
        <dt>Active</dt>
        <dd>{manning?.active == null ? '—' : manning.active}</dd>
      </div>
      <div>
        <dt>Actual</dt>
        <dd>{manning?.actual ?? '—'}</dd>
      </div>
      <div>
        <dt>Standard</dt>
        <dd>{manning?.standard ?? '—'}</dd>
      </div>
      <div>
        <dt>Labour efficiency</dt>
        <dd><Figure figure={efficiency} /></dd>
      </div>
    </dl>
  )
}

export function HourlyPace({ series }) {
  const points = series?.points || []
  const grain = series?.grain === 'day' ? 'day' : 'hour'
  const title = grain === 'day' ? 'Daily performance' : 'Hourly performance'
  const anchor = series?.anchor_label
  return (
    <section className="home-card pace-card" aria-labelledby="hourly-pace-title" data-testid="hourly-pace">
      <div className="pace-head">
        <h2 id="hourly-pace-title">{title}</h2>
        <p className="home-note">
          {anchor
            ? `Anchored to the first shift start at ${anchor}.`
            : 'Anchored to the first shift start for this period.'}
          {' '}
          Green is on or above target. Red is below target. Teal is target learning, or no target.
        </p>
      </div>
      {points.length === 0 && (
        <p className="home-note">
          {series?.reason_label
            ? `No hourly pace for this period. ${series.reason_label}.`
            : 'No hourly pace for this period.'}
        </p>
      )}
      {points.length > 0 && (
        <div className="pace-chart" role="list" aria-label={title}>
          {points.map((point) => (
            <PaceBar key={`${point.start}-${point.label}`} point={point} />
          ))}
        </div>
      )}
    </section>
  )
}

function PaceBar({ point }) {
  const good = Number(point.good) || 0
  const target = point.target == null ? null : Number(point.target)
  const scale = Math.max(good, target || 0, 1)
  const height = Math.max(8, Math.round((good / scale) * 100))
  const downtime = durationText(point.downtime_seconds, '')
  const tip = [
    point.label,
    `${point.good} good`,
    point.target == null ? 'no target' : `target ${point.target}`,
    `${point.scrap} scrap`,
    `downtime ${downtime.primary}`,
  ].join(', ')
  return (
    <div className="pace-col" role="listitem">
      <div
        className={`pace-bar is-${point.status || 'learning'}`}
        tabIndex={0}
        style={{ height: `${point.status === 'learning' && good === 0 ? 28 : height}%` }}
        aria-label={tip}
        data-status={point.status || 'learning'}
      >
        <span className="pace-tip" role="tooltip">{tip}</span>
      </div>
      {target != null && target > 0 && (
        <span
          className="pace-target"
          style={{ bottom: `${Math.max(0, Math.min(100, (target / scale) * 100))}%` }}
          aria-hidden="true"
        />
      )}
      <span className="pace-label">{point.label}</span>
    </div>
  )
}

function HierarchyTable({ body, measure, onDrill }) {
  const root = hierarchyOf(body)
  const rootId = String(root?.id || root?.name || 'site')
  const [open, setOpen] = useState(null)
  const expanded = open?.rootId === rootId ? open.ids : new Set([rootId])
  const columns = columnsFor(measure)
  const flat = root ? visibleRows(root, expanded, 0) : []

  function toggle(id) {
    const next = new Set(expanded)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setOpen({ rootId, ids: next })
  }

  return (
    <section className="home-card hierarchy-card" aria-labelledby="hierarchy-title">
      <h2 id="hierarchy-title">Site, department, area, production cell, workstation</h2>
      <div className="home-table-wrap" tabIndex={0} role="region" aria-labelledby="home-caption">
        <table className="home-table" data-testid="hierarchy-table">
          <caption id="home-caption">
            {body?.period?.label} across the site hierarchy.
            {measure === 'cost' ? ' Costs are blank when a price is not set.' : ''}
            {' '}
            A missing input is not shown as zero.
          </caption>
          <thead>
            <tr>
              <th scope="col">Name</th>
              {columns.map((column) => <th scope="col" key={column.key}>{column.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {flat.length === 0 && (
              <tr>
                <td colSpan={columns.length + 1}>Nothing is recorded in this group.</td>
              </tr>
            )}
            {flat.map(({ node, depth }) => (
              <tr key={`${node.kind}-${node.id || node.name}`} className={depth === 0 ? 'home-total' : undefined}>
                <th scope="row" data-label="Name" style={{ paddingInlineStart: `${0.85 + depth * 1.15}rem` }}>
                  <NameCell
                    node={node}
                    expanded={expanded}
                    onToggle={toggle}
                    onDrill={onDrill}
                  />
                </th>
                {columns.map((column) => (
                  <td key={column.key} data-label={column.label}>
                    <Figure figure={column.figure(node)} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function hierarchyOf(body) {
  if (!body) return null
  if (body.hierarchy) return body.hierarchy
  if (!body.totals && !(body.rows || []).length) return null
  const totals = body.totals || {}
  return {
    kind: 'site',
    id: totals.id || 'site',
    name: totals.name || 'Site',
    code: totals.code || '',
    children: body.rows || [],
    ...totals,
  }
}

function visibleRows(node, open, depth) {
  const id = String(node.id || node.name)
  const rows = [{ node, depth }]
  if (node.children?.length && open.has(id)) {
    for (const child of node.children) rows.push(...visibleRows(child, open, depth + 1))
  }
  return rows
}

function NameCell({ node, expanded, onToggle, onDrill }) {
  const id = String(node.id || node.name)
  if (node.kind === 'cell') {
    return (
      <>
        <button type="button" className="home-drill" aria-expanded={expanded.has(id)}
          onClick={() => onToggle(id)} aria-label={`Workstations in ${node.name}`}>
          {expanded.has(id) ? '▾' : '▸'}
        </button>{' '}
        <Link to={`/operator?cell=${node.id}`}>{node.name}</Link>
      </>
    )
  }
  if (node.children?.length) {
    const isOpen = expanded.has(id)
    return (
      <button
        type="button"
        className="home-drill"
        aria-expanded={isOpen}
        onClick={() => onToggle(id)}
      >
        <span aria-hidden="true">{isOpen ? '▾ ' : '▸ '}</span>
        {node.name}
      </button>
    )
  }
  if (node.kind === 'workstation' && node.workstation) {
    return (
      <Link
        to={node.production_cell_id
          ? `/operator?cell=${node.production_cell_id}&station=${node.id}`
          : `/operator?station=${node.id}`}
        className="ss-mono"
      >
        {node.name}
      </Link>
    )
  }
  if (node.kind === 'department' || node.kind === 'area') {
    return (
      <button type="button" className="home-drill" onClick={() => onDrill(node)}>
        {node.name}
      </button>
    )
  }
  return node.name
}

function manningFigure(node) {
  const manning = node.manning
  if (!manning || (manning.actual == null && manning.standard == null && manning.active == null)) {
    return { kind: 'missing', primary: '—', detail: '' }
  }
  const actual = manning.actual ?? '—'
  const standard = manning.standard ?? '—'
  return { kind: 'value', primary: `${actual} / ${standard}`, detail: '' }
}

function columnsFor(measure) {
  if (measure === 'percent') {
    return [
      ['oee', 'OEE', (row) => ratioText(row.oee)],
      ['availability', 'Availability', (row) => ratioText(row.availability)],
      ['performance', 'Performance', (row) => ratioText(row.performance)],
      ['quality', 'Quality', (row) => ratioText(row.quality)],
      ['scrap_percent', 'Scrap', (row) => ratioText(row.scrap_percent)],
    ].map(([key, label, figure]) => ({ key, label, figure }))
  }
  if (measure === 'cost') {
    return [
      ['sales_value', 'Sales value', (row) => costText(row.sales_value || row.costs?.potential_sales)],
      ['gross_margin', 'Margin', (row) => costText(row.gross_margin)],
      ['scrap_cost', 'Scrap cost', (row) => costText(row.costs?.scrap_cost)],
      ['downtime_cost', 'Downtime cost', (row) => costText(row.costs?.downtime_cost)],
    ].map(([key, label, figure]) => ({ key, label, figure }))
  }
  return [
    ['output', 'Good output', (row) => countWithUnit(row.good_output || row.counts, 'output')],
    ['scrap', 'Scrap', (row) => countWithUnit(row.counts, 'scrap')],
    ['downtime', 'Downtime', (row) => durationText(row.counts?.downtime_seconds, row.counts?.reason_label)],
    ['manning', 'Manning', manningFigure],
  ].map(([key, label, figure]) => ({ key, label, figure }))
}
