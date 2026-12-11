const DISPLAY_LIMIT = 5

export function groupParetoRows(rows, { valueKey, countKey = 'count' }) {
  const uncoded = rows.filter((row) => row.uncoded)
  const coded = rows.filter((row) => !row.uncoded)
  const sorted = [...coded].sort((left, right) => (
    (right[valueKey] || 0) - (left[valueKey] || 0) || left.name.localeCompare(right.name)
  ))
  const top = sorted.slice(0, DISPLAY_LIMIT)
  const rest = sorted.slice(DISPLAY_LIMIT)
  const display = [...uncoded, ...top]
  if (rest.length > 0) {
    display.push({
      id: '__other__',
      name: `Other (+${rest.length})`,
      other: true,
      uncoded: false,
      [valueKey]: rest.reduce((sum, row) => sum + (row[valueKey] || 0), 0),
      [countKey]: rest.reduce((sum, row) => sum + (row[countKey] || 0), 0),
    })
  }
  return display
}

export function barScale(rows, valueKey) {
  const max = Math.max(1, ...rows.map((row) => row[valueKey] || 0))
  return (value) => Math.max(4, Math.round(((value || 0) / max) * 100))
}