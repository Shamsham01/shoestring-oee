import { expect, test } from '@playwright/test'
import { declareGapLater, ensureStation, findJob, password, signIn } from '../lib/operator.js'
import { ensureE2eShiftCalendar } from '../lib/calendar.js'
import { django, manage } from '../lib/stack.js'

// A workstation, job and supervisor of its own, so the cockpit has a running job
// to draw its action column and events pane whatever the other specs did to the
// shared ones.
function freshBench(suffix) {
  const code = `ST-RAIL${suffix}`
  const jobNumber = `E2E-RAIL-${suffix}`
  const username = `e2e-rail${suffix.toLowerCase()}`
  try {
    // A supervisor: only they may choose the workstation on this device.
    manage(['create_user', username, '--role', 'supervisor', '--password-env', 'E2E_PASSWORD'], {
      E2E_PASSWORD: password(),
    })
  } catch {
    // Already created by an earlier run against the same stack.
  }
  django([
    'from django.contrib.auth import get_user_model',
    'from apps.jobs.actor import Actor',
    'from apps.jobs.models import ProductionJob',
    'from apps.jobs.services import create_job',
    'from apps.masterdata.models import Operation, Product, Site, Station',
    'site = Site.objects.get()',
    'base = Station.objects.get(code="ST-01")',
    `station, _ = Station.objects.get_or_create(site=site, code="${code}", defaults={"name": "Rail bench ${suffix}", "cell": base.cell})`,
    `actor = Actor(user=get_user_model().objects.get(username="${username}"))`,
    `if not ProductionJob.objects.filter(job_number="${jobNumber}").exists():`,
    `    create_job(actor=actor, idempotency_key="e2e-create-${jobNumber}", site_id=site.pk, job_number="${jobNumber}", product_id=Product.objects.get(code="WIDGET-A100").pk, operation_id=Operation.objects.get(code="OP20").pk, quantity_mode="BATCH", planned_quantity=20, station_id=station.pk, cell_id=station.cell_id)`,
    'print("OK")',
  ].join('\n'))
  ensureE2eShiftCalendar()
  return { label: `Rail bench ${suffix} (${code})`, jobNumber, username }
}

/** Open the Live Cockpit. The idle-gap prompt can appear a moment after a first
 *  start and covers the tab, so dismiss it and retry rather than racing it. */
async function openLiveCockpitTab(page) {
  const tab = page.getByRole('tab', { name: 'Live Cockpit' })
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      await tab.click({ timeout: 5_000 })
      return
    } catch (error) {
      const defer = page.getByTestId('gap-dialog').getByRole('button', { name: 'Declare later' })
      if (!(await defer.isVisible().catch(() => false))) throw error
      await defer.click()
      await expect(page.getByTestId('gap-dialog')).toBeHidden()
    }
  }
  await tab.click()
}

