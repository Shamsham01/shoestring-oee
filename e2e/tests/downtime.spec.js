import { expect, test } from '@playwright/test'
import { asOperator, findJob, signIn, startJob } from '../lib/operator.js'

test('a pause is the recorded interruption and a supervisor can review it', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-DOWN')
  await startJob(page)
  await expect(page.getByTestId('recorded-elapsed')).toBeVisible()
  await expect(page.getByTestId('recorded-net')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/\bOEE\b/)

  await page.getByRole('button', { name: 'Pause' }).click()
  const reason = page.locator('dialog')
  await reason.getByRole('button', { name: 'Waiting for material' }).click()
  await expect(page.getByText('Paused: Waiting for material')).toBeVisible()
  await expect(page.getByTestId('current-interruption')).toBeVisible()
  await expect(page.getByText('Classification is unverified.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Resume' })).toBeVisible()

  await page.getByRole('button', { name: 'Resume' }).click()
  await expect(page.getByTestId('last-interruption')).toContainText('Waiting for material')
  await page.getByRole('button', { name: 'History' }).click()
  await expect(page.getByText(/Pause reason set to Waiting for material/)).toBeVisible()
  await expect(page.getByText(/Resumed by/)).toBeVisible()

  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-sup')
  await page.getByRole('link', { name: 'Dashboard' }).click()
  await expect(page.getByRole('heading', { name: 'Recorded interruptions' })).toBeVisible()
  await expect(page.getByText('These are pauses recorded with pause and resume.')).toBeVisible()
  await expect(page.getByRole('cell', { name: 'E2E-DOWN' })).toBeVisible()
  await page.locator('#filter-job').fill('E2E-DOWN')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect(page.getByRole('cell', { name: 'E2E-DOWN' })).toBeVisible()
  await expect(page.getByTestId('summary-unclassified')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/\bOEE\b/)
})
