import { expect, test } from '@playwright/test'
import { asOperator } from '../lib/operator.js'

// Laptop widths used to collapse the four TODAY cards into one full-width
// column. 1024 stays 4-up, 768 is 2×2, and 390 is the only stacked layout.
const WIDTHS = [
  { width: 1024, height: 800, columns: 4, rows: 1 },
  { width: 768, height: 1024, columns: 2, rows: 2 },
  { width: 390, height: 844, columns: 1, rows: 4 },
]

const LONG_NOTE = 'Job J1: 34 processed, 12 first-pass good, 18 first-pass scrap, 4 rework required (2 rework accepted, 1 rework scrap). Those quality records do not add up. Fix the quality records on job J1.'

async function openAnalytics(page) {
  await asOperator(page)
  await page.getByRole('tab', { name: 'Workstation Analytics' }).click()
  await expect(page.getByTestId('ws-kpi')).toBeVisible()
  await expect(page.getByTestId('ws-oee')).toBeVisible()
}

async function measure(page) {
  return page.getByTestId('ws-kpi').evaluate((root, longNote) => {
    const cells = [...root.querySelectorAll('.ws-kpi-cell')]
    cells.forEach((cell, index) => {
      const strong = cell.querySelector('strong')
      if (strong) strong.textContent = index === 0 ? 'Not available' : '100.2%'
      const copy = cell.querySelector('.ws-kpi-copy')
      let note = cell.querySelector('.ws-kpi-note')
      if (!note && copy) {
        note = document.createElement('p')
        note.className = 'ws-kpi-note'
        copy.append(note)
      }
      if (note) {
        note.textContent = index === cells.length - 1
          ? longNote
          : '14 ideal min in 14 operating min'
      }
    })
    const tops = cells.map((cell) => Math.round(cell.getBoundingClientRect().top))
    const rowTops = []
    for (const top of tops) {
      if (!rowTops.some((row) => Math.abs(row - top) <= 2)) rowTops.push(top)
    }
    const clipped = []
    root.querySelectorAll('.ws-kpi-cell span, .ws-kpi-copy strong, .ws-kpi-note').forEach((node) => {
      if (node.scrollWidth > node.clientWidth + 1) clipped.push(node.textContent)
    })
    const box = root.getBoundingClientRect()
    const overflow = cells.some((cell) => cell.getBoundingClientRect().right > box.right + 1)
    return {
      count: cells.length,
      columns: tops.filter((top) => Math.abs(top - tops[0]) <= 2).length,
      rows: rowTops.length,
      clipped,
      overflow,
    }
  }, LONG_NOTE)
}

for (const size of WIDTHS) {
  test(`workstation KPI cards stay readable at ${size.width}px in light and dark`, async ({ page }) => {
    await page.setViewportSize({ width: size.width, height: size.height })
    await openAnalytics(page)

    const lightCard = await page.getByTestId('ws-oee').evaluate(
      (el) => getComputedStyle(el).backgroundColor)
    const light = await measure(page)
    expect(light.count).toBe(4)
    expect(light.columns).toBe(size.columns)
    expect(light.rows).toBe(size.rows)
    expect(light.clipped).toEqual([])
    expect(light.overflow).toBe(false)

    await page.getByRole('button', { name: 'Dark theme' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    const darkCard = await page.getByTestId('ws-oee').evaluate(
      (el) => getComputedStyle(el).backgroundColor)
    expect(darkCard).not.toBe(lightCard)
    const dark = await measure(page)
    expect(dark.columns).toBe(size.columns)
    expect(dark.rows).toBe(size.rows)
    expect(dark.clipped).toEqual([])
    expect(dark.overflow).toBe(false)
  })
}
