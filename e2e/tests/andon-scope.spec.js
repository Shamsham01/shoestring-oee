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

async function ensureStation(page, siteId, areaId, code, name) {
  const created = await mutate(page, 'post', '/api/v1/organisation/workstations/', {
    code, name, site: siteId, area: areaId, is_active: true,
  })
  if (created.ok()) return (await created.json()).id
  const tree = await (await page.request.get(
    '/api/v1/organisation/tree/?include_inactive=true',
  )).json()
  const all = [
    ...(tree.unassigned_workstations || []),
    ...(tree.departments || []).flatMap((d) => (d.areas || []).flatMap((a) => a.workstations || [])),
    ...(tree.unassigned_areas || []).flatMap((a) => a.workstations || []),
  ]
  const found = all.find((row) => row.code === code)
  if (!found) throw new Error('Could not create ' + code + ': ' + (await created.text()))
  await mutate(page, 'patch', '/api/v1/organisation/workstations/' + found.id + '/', {
    is_active: true, area: areaId,
  })
  return found.id
}

test('andon view scoped to a department and a zone, with locations per carousel page', async ({ page }) => {
  test.setTimeout(120_000)
  const stations = []
  let viewId = null
  try {
    await signIn(page, 'e2e-sup')
    await page.setViewportSize({ width: 1920, height: 1080 })
    const tree = await (await page.request.get('/api/v1/organisation/tree/')).json()
    const assembly = (tree.departments || []).find((d) => d.code === 'ASSY')
    const finishing = (tree.departments || []).find((d) => d.code === 'FIN')
    expect(assembly && finishing).toBeTruthy()
    const cellA1 = assembly.areas.find((a) => a.code === 'CELL-01')
    const cellF1 = finishing.areas.find((a) => a.code === 'CELL-03')
    expect(cellA1 && cellF1).toBeTruthy()
    for (let index = 1; index <= 5; index += 1) {
      stations.push(await ensureStation(
        page, tree.site.id, cellA1.id, 'AND' + index, 'Andon bench ' + index,
      ))
    }
    stations.push(await ensureStation(
      page, tree.site.id, cellF1.id, 'ANDF1', 'Andon finishing bench',
    ))

    // Build the view from the Edit view panel.
    await page.goto('/tv')
    await page.getByTestId('andon-customize').click()
    await page.getByTestId('andon-new-view').click()
    const dialog = page.getByRole('dialog')
    const name = 'E2E Assembly and F1 ' + Date.now()
    await dialog.getByLabel('Name', { exact: true }).fill(name)
    await dialog.getByTestId('andon-scope-type').selectOption('SELECTION')
    const picker = dialog.getByTestId('andon-scope-picker')
    await picker.getByRole('checkbox', { name: assembly.name + ' whole department' })
      .or(picker.locator('.andon-scope-dept', { hasText: assembly.name }).getByRole('checkbox'))
      .check()
    await picker.locator('.andon-scope-zone', { hasText: cellF1.name }).getByRole('checkbox').check()
    await dialog.getByLabel('Layout').selectOption('FOCUS_CAROUSEL')
    await dialog.getByTestId('andon-per-page').selectOption('4')
    await dialog.getByRole('button', { name: 'Create view' }).click()
    await expect(dialog).toBeHidden()

    const views = await (await page.request.get('/api/v1/andon-views/')).json()
    const view = views.find((row) => row.name === name)
    expect(view).toBeTruthy()
    viewId = view.id
    expect(view.scope_type).toBe('SELECTION')
    expect(view.display_options.cards_per_page).toBe(4)

    // Dedicated kiosk URL for the shop-floor screen.
    await page.goto('/tv/' + view.slug + '?kiosk=1')
    await expect(page.getByTestId('andon-screen-scope')).toContainText(
      'Department: ' + assembly.name, { timeout: 45_000 },
    )
    await expect(page.getByTestId('andon-screen-scope')).toContainText('Zone: ' + cellF1.name)
    const grid = page.getByTestId('andon-carousel-grid')
    await expect(grid).toBeVisible({ timeout: 45_000 })
    await page.getByRole('button', { name: 'Pause pages' }).click()
    await expect(grid).toHaveAttribute('data-per-page', '4')
    await expect(grid.locator('.andon-tile')).toHaveCount(4)
    const fits = await page.evaluate(() => ({
      scroll: document.documentElement.scrollHeight,
      inner: window.innerHeight,
    }))
    expect(fits.scroll).toBeLessThanOrEqual(fits.inner + 1)

    // Summary strip reflects the filtered set.
    const live = await (await page.request.get(
      '/api/v1/andon-views/slug/' + view.slug + '/live/',
    )).json()
    const codes = live.tiles.map((tile) => tile.workstation.code)
    // Assembly department (A1 and A2, including ST-02) plus finishing zone F1.
    expect(codes).toContain('ANDF1')
    expect(codes).toContain('ST-01')
    expect(codes).toContain('ST-02')
    expect(codes).not.toContain('ST-03')
    await expect(page.getByTestId('andon-screen-head')).toContainText(codes.length + ' locations')
    const status = live.summary.status
    const counted = Object.values(status).reduce((sum, value) => sum + value, 0)
    expect(counted).toBe(live.tiles.length)

    // Change to 6 per page from the panel.
    await page.mouse.move(10, 10)
    await page.getByTestId('andon-customize').click()
    await page.getByTestId('andon-edit-' + view.slug).click()
    await page.getByRole('dialog').getByTestId('andon-per-page').selectOption('6')
    await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByRole('dialog')).toBeHidden()
    await expect(page.getByTestId('andon-carousel-grid')).toHaveAttribute('data-per-page', '6')
    await expect(page.getByTestId('andon-carousel-grid').locator('.andon-tile')).toHaveCount(6)
    const demoPage = page.getByTestId('andon-demo-page')
    const next = page.getByRole('button', { name: 'Next page' })
    const cellPages = Math.ceil(codes.length / 6)
    for (let i = 0; i < cellPages; i += 1) await next.click()
    await expect(demoPage).toHaveAttribute('data-page', 'oee')
    await next.click()
    await expect(demoPage).toHaveAttribute('data-page', 'pareto')
    await expect(page.getByTestId('andon-loss-ticker')).toBeVisible()
    await page.getByRole('button', { name: 'Play pages' }).click()
    await expect(demoPage).toHaveAttribute('data-page', 'cells-0', { timeout: 20_000 })

    // Simulate the two successive live responses for an uncoded stop, then a
    // reason entered. The actual API's scoped Pareto rows are tested separately.
    let reason = null
    await page.route('**/api/v1/andon-views/slug/' + view.slug + '/live/', async (route) => {
      // Reuse the already-verified scoped response. Fetching the same URL
      // from the handler can leave the intercepted browser request unresolved.
      const payload = structuredClone(live)
      const tile = payload.tiles[0]
      tile.status = 'DOWNTIME'
      tile.downtime = {
        started_at: new Date(Date.now() - 70_000).toISOString(),
        reason: reason || 'UNCODED STOP',
        reason_missing: !reason,
      }
      await route.fulfill({ json: payload })
    })
    await page.reload()
    await page.getByRole('button', { name: 'Pause pages' }).click()
    const tile = page.getByTestId('andon-tile-' + live.tiles[0].workstation.id)
    await expect(tile.getByText('Reason needed')).toBeVisible()
    await expect(tile.getByTestId('downtime-timer')).toContainText('Down for')
    reason = 'Material shortage'
    await expect(tile.getByText(reason, { exact: true })).toBeVisible({ timeout: 20_000 })
    await expect(tile.getByText('Reason needed')).toHaveCount(0)
  } finally {
    if (viewId) await mutate(page, 'delete', '/api/v1/andon-views/' + viewId + '/').catch(() => {})
    for (const id of stations) {
      await mutate(page, 'patch', '/api/v1/organisation/workstations/' + id + '/', {
        is_active: false,
      }).catch(() => {})
    }
  }
})
