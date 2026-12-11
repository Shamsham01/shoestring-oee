import { expect, test } from '@playwright/test'
import { integrityReport, jobFacts, manage } from '../lib/stack.js'
import { ST01, signIn } from '../lib/operator.js'

async function post(page, path, body, key) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find((cookie) => cookie.name === 'csrftoken')?.value
  return page.request.post(path, {
    data: body,
    headers: {
      'X-CSRFToken': csrf,
      Origin: new URL(page.url()).origin,
      ...(key ? { 'Idempotency-Key': key } : {}),
    },
  })
}

test('job creation follows the quantity rules and operators may create jobs', async ({ page }) => {
  await signIn(page, 'e2e-sup')
  const output = manage(['shell', '-c', `
import json
from apps.masterdata.models import Operation, Product, Station
print(json.dumps({
  "product": str(Product.objects.get(code="WIDGET-A100").pk),
  "operation": str(Operation.objects.get(code="OP20").pk),
  "station": str(Station.objects.get(code="ST-01").pk),
}))
`])
  const ids = JSON.parse(output.trim().split('\n').pop())
  const single = await post(page, '/api/v1/jobs/', {
    job_number: 'E2E-SINGLE-DEFAULT',
    product: ids.product,
    operation: ids.operation,
    station: ids.station,
    quantity_mode: 'SINGLE_UNIT',
  }, 'e2e-create-single-default')
  expect(single.status()).toBe(201)
  expect((await single.json()).job.planned_quantity).toBe(1)

  const batch = await post(page, '/api/v1/jobs/', {
    job_number: 'E2E-BATCH-NONE',
    product: ids.product,
    operation: ids.operation,
    station: ids.station,
    quantity_mode: 'BATCH',
  }, 'e2e-create-batch-none')
  expect(batch.status()).toBe(400)

  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-op')
  // Owner decision, 11 Dec 2026: operators create jobs from a scan. The old
  // assertion was that this request returned 403 and the screen had no create control.
  const createdByOperator = await post(page, '/api/v1/jobs/', {
    job_number: 'E2E-OP-CREATE',
    product: ids.product,
    operation: ids.operation,
    station: ids.station,
    quantity_mode: 'SINGLE_UNIT',
  }, 'e2e-create-by-operator')
  expect(createdByOperator.status()).toBe(201)
  expect((await createdByOperator.json()).job.planned_quantity).toBe(1)
  // The idle screen still has no separate create-job control. Creation is the scan.
  await expect(page.locator('main').getByRole('button', { name: /create job/i })).toHaveCount(0)
  await expect(page.getByText(ST01).or(page.getByText('Ask a supervisor'))).toBeVisible()
})

test('events stay append-only, ordered, and rebuild to the same totals', async () => {
  const before = integrityReport()
  expect(before.contiguous).toBe(true)
  expect(before.events).toBeGreaterThan(0)
  expect(before.max_current_sessions).toBeLessThanOrEqual(1)
  expect(before.missing_actor).toBe(0)
  expect(before.missing_user).toBe(0)
  expect(before.event_update_blocked).toBe(true)
  expect(before.plan_update_blocked).toBe(true)
  expect(before.over_planned).toBe(5)
  const rebuilt = manage(['rebuild_projections'])
  expect(rebuilt).toContain('No incompatible history')
  const after = integrityReport()
  expect(after.totals).toEqual(before.totals)
  expect(jobFacts('E2E-WALK-C').processed).toBe(12)
  expect(after.contiguous).toBe(true)
  expect(after.event_update_blocked).toBe(true)
})
