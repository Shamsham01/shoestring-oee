import { expect, test } from '@playwright/test'
import { ensureStation, findJob, password, signIn } from '../lib/operator.js'
import { ensureE2eShiftCalendar } from '../lib/calendar.js'
import { django, manage } from '../lib/stack.js'

// Each test gets its own workstation, job and user, so the planned time before the
// first start is a long idle gap no matter what the other specs did. The e2e shift
// calendar is an always-on site shift, so every new workstation is planned.
function freshStation(code, jobNumber, username) {
  try {
    manage(['create_user', username, '--role', 'supervisor', '--password-env', 'E2E_PASSWORD'], {
      E2E_PASSWORD: password(),
    })
  } catch {
    // Already created by an earlier run against the same stack.
  }
  const code_ = [
    'from django.contrib.auth import get_user_model',
    'from apps.jobs.actor import Actor',
    'from apps.jobs.models import ProductionJob',
    'from apps.jobs.services import create_job',
    'from apps.masterdata.models import Operation, Product, ReasonCode, Site, Station',
    'site = Site.objects.get()',
    'base = Station.objects.get(code="ST-01")',
    'station, _ = Station.objects.get_or_create(site=site, code="' + code + '", defaults={"name": "Gap bench ' + code + '", "cell": base.cell})',
    'for code, name in (("E2E-GAP-A", "Gap changeover"), ("E2E-GAP-B", "Gap no material")):',
    '    ReasonCode.objects.get_or_create(site=site, kind="PAUSE", code=code, defaults={"name": name, "classification": "UNPLANNED_DOWNTIME", "operator_selectable": True})',
    'actor = Actor(user=get_user_model().objects.get(username="e2e-sup"))',
    'if not ProductionJob.objects.filter(job_number="' + jobNumber + '").exists():',
    '    create_job(actor=actor, idempotency_key="e2e-create-' + jobNumber + '", site_id=site.pk, job_number="' + jobNumber + '", product_id=Product.objects.get(code="WIDGET-A100").pk, operation_id=Operation.objects.get(code="OP20").pk, quantity_mode="BATCH", planned_quantity=5, station_id=station.pk, cell_id=station.cell_id)',
    'print("OK")',
  ].join('\n')
  django(code_)
  // The new workstation must be inside planned production.
  ensureE2eShiftCalendar()
  return 'Gap bench ' + code + ' (' + code + ')'
}

// The shared startJob helper treats e2e-op's open shift at ST-01 as "on shift",
// so these fresh users start their own shift here before pressing Start.
async function startShiftAndJob(page) {
  const onShift = page.locator('.op-shift-compact')
    .or(page.getByRole('button', { name: 'End shift / Handover' }))
  const starters = page.getByRole('button', { name: /^Start shift \(/ })
    .or(page.getByRole('button', { name: 'Start my shift', exact: true }))
    .or(page.getByRole('button', { name: 'Start shift', exact: true }))
    .or(page.getByTestId('shift-command-pill').getByRole('button', { name: /^Start shift$/ }))
  await expect(onShift.first().or(starters.first())).toBeVisible({ timeout: 30_000 })
  if (!(await onShift.first().isVisible().catch(() => false))) {
    await starters.first().click()
  }
  const start = page.getByRole('button', { name: 'Start', exact: true })
  await expect(start).toBeEnabled({ timeout: 20_000 })
  await start.click()
}

async function openTimeline(page) {
  await page.getByRole('tab', { name: 'Workstation Analytics' }).click()
  const timeline = page.getByTestId('ws-timeline')
  await expect(timeline).toBeVisible()
  await expect(timeline.getByTestId('ws-timeline-lane').first()).toBeVisible()
  await timeline.getByText('Events table').first().click()
  return timeline
}

test('starting a job after an idle gap asks what happened, and the reasons can be split', async ({ page }) => {
  const label = freshStation('ST-GAP1', 'E2E-GAP-1', 'e2e-gap1')
  await signIn(page, 'e2e-gap1')
  await ensureStation(page, label)
  await findJob(page, 'E2E-GAP-1')
  await startShiftAndJob(page)

  const dialog = page.getByTestId('gap-dialog')
  await expect(dialog).toBeVisible({ timeout: 15_000 })
  await expect(dialog.getByRole('heading', { name: /What happened in the last \d+ min\?/ })).toBeVisible()
  await dialog.getByRole('button', { name: 'Split time' }).click()
  const reasons = dialog.getByTestId('gap-reason')
  await expect(reasons).toHaveCount(2)
  await reasons.nth(0).selectOption({ label: 'Gap changeover' })
  await reasons.nth(1).selectOption({ label: 'Gap no material' })
  const first = 'Gap changeover'
  await dialog.getByRole('button', { name: 'Save reasons' }).click()
  await expect(dialog).toBeHidden()

  const timeline = await openTimeline(page)
  const table = timeline.getByTestId('ws-timeline-table').first()
  await expect(table).toContainText('Idle, no job: ' + first)
  await expect(table).toContainText('Running')
  await expect(table.getByRole('button', { name: 'Declare reason' })).toHaveCount(0)
})

test('Declare later leaves the gap unexplained, and the timeline opens the same dialog', async ({ page }) => {
  const label = freshStation('ST-GAP2', 'E2E-GAP-2', 'e2e-gap2')
  await signIn(page, 'e2e-gap2')
  await ensureStation(page, label)
  await findJob(page, 'E2E-GAP-2')
  await startShiftAndJob(page)

  const dialog = page.getByTestId('gap-dialog')
  await expect(dialog).toBeVisible({ timeout: 15_000 })
  await dialog.getByRole('button', { name: 'Declare later' }).click()
  await expect(dialog).toBeHidden()

  const timeline = await openTimeline(page)
  await expect(timeline.getByTestId('ws-timeline-lane').first()).toContainText('Running')
  const declare = timeline.getByRole('button', { name: 'Declare reason' }).first()
  await expect(declare).toBeVisible()
  await declare.click()
  const again = page.getByTestId('gap-dialog').last()
  await expect(again).toBeVisible()
  await again.getByTestId('gap-reason').first().selectOption({ label: 'Gap changeover' })
  await again.getByRole('button', { name: 'Save reasons' }).click()
  await expect(timeline.getByRole('button', { name: 'Declare reason' })).toHaveCount(0)
})
