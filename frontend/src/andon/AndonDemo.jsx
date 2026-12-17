import { useEffect, useState } from 'react'
import { factorPercent, percentLabel } from '../dashboard/metrics'
import AndonSummary from './AndonSummary'
import AndonTile, { tileKey } from './AndonTile'
import { cardsPerPage, carouselGrid, carouselPages } from './gridLayout'

export function LossTicker({ losses }) {
  const [index, setIndex] = useState(0)
  useEffect(() => {
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    let id
    const sync = () => {
      window.clearInterval(id)
      if (!motion?.matches) id = window.setInterval(() => setIndex((i) => 1 - i), 6000)
    }
    sync()
    motion?.addEventListener?.('change', sync)
    return () => {
      window.clearInterval(id)
      motion?.removeEventListener?.('change', sync)
    }
  }, [])
  return (
    <aside className="andon-ticker" data-testid="andon-loss-ticker" aria-label="Today's top losses">
      {[['Downtime', losses.downtime, 'min'], ['Scrap / rework', losses.scrap_rework, 'pcs']]
        .map(([label, rows, unit], i) => (
          <div key={label} className={i === index ? 'is-ticker-active' : ''}>
            <strong>{label}</strong>
            {(rows || []).length === 0 ? <span>No recorded losses</span>
              : rows.map((row) => <span key={row.id}>{row.name}: <b>{row.value} {unit}</b></span>)}
          </div>
        ))}
    </aside>
  )
}

export function DemoPages({ tiles, summary, options, kiosk, live }) {
  const perPage = cardsPerPage(options.cards_per_page)
  const grids = options.page_cells === false ? [] : carouselPages(tiles, perPage)
  const pages = [
    ...grids.map((group, i) => ({
      key: `cells-${i}`, name: 'Cell grid', seconds: options.cells_dwell, group,
    })),
    ...(options.page_oee === false ? [] : [
      { key: 'oee', name: 'Hourly shift OEE', seconds: options.oee_dwell },
    ]),
    ...(options.page_pareto === false ? [] : [
      { key: 'pareto', name: 'Today’s loss Paretos', seconds: options.pareto_dwell },
    ]),
  ]
  const [index, setIndex] = useState(0)
  const [paused, setPaused] = useState(false)
  const page = pages[index % pages.length]
  useEffect(() => {
    if (!page || paused || pages.length < 2) return undefined
    const id = window.setTimeout(
      () => setIndex((i) => (i + 1) % pages.length), (page.seconds || 15) * 1000,
    )
    return () => window.clearTimeout(id)
  }, [page?.key, page?.seconds, paused, pages.length, index])
  if (!page) return null
  const { cols, rows } = carouselGrid(perPage, page.group?.length || 0)
  return (
    <section className="andon-demo-pages" aria-label="TV pages">
      <AndonSummary summary={summary} />
      <div className="andon-demo-stage" data-testid="andon-demo-page" data-page={page.key}>
        {page.group && (
          <div className="andon-carousel-grid" data-testid="andon-carousel-grid"
            data-per-page={perPage} style={{ '--andon-cols': cols, '--andon-rows': rows }}>
            {page.group.map((tile) => (
              <AndonTile key={tileKey(tile)} tile={tile} options={options} kiosk={kiosk} spotlight />
            ))}
          </div>
        )}
        {page.key === 'oee' && <ShiftTrend points={live.shift_trend || []} />}
        {page.key === 'pareto' && <Paretos charts={live.demo_paretos || {}} />}
      </div>
      <div className="andon-carousel-controls andon-demo-controls">
        <span>{page.name} · {index % pages.length + 1} / {pages.length}</span>
        {pages.length > 1 && <>
          <button type="button" onClick={() => setPaused((value) => !value)}>
            {paused ? 'Play pages' : 'Pause pages'}
          </button>
          <button type="button" onClick={() => setIndex((i) => (i + 1) % pages.length)}>
            Next page
          </button>
        </>}
      </div>
    </section>
  )
}

function ShiftTrend({ points }) {
  if (!points.some((point) => factorPercent(point.oee) != null)) {
    return <p className="andon-demo-empty">No shift OEE available yet</p>
  }
  return (
    <div className="andon-demo-charts">
      <section>
        <h2>Hourly shift OEE</h2>
        <ul className="andon-trend">
          {points.map((point) => {
            const value = factorPercent(point.oee)
            return (
              <li key={point.start}>
                <strong>{percentLabel(value)}</strong>
                <div className="andon-trend-axis" aria-hidden="true">
                  {value != null && <div style={{ height: `${Math.min(100, Math.max(0, value))}%` }} />}
                </div>
                <span>{point.label}</span>
              </li>
            )
          })}
        </ul>
      </section>
    </div>
  )
}

function Paretos({ charts }) {
  return (
    <div className="andon-demo-charts">
      {[['Downtime', 'downtime', 'min'], ['Scrap', 'scrap', 'pcs'], ['Rework', 'rework', 'pcs']]
        .map(([label, key, unit]) => (
          <section key={key}>
            <h2>{label}</h2>
            {!charts[key]?.rows?.length ? <p>No recorded losses</p> : (
              <ol className="andon-demo-pareto">
                {charts[key].rows.map((row) => (
                  <li key={row.id}>
                    <div><span>{row.name}</span><strong>{row.value} {unit}</strong></div>
                    <progress max={100} value={row.percent} aria-label={`${row.name} share`} />
                  </li>
                ))}
              </ol>
            )}
          </section>
        ))}
    </div>
  )
}
