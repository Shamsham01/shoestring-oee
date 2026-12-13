import { expect, test } from '@playwright/test'
import { ensureStation, findJob, password, signIn, startJob } from '../lib/operator.js'
import { ensureE2eShiftCalendar } from '../lib/calendar.js'
import { django, manage } from '../lib/stack.js'

function user(username) {
  try {
    manage(['create_user', username, '--role', 'supervisor', '--password-env', 'E2E_PASSWORD'], {
      E2E_PASSWORD: password(),
    })
  } catch {
    // Already created by an earlier run against the same stack.
  }
}

// A workstation in its own area, with e2e-notify assigned as its Area Supervisor.
function ownedStation() {
  user('e2e-notify')
  user('e2e-notify-op')
  django([
    'from django.contrib.auth import get_user_model',
    'from apps.jobs.actor import Actor',
    'from apps.jobs.models import ProductionJob',
    'from apps.jobs.services import create_job',
    'from apps.masterdata.models import AssemblyCell, Operation, Product, ReasonCode, Site, Station',
    'User = get_user_model()',
    'site = Site.objects.get()',
    'area, _ = AssemblyCell.objects.get_or_create(site=site, code="E2E-NOTIFY", defaults={"name": "Alert area"})',
    'area.supervisors.add(User.objects.get(username="e2e-notify"))',
    'station, _ = Station.objects.get_or_create(site=site, code="ST-NOT1", defaults={"name": "Alert bench", "cell": area})',
    'ReasonCode.objects.get_or_create(site=site, kind="PAUSE", code="E2E-NOT-R", defaults={"name": "Alert changeover", "classification": "UNPLANNED_DOWNTIME", "operator_selectable": True})',
    'actor = Actor(user=User.objects.get(username="e2e-sup"))',
    'if not ProductionJob.objects.filter(job_number="E2E-NOT-1").exists():',
    '    create_job(actor=actor, idempotency_key="e2e-create-E2E-NOT-1", site_id=site.pk, job_number="E2E-NOT-1", product_id=Product.objects.get(code="WIDGET-A100").pk, operation_id=Operation.objects.get(code="OP20").pk, quantity_mode="BATCH", planned_quantity=5, station_id=station.pk, cell_id=station.cell_id)',
    'print("OK")',
  ].join('\n'))
  ensureE2eShiftCalendar()
  return 'Alert bench (ST-NOT1)'
}

async function startOwnShift(page) {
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
}

test('an Area Supervisor sees the idle-gap badge and declares from the alert', async ({ page }) => {
  const label = ownedStation()
  await signIn(page, 'e2e-notify-op')
  await ensureStation(page, label)
  await findJob(page, 'E2E-NOT-1')
  await startOwnShift(page)
  // The shared helper answers "Declare later", which leaves the gap unexplained.
  await startJob(page)

  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-notify')
  const badge = page.getByTestId('notification-badge')
  await expect(badge).toBeVisible({ timeout: 20_000 })

  await page.getByTestId('notification-bell').click()
  const list = page.getByTestId('notification-list')
  const alert = list.getByRole('button', { name: /Alert bench: \d+ min unexplained idle/ }).first()
  await expect(alert).toBeVisible()
  await alert.click()

  await expect(page).toHaveURL(/\/interruptions\/unexplained\?/)
  const dialog = page.getByTestId('gap-dialog')
  await expect(dialog).toBeVisible({ timeout: 15_000 })
  await dialog.getByTestId('gap-reason').first().selectOption({ label: 'Alert changeover' })
  await dialog.getByRole('button', { name: 'Save reasons' }).click()
  await expect(dialog).toBeHidden()

  await page.getByTestId('notification-bell').click()
  await expect(page.getByTestId('notification-list')).toContainText('Explained', { timeout: 15_000 })
})
