import { expect, test } from '@playwright/test'
import { asOperator, findJob } from '../lib/operator.js'

// On a ~400px Android phone the four OEE tiles (OEE / Availability /
// Performance / Quality) overflowed their cards. Below 480px they use a 2x2
// grid; check that nothing inside a tile is wider than the tile.
test('OEE tiles fit their cards on a 390x844 phone viewport', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await asOperator(page)
  await findJob(page, 'E2E-DOWN')

  const panel = page.getByTestId('run-performance-panel')
  await expect(panel).toBeVisible()
  const cells = panel.locator('.op-cockpit-oee-cell')
  await expect(cells.first()).toBeVisible()

  // Long values such as 146.4% are the worst case; force them so the check
  // does not depend on the live figures of the seeded job.
  await cells.evaluateAll((nodes) => {
    for (const cell of nodes) {
      const value = cell.querySelector('.op-cockpit-oee-value')
      if (value) value.textContent = '146.4%'
    }
  })

  const overflowing = await panel.evaluate((root) => {
    const problems = []
    const check = (el, what) => {
      if (el.scrollWidth > el.clientWidth) {
        problems.push(`${what}: scrollWidth ${el.scrollWidth} > clientWidth ${el.clientWidth}`)
      }
    }
    check(root, 'panel')
    for (const cell of root.querySelectorAll('.op-cockpit-oee-cell')) {
      const name = cell.getAttribute('data-testid') || 'cell'
      check(cell, name)
      for (const part of cell.querySelectorAll(
        '.op-cockpit-oee-label, .op-cockpit-oee-value, .op-cockpit-oee-caption',
      )) {
        // A child can stick out of its tile even when the tile itself does not scroll.
        if (part.getBoundingClientRect().right > cell.getBoundingClientRect().right + 0.5) {
          problems.push(`${name} ${part.className} extends past the tile edge`)
        }
        if (part.classList.contains('op-cockpit-oee-label') || part.classList.contains('op-cockpit-oee-value')) {
          check(part, `${name} ${part.className}`)
        }
      }
    }
    return problems
  })
  expect(overflowing).toEqual([])

  // The page itself must not scroll sideways either.
  const pageOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(pageOverflow).toBeLessThanOrEqual(0)
})
