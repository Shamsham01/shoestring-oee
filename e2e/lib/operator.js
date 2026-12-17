import { expect } from '@playwright/test'
import { ensureE2eShiftCalendar, ensureE2eShiftCalendarViaApi } from './calendar.js'

export const ST01 = 'Line A1 bench (ST-01)'
export const ST02 = 'Line A2 bench (ST-02)'
export const ST03 = 'Shared tablet (ST-03)'
export const DEFAULT_UOM = 'pcs'

/** Matches `[data-testid=progress]` — good parts toward the plan, not processed including scrap. */
export function progressLabel(good, planned, unit = DEFAULT_UOM) {
  return `${good} ${unit} of ${planned} ${unit}`
}

export async function expectProgress(page, good, planned, unit = DEFAULT_UOM) {
  await expect(page.getByTestId('progress')).toHaveText(progressLabel(good, planned, unit))
}

/** A single quantity with its unit (e.g. "3 pcs"). */
export function quantityLabel(quantity, unit = DEFAULT_UOM) {
  return `${quantity} ${unit}`
}

/** @deprecated use quantityLabel */
export function plannedQuantityLabel(quantity, unit = DEFAULT_UOM) {
  return quantityLabel(quantity, unit)
}

export function password() {
  const value = process.env.E2E_PASSWORD
  if (!value) throw new Error('E2E_PASSWORD is not set')
  return value
}

export async function signIn(page, username) {
  await page.goto('/operator')
  const operator = page.getByRole('link', { name: 'Operator' })
  const login = page.getByRole('heading', { name: 'Log in' })
  await expect(operator.or(login)).toBeVisible()
  if (await login.isHidden()) {
    const who = page.getByTestId('current-user')
    if (await who.isVisible() && (await who.textContent()).includes(username)) return
    await page.getByRole('button', { name: 'Log out' }).click()
    await expect(login).toBeVisible()
  }
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password())
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(operator).toHaveAttribute('aria-current', 'page')
  await expect(page.getByTestId('current-user')).toContainText(username)
}

export async function ensureStation(page, label) {
  const picker = page.getByRole('heading', { name: 'Choose a production cell' })
  if (await picker.isVisible().catch(() => false)) {
    await page.getByRole('button', { name: label }).click()
  } else if (!(await page.getByText(label).isVisible().catch(() => false))) {
    await page.getByRole('button', { name: 'Change production cell' }).click()
    await page.getByRole('button', { name: label }).click()
  }
  await expect(page.getByText(label)).toBeVisible()
}

export async function asOperator(page, label = ST01) {
  await signIn(page, 'e2e-sup')
  await ensureStation(page, label)
  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-op')
  await expect(page.getByRole('button', { name: 'Change production cell' })).toHaveCount(0)
  await expect(page.getByText(label)).toBeVisible()
  await ensureShiftStarted(page)
}

/** The job row, not the Add button that also names the job. */
export function jobCard(page, number) {
  const escaped = number.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return page.getByRole('button', { name: new RegExp(`^${escaped}\\b`) })
}

export async function findJob(page, number) {
  const box = page.locator('#scan-job')
  await box.fill(number)
  await box.press('Enter')
  await expect(page.getByTestId('operator-job-reference').filter({ hasText: `Job ${number}` })).toBeVisible()
}

/** Job panel event history (cockpit command bar or legacy tabs). */
export async function openJobHistory(page) {
  const legacyTabs = page.locator('.op-tablist')
  if (await legacyTabs.isVisible().catch(() => false)) {
    await legacyTabs.getByRole('button', { name: 'History', exact: true }).click()
    return
  }
  const cockpit = page.getByTestId('cockpit-command-bar')
  if (await cockpit.isVisible().catch(() => false)) {
    await cockpit.getByRole('button', { name: /^History/ }).click()
    return
  }
  await page.locator('.op-tablist').getByRole('button', { name: 'History', exact: true }).click()
}

/** Leave cockpit history back to the work surface. */
export async function openWorkTab(page) {
  const back = page.getByRole('button', { name: 'Back to work' })
  if (await back.isVisible().catch(() => false)) {
    await back.click()
    return
  }
  const legacy = page.getByRole('button', { name: 'Work', exact: true })
  if (await legacy.isVisible().catch(() => false)) {
    await legacy.click()
    return
  }
  await page.getByRole('tab', { name: 'Jobs & Schedule' }).click()
}

/** End an open downtime stop (cockpit or legacy job panel). */
export async function resumeProduction(page) {
  const end = page.getByRole('button', { name: /End downtime/ })
  const legacy = page.getByRole('button', { name: 'Resume production' })
  if (await end.isVisible().catch(() => false)) await end.click()
  else await legacy.click()
}

export function commandBar(page) {
  return page.getByTestId('cockpit-command-bar')
}

/** Cockpit shows the learning card or em-dash OEE cells while no standard / OEE is unavailable.
 *  Quality may already be a live percentage (for example 70% · 7 of 10 pcs) while the
 *  target is still learning; that must not be treated as OEE being ready.
 */
export async function expectRunOeeNotReady(page) {
  const reason = /Not available|No shift calendar|Learning|No approved standard|—/
  const learningCard = page.getByTestId('target-learning-card')
  if (await learningCard.isVisible().catch(() => false)) {
    await expect(learningCard).toContainText(/Target Learning in Progress/)
    const oee = page.getByTestId('run-oee')
    if (await oee.count()) {
      await expect(oee).toContainText(reason)
      await expect(oee).not.toContainText('%')
    } else {
      await expect(oee).toHaveCount(0)
    }
    const quality = page.getByTestId('run-quality')
    const qualityText = await quality.innerText()
    if (!qualityText.includes('%')) {
      await expect(quality).toContainText(reason)
      await expect(quality).not.toContainText('%')
    }
    return
  }
  for (const id of ['run-oee', 'run-availability', 'run-performance']) {
    await expect(page.getByTestId(id)).toContainText(reason)
    await expect(page.getByTestId(id)).not.toContainText('%')
  }
}