/** Start (or find already running) the bench's job and open the Live Cockpit. */
async function openCockpitOnARunningJob(page, jobNumber) {
  // These benches have a supervisor of their own, so start that person's shift here.
  // The shared startJob helper asks the coverage API about e2e-op and would treat
  // e2e-op's open shift at ST-01 as this user already being on shift.
  const onShift = page.locator('.op-shift-compact')
    .or(page.getByRole('button', { name: 'End shift / Handover' }))
  const starters = page.getByRole('button', { name: /^Start shift \(/ })
    .or(page.getByRole('button', { name: 'Start my shift', exact: true }))
    .or(page.getByRole('button', { name: 'Start shift', exact: true }))
    .or(page.getByTestId('shift-command-pill').getByRole('button', { name: /^Start shift$/ }))
  await expect(onShift.first().or(starters.first())).toBeVisible({ timeout: 30_000 })
  if (!(await onShift.first().isVisible().catch(() => false))) await starters.first().click()

  await findJob(page, jobNumber)
  const start = page.getByRole('button', { name: 'Start', exact: true })
  if (await start.isVisible().catch(() => false)) {
    await expect(start).toBeEnabled({ timeout: 20_000 })
    await start.click()
  }
  // The idle-gap prompt covers the screen after a first start; answer it the way
  // the rest of the suite does, with its only dismiss button, "Declare later".
  await declareGapLater(page)

  await openLiveCockpitTab(page)
  await expect(page.getByTestId('operator-cockpit')).toBeVisible()
  // Leave any stop from an earlier run so the downtime button is live again.
  const endDowntime = page.getByRole('button', { name: /^End downtime/ })
  if (await endDowntime.isVisible().catch(() => false)) await endDowntime.click()
}

/** Wait for the horizontal slide transition to finish before measuring geometry. */
async function settleSlide(page) {
  await page.waitForFunction(() => {
    const fill = document.querySelector('.op-slide-fill')
    if (!fill) return true
    const x = fill.getBoundingClientRect().x
    if (window.__lastFillX === undefined || Math.abs(window.__lastFillX - x) > 0.5) {
      window.__lastFillX = x
      return false
    }
    return true
  }, null, { timeout: 10_000 }).catch(() => {})
  await page.waitForTimeout(250)
}

/** Open the Events pane. Below 1280px wide it is behind a toggle. */
async function openEventsPane(page) {
  // A late idle-gap prompt would swallow the toggle click.
  await declareGapLater(page)
  const toggle = page.getByRole('button', { name: /^(Events|Hide events)$/ })
  if (await toggle.isVisible().catch(() => false)) {
    if ((await toggle.textContent()).trim() === 'Events') await toggle.click()
  }
  await expect(page.locator('#operator-rail')).toBeVisible()
  await settleSlide(page)
}

/** Document-coordinate boxes for the action column and the events pane. */
async function paneBoxes(page) {
  return page.evaluate(() => {
    const doc = (el) => {
      const r = el.getBoundingClientRect()
      return {
        x: Math.round(r.x + window.scrollX), y: Math.round(r.y + window.scrollY),
        w: Math.round(r.width), h: Math.round(r.height),
      }
    }
    const rail = document.querySelector('#operator-rail')
    const actions = document.querySelector('.op-cockpit-right')
      || document.querySelector('.op-cockpit-actions')
    return {
      rail: rail && !rail.hasAttribute('hidden') ? doc(rail) : null,
      railFloats: rail ? getComputedStyle(rail).position === 'fixed' : null,
      actions: actions ? doc(actions) : null,
      spill: rail ? rail.scrollWidth - rail.clientWidth : 0,
    }
  })
}

function intersection(a, b) {
  if (!a || !b) return 0
  const w = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
  const h = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y))
  return w * h
}

async function expectPaneClearOfActions(page) {
  const { rail, actions, railFloats, spill } = await paneBoxes(page)
  expect(rail, 'the events pane should be shown').not.toBeNull()
  expect(actions, 'the cockpit action column should be shown').not.toBeNull()
  // A floating drawer is what used to sit on top of Record output / Report downtime.
  expect(railFloats, 'the events pane must hold its own column or row, not float').toBe(false)
  expect(
    intersection(rail, actions),
    `the events pane ${JSON.stringify(rail)} must not cover the actions ${JSON.stringify(actions)}`,
  ).toBe(0)
  // The pane keeps its content inside its own box instead of spilling out of it.
  expect(spill).toBeLessThanOrEqual(1)
}

test('the events pane leaves the cockpit actions clear at 1280x720', async ({ page }) => {
  const bench = freshBench('A')
  await page.setViewportSize({ width: 1280, height: 720 })
  await signIn(page, bench.username)
  await ensureStation(page, bench.label)
  await openCockpitOnARunningJob(page, bench.jobNumber)
  await openEventsPane(page)

  await expectPaneClearOfActions(page)
  await expect(page.locator('.op-location-chat-feed')).toBeVisible()
})

test('the events pane stacks below the actions on a short laptop window', async ({ page }) => {
  const bench = freshBench('B')
  // A 1280x720 laptop has about 600-660px of inner height once browser chrome and
  // the taskbar are taken out. That is where the pane used to float over the
  // right-hand action buttons.
  await page.setViewportSize({ width: 1280, height: 660 })
  await signIn(page, bench.username)
  await ensureStation(page, bench.label)
  await openCockpitOnARunningJob(page, bench.jobNumber)
  await openEventsPane(page)

  await expectPaneClearOfActions(page)
  // The buttons the pane used to cover are still reachable.
  await declareGapLater(page)
  await page.getByRole('button', { name: 'Report downtime' }).click()
  const dialog = page.locator('dialog')
  await expect(dialog.getByRole('heading', { name: 'Report downtime' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Skip for now' }).click()
  await expect(dialog).toBeHidden()
})
