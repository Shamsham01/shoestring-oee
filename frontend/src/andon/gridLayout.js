/** Pick column count so `count` tiles fill the viewport without scrolling. */
export function gridColumns(count) {
  if (count <= 1) return 1
  if (count <= 2) return 2
  if (count <= 4) return 2
  if (count <= 6) return 3
  if (count <= 9) return 3
  if (count <= 12) return 4
  return Math.min(6, Math.ceil(Math.sqrt(count)))
}

export const MIN_CARDS_PER_PAGE = 1
export const MAX_CARDS_PER_PAGE = 24
export const DEFAULT_CARDS_PER_PAGE = 6

/** Clamp a saved cards_per_page value to the allowed range. */
export function cardsPerPage(value) {
  const number = Math.round(Number(value))
  if (!Number.isFinite(number) || number < MIN_CARDS_PER_PAGE) return DEFAULT_CARDS_PER_PAGE
  return Math.min(MAX_CARDS_PER_PAGE, number)
}

/** Columns and rows for one carousel page so perPage cards fill the stage without scrolling. */
export function carouselGrid(perPage, count = perPage) {
  const shown = Math.max(1, Math.min(perPage, count || perPage))
  let cols
  if (shown <= 1) cols = 1
  else if (shown <= 4) cols = 2
  else if (shown <= 9) cols = 3
  else if (shown <= 16) cols = 4
  else cols = 6
  return { cols, rows: Math.max(1, Math.ceil(shown / cols)) }
}

export function carouselPages(tiles, perPage) {
  const size = Math.max(1, perPage || 1)
  const pages = []
  for (let i = 0; i < tiles.length; i += size) {
    pages.push(tiles.slice(i, i + size))
  }
  return pages.length ? pages : [[]]
}