async function refreshShiftSuggestion(page) {
  let result = ensureE2eShiftCalendar()
  if (result.status !== 'ok') {
    result = await ensureE2eShiftCalendarViaApi(page)
  }
  if (result.action === 'ensured' || result.status === 'still_blocked') {
    await page.reload()
    await expect(page.getByRole('link', { name: 'Operator' })).toHaveAttribute('aria-current', 'page')
  }
  return result
}

async function operatorHasOpenShift(page, username = 'e2e-op') {
  const stations = await page.request.get('/api/v1/stations/?page_size=100')
  if (!stations.ok()) return false
  const list = (await stations.json()).results || []
  const station = list.find((row) => row.code === 'ST-01') || list[0]
  if (!station) return false
  const coverage = await page.request.get(
    `/api/v1/participation/coverage/?workstation=${station.id}`,
  )
  if (!coverage.ok()) return false
  const body = await coverage.json()
  return (body.intervals || []).some(
    (row) => !row.ended_at && row.operator?.username === username,
  )
}

async function alreadyOnShift(page) {
  if (await page.locator('.op-shift-compact').isVisible().catch(() => false)) return true
  if (await page.getByRole('button', { name: 'End shift / Handover' }).isVisible().catch(() => false)) {
    return true
  }
  return operatorHasOpenShift(page)
}

export async function ensureShiftStarted(page) {
  if (await alreadyOnShift(page)) return

  const gate = page.getByRole('button', { name: /^Start shift \(/ })
  const legacy = page.getByRole('button', { name: 'Start my shift', exact: true })
  const plainStart = page.getByRole('button', { name: 'Start shift', exact: true })
  const pill = page.getByTestId('shift-command-pill').getByRole('button', { name: /^Start shift$/ })
  const onShift = page.getByText(/On shift:/)

  const anyStartVisible = async () => (
    (await onShift.isVisible().catch(() => false))
    || (await gate.isVisible().catch(() => false))
    || (await legacy.isVisible().catch(() => false))
    || (await plainStart.isVisible().catch(() => false))
    || (await pill.isVisible().catch(() => false))
  )

  if (!(await anyStartVisible())) {
    await refreshShiftSuggestion(page)
  }

  await expect.poll(anyStartVisible, { timeout: 30_000 }).toBe(true)
  if (await alreadyOnShift(page)) return

  if (await gate.isVisible().catch(() => false)) {
    await gate.first().click()
  } else if (await legacy.isVisible().catch(() => false)) {
    await legacy.first().click()
  } else if (await plainStart.isVisible().catch(() => false)) {
    await plainStart.first().click()
  } else {
    await pill.first().click()
  }

  await expect.poll(async () => alreadyOnShift(page), { timeout: 15_000 }).toBe(true)
}

export async function startJob(page) {
  const pause = page.getByRole('button', { name: 'Report downtime' })
  const downtimeOpen = await pause.isVisible().catch(() => false)
  if (downtimeOpen && await pause.isEnabled().catch(() => false)) return

  await ensureShiftStarted(page)
  const resume = page.getByRole('button', { name: 'Resume job' })
  const start = page.getByRole('button', { name: 'Start', exact: true })
  const starter = await resume.isVisible().catch(() => false) ? resume : start
  await expect(starter).toBeEnabled({ timeout: 15_000 })
  await starter.click()
  const dialog = page.getByRole('heading', { name: 'Switch job' })
  // A suspended cockpit leaves Report downtime on screen, disabled, while the
  // switch dialog is open. Waiting on the combined locator fails because both
  // match. Either the dialog appears, or downtime becomes usable.
  await expect.poll(async () => (
    await dialog.isVisible().catch(() => false)
    || await pause.isEnabled().catch(() => false)
  ), { timeout: 15_000 }).toBe(true)
  if (await dialog.isVisible()) {
    await page.locator('dialog').getByRole('button', { name: /^Start / }).click()
  }
  await declareGapLater(page)
  await expect(pause).toBeEnabled()
}

// Starting after more than the idle threshold asks what happened (GapDialog). The
// prompt is part of the product, and it covers the screen, so the shared helper
// answers "Declare later" when it appears. The idle-gap spec covers the prompt itself.
export async function declareGapLater(page) {
  const dialog = page.getByTestId('gap-dialog')
  const shown = await dialog.waitFor({ state: 'visible', timeout: 2_500 }).then(() => true, () => false)
  if (!shown) return
  await dialog.getByRole('button', { name: 'Declare later' }).click()
  await expect(dialog).toBeHidden()
}

export async function saveQuantity(page, digits, { method = 'ADDITIONAL', confirm = false } = {}) {
  await page.getByRole('button', { name: 'Record output' }).click()
  const dialog = page.locator('dialog')
  await expect(dialog.getByRole('heading', { name: 'Record output' })).toBeVisible()
  if (method === 'CUMULATIVE') await dialog.getByRole('tab', { name: 'Total so far' }).click()
  for (const digit of digits) {
    await dialog.getByRole('button', { name: digit, exact: true }).click()
  }
  await expect(dialog.getByTestId('quantity-entry')).toHaveText(digits)
  await expect(dialog.getByTestId('expected-total')).not.toHaveText('—')
  await dialog.getByRole('button', { name: 'Save quantity' }).click()
  if (confirm) {
    await dialog.getByRole('button', { name: 'Confirm quantity' }).click()
  }
  await expect(dialog).toBeHidden()
}
