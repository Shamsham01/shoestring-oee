import { expect, test } from '@playwright/test'
import { jobFacts } from '../lib/stack.js'
import { asOperator, ensureShiftStarted, expectProgress } from '../lib/operator.js'

test('scanning an item barcode accepts a planned quantity before start', async ({ page }) => {
  await asOperator(page)
  await page.locator('#scan-job').fill('A100')
  await page.locator('#scan-job').press('Enter')
  await expect(page.getByRole('heading', { name: 'WIDGET-A100' })).toBeVisible()
  await expect(page.getByText('Description')).toBeVisible()
  await expect(page.locator('#scan-planned-quantity')).toBeVisible()
  const created = page.waitForResponse((response) => (
    response.request().method() === 'POST' && response.url().includes('/jobs/from-scan/')
  ))
  await page.getByTestId('planned-quantity').fill('25')
  await ensureShiftStarted(page)
  const createAndStart = page.getByRole('button', { name: 'Create and start' })
  await expect(createAndStart).toBeEnabled()
  await createAndStart.click()
  const response = await created
  const body = await response.json()
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()
  await expectProgress(page, 0, 25)
  expect(body.job.planned_quantity).toBe(25)
  const facts = jobFacts(body.job.job_number)
  expect(facts.planned).toBe(25)
  expect(facts.status).toBe('IN_PROGRESS')
})