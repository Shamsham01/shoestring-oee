import { expect, test } from '@playwright/test'
import { jobFacts } from '../lib/stack.js'
import { asOperator, findJob, saveQuantity, startJob } from '../lib/operator.js'

test('suspend keeps quantity, downtime and quality, then the same job resumes', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-SUSP')
  await startJob(page)
  await saveQuantity(page, '3')
  await expect(page.getByTestId('progress')).toHaveText('3 of 12')

  await page.getByRole('button', { name: 'Report downtime' }).click()
  await page.locator('dialog').getByRole('button', { name: 'Waiting for material' }).click()
  await expect(page.getByRole('heading', { name: 'Downtime in progress' })).toBeVisible()
  await page.getByRole('button', { name: 'Resume production' }).click()
  await expect(page.getByTestId('last-interruption')).toContainText('Waiting for material')

  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  const scrap = page.locator('dialog')
  await scrap.getByRole('button', { name: '1', exact: true }).click()
  await scrap.getByLabel('Reason').selectOption({ label: 'Damaged component' })
  await scrap.getByRole('button', { name: 'Confirm scrap' }).click()
  await expect(scrap).toBeHidden()

  await page.getByRole('button', { name: 'Suspend job' }).click()
  const dialog = page.locator('dialog')
  await expect(dialog.getByRole('heading', { name: 'Suspend job' })).toBeVisible()
  await expect(dialog.getByTestId('suspend-processed')).toHaveText('3')
  await expect(dialog.getByText('This job can be resumed later.')).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()

  await page.getByRole('button', { name: 'Suspend job' }).click()
  await dialog.getByRole('button', { name: 'Confirm suspend' }).click()
  await expect(dialog.getByText('Choose a reason.')).toBeVisible()
  await dialog.getByLabel('Reason').selectOption({ label: 'Shift handover' })
  await dialog.getByRole('button', { name: 'Confirm suspend' }).click()
  await expect(page.getByText('Start this job to resume it.')).toBeVisible()

  let facts = jobFacts('E2E-SUSP')
  expect(facts.status).toBe('SUSPENDED')
  expect(facts.processed).toBe(3)
  expect(facts.workstation_session).toBeNull()
  expect(facts.quality.first_pass_scrap).toBe(1)
  const suspended = facts.events.filter((event) => event.type === 'SESSION_SUSPENDED')
  expect(suspended).toHaveLength(1)
  expect(suspended[0].payload.reason).toBe('MANUAL')
  expect(suspended[0].payload.suspend_reason_id).toBe(suspended[0].reason_id)
  expect(suspended[0].payload.classification_status).toBeUndefined()
  expect(facts.events.some((event) => event.type === 'JOB_PAUSED')).toBe(true)
  expect(facts.events.some((event) => event.type === 'SCRAP_RECORDED')).toBe(true)
  expect(facts.events.some((event) => String(event.type).startsWith('DOWNTIME_'))).toBe(false)

  await page.getByRole('button', { name: 'History' }).click()
  await expect(page.getByText(/Suspended: Shift handover/)).toBeVisible()
  await expect(page.getByText(/Downtime reason set to Waiting for material/)).toBeVisible()
  await page.getByRole('button', { name: 'Work', exact: true }).click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()
  await expect(page.getByTestId('progress')).toHaveText('3 of 12')

  facts = jobFacts('E2E-SUSP')
  expect(facts.status).toBe('IN_PROGRESS')
  expect(facts.processed).toBe(3)
  expect(facts.quality.first_pass_scrap).toBe(1)
  expect(facts.workstation_session).toBeTruthy()
})

test('a failed suspend is sent again with the same reason and time', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-SUSP')
  const seen = []
  await page.route('**/api/v1/production/suspend/', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue()
      return
    }
    seen.push({
      key: route.request().headers()['idempotency-key'],
      body: route.request().postData(),
    })
    if (seen.length === 1) await route.abort('failed')
    else await route.continue()
  })
  await page.getByRole('button', { name: 'Suspend job' }).click()
  const dialog = page.locator('dialog')
  await dialog.getByLabel('Reason').selectOption({ label: 'Work reassigned' })
  await dialog.getByRole('button', { name: 'Confirm suspend' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  expect(jobFacts('E2E-SUSP').status).toBe('IN_PROGRESS')
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('shoestring.commandQueue')))
  expect(stored).toHaveLength(1)
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('Start this job to resume it.')).toBeVisible()
  expect(seen).toHaveLength(2)
  expect(seen[1].key).toBe(seen[0].key)
  expect(seen[1].body).toBe(seen[0].body)
  expect(seen[1].body).toBe(JSON.stringify(stored[0].body))
  const facts = jobFacts('E2E-SUSP')
  expect(facts.status).toBe('SUSPENDED')
  expect(facts.processed).toBe(3)
  expect(facts.events.filter((event) => event.type === 'SESSION_SUSPENDED')).toHaveLength(2)
  const latest = facts.events.filter((event) => event.type === 'SESSION_SUSPENDED').at(-1)
  expect(latest.payload.reason).toBe('MANUAL')
  expect(latest.reason_id).toBeTruthy()
})
