import { expect, test } from '@playwright/test'
import { jobFacts } from '../lib/stack.js'
import { asOperator, findJob, saveQuantity, startJob } from '../lib/operator.js'

test('operator records first-pass, scrap and rework on the job screen', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-QUAL-SHOW')
  await startJob(page)
  await saveQuantity(page, '4')
  await page.getByRole('button', { name: 'Quality', exact: true }).click()
  await expect(page.getByText('Unclassified units are not good.')).toBeVisible()

  await page.getByRole('button', { name: 'First-pass accepted', exact: true }).click()
  let dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '2', exact: true }).click()
  await dialog.getByRole('button', { name: 'Save first-pass accepted' }).click()
  await expect(dialog).toBeHidden()

  await page.getByRole('button', { name: 'Work', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Record rework', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Record rework', exact: true }).click()
  dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByLabel('Reason').selectOption({ label: 'Assembly defect' })
  await dialog.getByRole('button', { name: 'Save rework required' }).click()
  await expect(dialog).toBeHidden()

  await page.getByRole('button', { name: 'Work', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Record scrap', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: 'Record scrap', exact: true }).click()
  dialog = page.locator('dialog')
  await expect(dialog.getByText('Confirming records scrap.')).toBeVisible()
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByLabel('Reason').selectOption({ label: 'Damaged component' })
  await dialog.getByRole('button', { name: 'Confirm scrap' }).click()
  await expect(dialog).toBeHidden()

  await page.getByRole('button', { name: 'Quality', exact: true }).click()
  await expect(page.getByTestId('quality-first-pass')).toHaveText('2')
  await expect(page.getByTestId('quality-scrap')).toHaveText('1')
  await expect(page.getByTestId('quality-unclassified')).toHaveText('0')
  await expect(page.getByTestId('quality-rework-waiting')).toHaveText('1')
  await expect(page.getByTestId('quality-history')).toContainText('Damaged component')
  const facts = jobFacts('E2E-QUAL-SHOW')
  expect(facts.processed).toBe(4)
  expect(facts.quality.first_pass_good).toBe(2)
  expect(facts.quality.first_pass_scrap).toBe(1)
  expect(facts.quality.rework_required).toBe(1)
})
