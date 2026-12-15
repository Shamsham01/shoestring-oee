import { expect, test } from '@playwright/test'
import { signIn } from '../lib/operator.js'

async function mutate(page, method, path, body) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find((cookie) => cookie.name === 'csrftoken')?.value
  return page.request[method](path, {
    data: body,
    headers: {
      'X-CSRFToken': csrf,
      Origin: new URL(page.url()).origin,
    },
  })
}

function workstations(tree) {
  return [
    ...(tree.unassigned_workstations || []),
    ...(tree.departments || []).flatMap((department) => (
      (department.areas || []).flatMap((area) => area.workstations || [])
    )),
    ...(tree.unassigned_areas || []).flatMap((area) => area.workstations || []),
  ]
}

async function ensureLayoutStation(page, siteId, areaId, code, name) {
  const created = await mutate(page, 'post', '/api/v1/organisation/workstations/', {
    code,
    name,
    site: siteId,
    area: areaId,
    is_active: true,
  })
  if (created.ok()) return (await created.json()).id
  const tree = await (await page.request.get(
    '/api/v1/organisation/tree/?include_inactive=true',
  )).json()
  const found = workstations(tree).find((row) => row.code === code)
  if (!found) throw new Error(`Could not create ${code}: ${await created.text()}`)
  const updated = await mutate(
    page, 'patch', `/api/v1/organisation/workstations/${found.id}/`,
    { is_active: true, area: areaId },
  )
  if (!updated.ok()) throw new Error(await updated.text())
  return found.id
}

test('dashboard uses the full width, a zones query, and pareto charts', async ({ page }) => {
  test.setTimeout(120_000)
  const created = []
  try {
    await signIn(page, 'e2e-sup')
    await page.setViewportSize({ width: 1440, height: 900 })
    const tree = await (await page.request.get('/api/v1/organisation/tree/')).json()
    const areas = [
      ...(tree.departments || []).flatMap((department) => department.areas || []),
      ...(tree.unassigned_areas || []),
    ]
    const cellA = areas.find((area) => area.code === 'CELL-01')
    const cellB = areas.find((area) => area.code === 'CELL-02')
    expect(cellA && cellB).toBeTruthy()
    for (let index = 1; index <= 6; index += 1) {
      const id = await ensureLayoutStation(
        page, tree.site.id, cellA.id, `LY${index}`, `Layout bench ${index}`,
      )
      created.push(id)
    }

    await page.goto('/dashboard')
    await expect(page.getByRole('heading', { name: 'Live overview' })).toBeVisible()
    const grid = page.getByTestId('workstation-grid')
    await expect(grid.locator('.ov-tile').first()).toBeVisible({ timeout: 15_000 })
    const layout = await grid.evaluate((node) => {
      const boardNode = node.closest('[data-testid="overview-board"]')
      const cards = [...node.querySelectorAll('.ov-tile')]
      const firstTop = cards[0]?.getBoundingClientRect().top ?? 0
      const firstRow = cards.filter((card) => (
        Math.abs(card.getBoundingClientRect().top - firstTop) < 4
      ))
      return {
        firstRow: firstRow.length,
        grid: node.getBoundingClientRect().width,
        board: boardNode.getBoundingClientRect().width,
      }
    })
    expect(layout.firstRow).toBeGreaterThan(4)
    expect(layout.grid).toBeGreaterThan(layout.board * 0.9)

    await page.getByRole('button', { name: 'Down', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Down', exact: true })).toHaveAttribute(
      'aria-pressed', 'true',
    )
    await page.getByRole('button', { name: 'All', exact: true }).click()
    await expect(page.getByRole('button', { name: 'All', exact: true })).toHaveAttribute(
      'aria-pressed', 'true',
    )
    await expect(grid.getByText('Layout bench 1')).toBeVisible()

    await page.goto(`/dashboard?zones=${cellB.id}`)
    await expect(page).toHaveURL(new RegExp(`zones=${cellB.id}`))
    await expect(page.getByTestId('workstation-grid').getByText('Line A2 bench')).toBeVisible({
      timeout: 15_000,
    })
    await expect(page.getByText('Line A1 bench')).toHaveCount(0)
    await expect(page.getByText('Layout bench 1')).toHaveCount(0)
    for (const [testId, empty] of [
      ['pareto-scrap', 'No scrap in this period.'],
      ['pareto-rework', 'No rework in this period.'],
      ['pareto-downtime', 'No downtime in this period.'],
    ]) {
      const panel = page.getByTestId(testId)
      await expect(panel).toBeVisible()
      await expect(panel.getByText(empty).or(panel.getByText('80%'))).toBeVisible()
    }

    await page.getByRole('button', { name: 'All zones' }).click()
    await expect(page).not.toHaveURL(/zones=/)
    await expect(page.getByText('Line A1 bench')).toBeVisible({ timeout: 15_000 })
  } finally {
    for (const id of created) {
      await mutate(
        page, 'patch', `/api/v1/organisation/workstations/${id}/`, { is_active: false },
      ).catch(() => {})
    }
  }
})
