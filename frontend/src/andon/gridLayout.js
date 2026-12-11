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

export function carouselPages(tiles, perPage) {
  const size = Math.max(1, perPage || 1)
  const pages = []
  for (let i = 0; i < tiles.length; i += size) {
    pages.push(tiles.slice(i, i + size))
  }
  return pages.length ? pages : [[]]
}