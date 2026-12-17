import { useEffect, useState } from 'react'
import AndonSummary from './AndonSummary'
import AndonTile, { tileKey } from './AndonTile'
import { cardsPerPage, carouselGrid, carouselPages, gridColumns } from './gridLayout'

export function SummaryAndGrid({ tiles, summary, options, kiosk }) {
  const cols = gridColumns(tiles.length)
  return (
    <div className="andon-layout andon-layout-summary">
      <AndonSummary summary={summary} />
      <TileGrid tiles={tiles} cols={cols} options={options} kiosk={kiosk} />
    </div>
  )
}

export function GridOnly({ tiles, options, kiosk }) {
  const cols = gridColumns(tiles.length)
  return (
    <div className="andon-layout andon-layout-grid">
      <TileGrid tiles={tiles} cols={cols} options={options} kiosk={kiosk} fill />
    </div>
  )
}

export function FocusCarousel({ tiles, summary, options, kiosk, rotateSeconds }) {
  const perPage = cardsPerPage(options.cards_per_page)
  const pages = carouselPages(tiles, perPage)
  const [index, setIndex] = useState(0)
  const [paused, setPaused] = useState(false)
  // 0 means rotation off; only fall back to 15s when the value is missing or invalid.
  const parsedInterval = Number(rotateSeconds)
  const interval = rotateSeconds === null || rotateSeconds === undefined || rotateSeconds === ''
    || !Number.isFinite(parsedInterval) ? 15 : parsedInterval
  useEffect(() => {
    setIndex(0)
  }, [tiles.length, perPage])
  useEffect(() => {
    if (paused || pages.length <= 1 || interval <= 0) return undefined
    const id = window.setInterval(() => {
      setIndex((current) => (current + 1) % pages.length)
    }, interval * 1000)
    return () => window.clearInterval(id)
  }, [paused, pages.length, interval])
  const page = pages[index] || []
  const { cols, rows } = carouselGrid(perPage, page.length)
  const progress = pages.length <= 1 ? 100 : ((index + 1) / pages.length) * 100
  return (
    <div className="andon-layout andon-layout-carousel">
      <AndonSummary summary={summary} />
      <div
        className="andon-carousel-stage"
        onMouseEnter={() => setPaused(true)}
        onMouseLeave={() => setPaused(false)}
      >
        <div
          className="andon-carousel-grid"
          data-testid="andon-carousel-grid"
          data-per-page={perPage}
          style={{ '--andon-cols': cols, '--andon-rows': rows }}
        >
          {page.map((tile) => (
            <AndonTile key={tileKey(tile)} tile={tile} options={options} kiosk={kiosk} spotlight />
          ))}
        </div>
        {pages.length > 1 && (
          <>
            <div className="andon-carousel-progress" aria-hidden>
              <div style={{ width: `${progress}%` }} />
            </div>
            <div className="andon-carousel-controls">
              <button type="button" onClick={() => setPaused((p) => !p)}>
                {paused ? 'Play' : 'Pause'}
              </button>
              <button type="button" onClick={() => setIndex((i) => (i - 1 + pages.length) % pages.length)}>
                Prev
              </button>
              <button type="button" onClick={() => setIndex((i) => (i + 1) % pages.length)}>
                Next
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function TileGrid({ tiles, cols, options, kiosk, fill = false }) {
  return (
    <div
      className={`andon-grid${fill ? ' is-fill' : ''}`}
      style={{ '--andon-cols': cols }}
      data-testid="andon-grid"
    >
      {tiles.map((tile) => (
        <AndonTile key={tileKey(tile)} tile={tile} options={options} kiosk={kiosk} />
      ))}
    </div>
  )
}