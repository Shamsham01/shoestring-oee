import { expect, test } from '@playwright/test'
import { django, jobFacts } from '../lib/stack.js'
import {
  asOperator, expectProgress, expectRunOeeNotReady, findJob, openJobHistory, saveQuantity, signIn, startJob,
} from '../lib/operator.js'

async function recordQuality(page, { button, digits, reason, save, heading }) {
  await expect(page.getByRole('button', { name: button, exact: true })).toBeEnabled()
  await page.getByRole('button', { name: button, exact: true }).click()
  const dialog = page.locator('dialog')
  await expect(dialog.getByRole('heading', { name: heading || button })).toBeVisible()
  for (const digit of digits) {
    await dialog.getByRole('button', { name: digit, exact: true }).click()
  }
  if (reason) await dialog.getByLabel('Reason').selectOption({ label: reason })
  await dialog.getByRole('button', { name: save }).click()
  await expect(dialog).toBeHidden()
}

test('records output as good by default, then scrap and rework from the work screen', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL')
  await startJob(page)
  await saveQuantity(page, '10')
  await expectProgress(page, 10, 10)
  await expect(page.getByTestId('quality-first-pass')).toHaveText('10')
  await expect(page.getByTestId('quality-final')).toHaveText('10')
  await expect(page.getByTestId('quality-rates')).toContainText('First-pass yield 10 of 10')
  await expect(page.getByRole('button', { name: 'First-pass accepted', exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  const dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Enter 10 or fewer. Only that many units are waiting.')
  await expect(dialog.getByRole('button', { name: 'Confirm scrap' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toBeHidden()

  await recordQuality(page, {
    button: 'Record rework', heading: 'Record rework', digits: '2', reason: 'Assembly defect',
    save: 'Save rework',
  })
  await recordQuality(page, {
    button: 'Record scrap', heading: 'Scrap', digits: '1', reason: 'Damaged component',
    save: 'Confirm scrap',
  })

  await expect(page.getByTestId('quality-first-pass')).toHaveText('7')
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-final')).toHaveText('9')
  await expect(page.getByTestId('quality-reworked')).toHaveText('2')
  await expect(page.getByTestId('quality-rates')).toContainText('First-pass yield 7 of 10')
  await expect(page.getByTestId('quality-rates')).toContainText('Final yield 9 of 10')
  await expectRunOeeNotReady(page)
  await expect(page.getByTestId('run-quality')).toContainText('70%')
  await expect(page.getByTestId('run-quality')).toContainText('7 of 10 pcs')

  await openJobHistory(page)
  await expect(page.locator('[data-testid="quality-history"]')).toContainText('Damaged component')
  const facts = jobFacts('E2E-QUAL')
  expect(facts.processed).toBe(10)
  expect(facts.quality).toEqual({
    processed: 10,
    first_pass_good: 0,
    rework_required: 2,
    first_pass_scrap: 1,
    rework_accepted: 2,
    rework_scrap: 0,
  })
})

test('a single-unit job can be scrapped without counting it twice', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-UNIT')
  await startJob(page)
  await page.getByRole('button', { name: '+1' }).click()
  await expectProgress(page, 1, 1)
  await expect(page.getByTestId('quality-first-pass')).toHaveText('1')
  await recordQuality(page, {
    button: 'Record scrap', heading: 'Scrap', digits: '1', reason: 'Material defect',
    save: 'Confirm scrap',
  })
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-first-pass')).toHaveText('0')
  const facts = jobFacts('E2E-QUAL-UNIT')
  expect(facts.processed).toBe(1)
  expect(facts.quality.first_pass_scrap).toBe(1)
  expect(facts.events.filter((event) => event.type === 'QUANTITY_RECORDED')).toHaveLength(1)
  expect(facts.events.filter((event) => event.type === 'SCRAP_RECORDED')).toHaveLength(1)
})

test('rework scrap is confirmed and does not add processed units', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-REWORK')
  await startJob(page)
  await saveQuantity(page, '3')
  django(`
import json, os, uuid
from django.contrib.auth import get_user_model
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.masterdata.models import ReasonCode, Station
from apps.quality.services import record_disposition
from datetime import datetime, UTC
job = ProductionJob.objects.get(job_number="E2E-QUAL-REWORK")
user = get_user_model().objects.get(username="e2e-op")
station = Station.objects.get(code="ST-01")
reason = ReasonCode.objects.get(kind="REWORK", code="ASM")
record_disposition(
    actor=Actor(user=user), idempotency_key=uuid.uuid4().hex, job_id=job.pk,
    station_id=station.pk, command="rework_required", quantity=2, reason_id=reason.pk,
    now=datetime.now(UTC),
)
print(json.dumps({"ok": True}))
`)
<<<<<<< HEAD
=======
  await page.reload()
>>>>>>> afda19e (Fix quality E2E reload by reopening the active job)
  await findJob(page, 'E2E-QUAL-REWORK')
  await expect(page.getByRole('button', { name: 'Rework accepted', exact: true })).toBeVisible()
  await recordQuality(page, {
    button: 'Rework scrap', digits: '1', reason: 'Failed inspection', save: 'Confirm rework scrap',
  })
  await recordQuality(page, { button: 'Rework accepted', digits: '1', save: 'Save rework accepted' })
  await expect(page.getByTestId('quality-first-pass')).toHaveText('1')
  await expect(page.getByTestId('quality-reworked')).toHaveText('1')
  const facts = jobFacts('E2E-QUAL-REWORK')
  expect(facts.processed).toBe(3)
  expect(facts.quality.rework_required).toBe(2)
  expect(facts.quality.rework_scrap).toBe(1)
  expect(facts.quality.rework_accepted).toBe(1)
})

test('quality actions stay on the work tab without a separate quality tab', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-OPEN')
  await startJob(page)
  await saveQuantity(page, '2')
  await expect(page.getByTestId('operator-cockpit')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Quality', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Record scrap', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Record rework', exact: true })).toBeVisible()
  await expect(page.getByTestId('quality-summary')).toBeAttached()
})

test('leaves unaccepted units out of first-pass good until rework is resolved', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-LEFT')
  await startJob(page)
  await saveQuantity(page, '8')
  django(`
import json, uuid
from django.contrib.auth import get_user_model
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.masterdata.models import ReasonCode, Station
from apps.quality.services import record_disposition
from datetime import datetime, UTC
job = ProductionJob.objects.get(job_number="E2E-QUAL-LEFT")
user = get_user_model().objects.get(username="e2e-op")
station = Station.objects.get(code="ST-01")
reason = ReasonCode.objects.get(kind="REWORK", code="ASM")
record_disposition(
    actor=Actor(user=user), idempotency_key=uuid.uuid4().hex, job_id=job.pk,
    station_id=station.pk, command="rework_required", quantity=3, reason_id=reason.pk,
    now=datetime.now(UTC),
)
print(json.dumps({"ok": True}))
`)
<<<<<<< HEAD
=======
  await page.reload()
>>>>>>> afda19e (Fix quality E2E reload by reopening the active job)
  await findJob(page, 'E2E-QUAL-LEFT')
  await expect(page.getByTestId('quality-first-pass')).toHaveText('5')
  await expect(page.getByRole('button', { name: 'Rework accepted', exact: true })).toBeVisible()
  await expect(page.getByTestId('quality-rates')).toContainText('Not available')
  const facts = jobFacts('E2E-QUAL-LEFT')
  expect(facts.processed).toBe(8)
  expect(facts.quality.rework_required).toBe(3)
})

test('a scrap response lost after it was saved is not recorded twice', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-RETRY')
  await startJob(page)
  await saveQuantity(page, '2')
  const seen = []
  await page.route('**/api/v1/quality/scrap/', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue()
      return
    }
    seen.push({
      key: route.request().headers()['idempotency-key'],
      body: route.request().postData(),
    })
    if (seen.length === 1) {
      await route.fetch()
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ error: { code: 'unavailable', message: 'unavailable' } }),
      })
      return
    }
    await route.continue()
  })
  await expect(page.getByRole('button', { name: 'Record scrap', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  const dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByLabel('Reason').selectOption({ label: 'Damaged component' })
  await dialog.getByRole('button', { name: 'Confirm scrap' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  expect(jobFacts('E2E-QUAL-RETRY').quality.first_pass_scrap).toBe(1)
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  expect(seen).toHaveLength(2)
  expect(seen[1].key).toBe(seen[0].key)
  expect(seen[1].body).toBe(seen[0].body)
  const facts = jobFacts('E2E-QUAL-RETRY')
  expect(facts.processed).toBe(2)
  expect(facts.quality.first_pass_scrap).toBe(1)
  expect(facts.events.filter((event) => event.type === 'SCRAP_RECORDED')).toHaveLength(1)
})

test('operators cannot open the quality summary API', async ({ page }) => {
  await asOperator(page)
  const refused = await page.request.get('/api/v1/quality/summary/')
  expect(refused.status()).toBe(403)
  await page.goto('/dashboard')
  await expect(page.getByRole('heading', { name: 'Live overview' })).toBeVisible()
  await expect(page.getByTestId('actuals-strip')).toBeVisible()
})

test('a supervisor sees the quality summary for one job', async ({ page }) => {
  await signIn(page, 'e2e-sup')
  const allowed = await page.request.get('/api/v1/quality/summary/')
  expect(allowed.status()).toBe(200)
  await page.goto('/dashboard/records')
  await page.getByRole('tab', { name: 'Quality' }).click()
  await page.getByLabel('Job number').fill('E2E-QUAL')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByTestId('quality-processed')).toHaveText('Processed: 10')
  await expect(page.getByTestId('quality-first-pass')).toHaveText('First-pass good: 7')
  await expect(page.getByTestId('quality-scrap-total')).toHaveText('Scrap: 1')
  await expect(page.getByTestId('quality-reworked')).toHaveText('Successfully reworked: 2')
  await expect(page.getByTestId('quality-final')).toHaveText('Final good: 9')
  await expect(page.getByTestId('quality-rates')).toContainText('7 of 10')
  await expect(page.getByRole('cell', { name: 'Damaged component' })).toBeVisible()
  await expect(page.getByText('There is no correction workflow:')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Quality' })).toBeVisible()
  await expect(page.getByTestId('quality-policy-current')).toContainText('Good by Default')
  await expect(page.getByTestId('quality-definition')).toContainText('Good by Default (GOOD_BY_DEFAULT_V1)')
})

test('good by default counts recorded output as good unless scrap or rework is reported', async ({ page }) => {
  django(`
import json
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from apps.jobs.actor import Actor
from apps.jobs.models import ProductionJob
from apps.jobs.services import create_job
from apps.masterdata.models import Operation, Product, Station
from apps.quality.models import QualityPolicy
from apps.quality.policy import (
    EXPLICIT, EXPLICIT_VERSION, GOOD_BY_DEFAULT, GOOD_BY_DEFAULT_VERSION,
)
job = ProductionJob.objects.filter(job_number="E2E-GBD2").first()
if job is None:
    user = get_user_model().objects.get(username="e2e-sup")
    product = Product.objects.get(code="WIDGET-A100")
    operation = Operation.objects.get(code="OP20")
    station = Station.objects.get(code="ST-01")
    with transaction.atomic():
        moment = timezone.now()
        QualityPolicy.objects.create(
            code=GOOD_BY_DEFAULT, version=GOOD_BY_DEFAULT_VERSION, effective_at=moment)
        job = create_job(
            actor=Actor(user=user), idempotency_key="e2e-create-E2E-GBD2",
            site_id=station.site_id, job_number="E2E-GBD2", product_id=product.pk,
            operation_id=operation.pk, station_id=station.pk, cell_id=station.cell_id,
            quantity_mode="BATCH", planned_quantity=4).job
        QualityPolicy.objects.create(
            code=EXPLICIT, version=EXPLICIT_VERSION,
            effective_at=moment + timedelta(microseconds=1))
print(json.dumps({"policy": job.quality_policy.code}))
`)
  await asOperator(page)
  await findJob(page, 'E2E-GBD2')
  await startJob(page)
  await saveQuantity(page, '4')
  await expect(page.getByTestId('quality-first-pass')).toHaveText('4')
  await expect(page.getByTestId('quality-final')).toHaveText('4')
  await expect(page.getByRole('button', { name: 'Record rework', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Record rework', exact: true }).click()
  const rework = page.locator('dialog')
  await rework.getByRole('button', { name: '1', exact: true }).click()
  await rework.getByLabel('Reason').selectOption({ label: 'Assembly defect' })
  await rework.getByRole('button', { name: 'Save rework' }).click()
  await expect(rework).toBeHidden()
  await expect(page.getByRole('button', { name: 'Rework accepted', exact: true })).toBeHidden()
  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  const scrap = page.locator('dialog')
  await scrap.getByRole('button', { name: '1', exact: true }).click()
  await scrap.getByLabel('Reason').selectOption({ label: 'Damaged component' })
  await scrap.getByRole('button', { name: 'Confirm scrap' }).click()
  await expect(scrap).toBeHidden()
  await expect(page.getByTestId('quality-first-pass')).toHaveText('2')
  await expect(page.getByTestId('quality-final')).toHaveText('3')
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-reworked')).toHaveText('1')
  await expect(page.getByTestId('quality-rates')).toContainText('First-pass yield 2 of 4')
  await expect(page.getByTestId('quality-rates')).toContainText('Final yield 3 of 4')
  const facts = jobFacts('E2E-GBD2')
  expect(facts.processed).toBe(4)
  expect(facts.quality_policy).toBe('GOOD_BY_DEFAULT')
  expect(facts.quality).toEqual({
    processed: 4,
    first_pass_good: 0,
    rework_required: 1,
    first_pass_scrap: 1,
    rework_accepted: 1,
    rework_scrap: 0,
  })
  expect(facts.events.filter((event) => event.type === 'FIRST_PASS_ACCEPTED')).toHaveLength(0)
})