import { expect, test } from '@playwright/test'
import { jobFacts } from '../lib/stack.js'
import { asOperator, findJob, saveQuantity, signIn, startJob } from '../lib/operator.js'

async function recordQuality(page, { button, digits, reason, save, from = 'quality', heading }) {
  if (from === 'work') {
    await page.getByRole('button', { name: 'Work', exact: true }).click()
    await expect(page.getByRole('button', { name: button, exact: true })).toBeEnabled()
  } else {
    await page.getByRole('button', { name: 'Quality', exact: true }).click()
  }
  await page.getByRole('button', { name: button, exact: true }).click()
  const dialog = page.locator('dialog')
  await expect(dialog.getByRole('heading', { name: heading || button })).toBeVisible()
  for (const digit of digits) {
    await dialog.getByRole('button', { name: digit, exact: true }).click()
  }
  if (reason) await dialog.getByLabel('Reason').selectOption({ label: reason })
  await dialog.getByRole('button', { name: save }).click()
  await expect(dialog).toBeHidden()
  if (from === 'work') await page.getByRole('button', { name: 'Quality', exact: true }).click()
}

test('records a batch, then scrap and rework, without adding processed units', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL')
  await startJob(page)
  await saveQuantity(page, '10')
  await expect(page.getByTestId('progress')).toHaveText('10 of 10')

  await page.getByRole('button', { name: 'Quality', exact: true }).click()
  await expect(page.getByText('Unclassified units are not good.')).toBeVisible()
  await expect(page.getByText('There is no correction on this screen.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Scrap', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Work', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Record scrap', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  const dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Enter 10 or fewer. Only that many units are waiting.')
  await expect(dialog.getByRole('button', { name: 'Confirm scrap' })).toBeDisabled()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toBeHidden()

  await recordQuality(page, { button: 'First-pass accepted', digits: '7', save: 'Save first-pass accepted' })
  await recordQuality(page, {
    button: 'Record rework', heading: 'Rework required', digits: '2', reason: 'Assembly defect',
    save: 'Save rework required', from: 'work',
  })
  await recordQuality(page, {
    button: 'Record scrap', heading: 'Scrap', digits: '1', reason: 'Damaged component',
    save: 'Confirm scrap', from: 'work',
  })
  await recordQuality(page, { button: 'Rework accepted', digits: '2', save: 'Save rework accepted' })

  await expect(page.getByTestId('quality-first-pass')).toHaveText('7')
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-final')).toHaveText('9')
  await expect(page.getByTestId('quality-unclassified')).toHaveText('0')
  await expect(page.getByTestId('quality-rework-waiting')).toHaveText('0')
  await expect(page.getByTestId('quality-rates')).toContainText('First-pass yield 7 of 10')
  await expect(page.getByTestId('quality-rates')).toContainText('Final yield 9 of 10')
  await expect(page.getByTestId('quality-history')).toContainText('Damaged component')
  await expect(page.locator('.operator')).not.toContainText('OEE')

  const facts = jobFacts('E2E-QUAL')
  expect(facts.processed).toBe(10)
  expect(facts.quality).toEqual({
    processed: 10,
    first_pass_good: 7,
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
  await expect(page.getByTestId('progress')).toHaveText('1 of 1')
  await recordQuality(page, {
    button: 'Record scrap', heading: 'Scrap', digits: '1', reason: 'Material defect',
    save: 'Confirm scrap', from: 'work',
  })
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-unclassified')).toHaveText('0')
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
  await recordQuality(page, {
    button: 'Record rework', heading: 'Rework required', digits: '2', reason: 'Failed inspection',
    save: 'Save rework required', from: 'work',
  })
  await recordQuality(page, {
    button: 'Rework scrap', digits: '1', reason: 'Failed inspection', save: 'Confirm rework scrap',
  })
  await recordQuality(page, { button: 'Rework accepted', digits: '1', save: 'Save rework accepted' })
  await expect(page.getByTestId('quality-rework-waiting')).toHaveText('0')
  await expect(page.getByTestId('quality-unclassified')).toHaveText('1')
  const facts = jobFacts('E2E-QUAL-REWORK')
  expect(facts.processed).toBe(3)
  expect(facts.quality.rework_required).toBe(2)
  expect(facts.quality.rework_scrap).toBe(1)
  expect(facts.quality.rework_accepted).toBe(1)
})

test('completing a job leaves unclassified units unclassified', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-LEFT')
  await startJob(page)
  await saveQuantity(page, '4')
  await expect(page.getByTestId('progress')).toHaveText('4 of 8')
  await recordQuality(page, { button: 'First-pass accepted', digits: '1', save: 'Save first-pass accepted' })
  await expect(page.getByTestId('quality-unclassified')).toHaveText('3')
  await expect(page.getByText('Unclassified units are not good.')).toBeVisible()
  await page.getByRole('button', { name: 'Work', exact: true }).click()
  await page.getByRole('button', { name: 'Complete job' }).click()
  const dialog = page.locator('dialog')
  await dialog.locator('#short-reason').fill('Order reduced')
  await dialog.getByRole('button', { name: 'Complete', exact: true }).click()
  await expect(page.getByText('Completed short')).toBeVisible()
  await page.getByRole('button', { name: 'Quality', exact: true }).click()
  await expect(page.getByTestId('quality-unclassified')).toHaveText('3')
  await expect(page.getByTestId('quality-final')).toHaveText('1')
  const facts = jobFacts('E2E-QUAL-LEFT')
  expect(facts.status).toBe('COMPLETED')
  expect(facts.processed).toBe(4)
  expect(facts.quality.first_pass_good).toBe(1)
  expect(facts.quality.processed).toBe(4)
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
  await page.getByRole('button', { name: 'Quality', exact: true }).click()
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  expect(seen).toHaveLength(2)
  expect(seen[1].key).toBe(seen[0].key)
  expect(seen[1].body).toBe(seen[0].body)
  const facts = jobFacts('E2E-QUAL-RETRY')
  expect(facts.processed).toBe(2)
  expect(facts.quality.first_pass_scrap).toBe(1)
  expect(facts.events.filter((event) => event.type === 'SCRAP_RECORDED')).toHaveLength(1)
})

test('an operator cannot open the supervisor quality summary', async ({ page }) => {
  await asOperator(page)
  const refused = await page.request.get('/api/v1/quality/summary/')
  expect(refused.status()).toBe(403)
  await page.goto('/dashboard')
  await expect(page.getByRole('heading', { name: 'Not available for your role' })).toBeVisible()
})

test('a supervisor sees the quality summary for one job', async ({ page }) => {
  await signIn(page, 'e2e-sup')
  const allowed = await page.request.get('/api/v1/quality/summary/')
  expect(allowed.status()).toBe(200)
  await page.goto('/dashboard')
  await page.getByRole('tab', { name: 'Quality' }).click()
  await page.getByLabel('Job number').fill('E2E-QUAL')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByTestId('quality-processed')).toHaveText('Processed: 10')
  await expect(page.getByTestId('quality-first-pass')).toHaveText('First-pass accepted: 7')
  await expect(page.getByTestId('quality-scrap-total')).toHaveText('Scrap: 1')
  await expect(page.getByTestId('quality-rework-required')).toHaveText('Rework required: 2')
  await expect(page.getByTestId('quality-rework-accepted')).toHaveText('Rework accepted: 2')
  await expect(page.getByTestId('quality-final')).toHaveText('Final accepted: 9')
  await expect(page.getByTestId('quality-unresolved')).toHaveText('Unresolved: 0')
  await expect(page.getByTestId('quality-rates')).toContainText('7 of 10')
  await expect(page.getByRole('cell', { name: 'Damaged component' })).toBeVisible()
  await expect(page.getByText('There is no correction workflow:')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Quality' })).toBeVisible()
})
