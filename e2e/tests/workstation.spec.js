import { expect, test } from '@playwright/test'
import { ST01, ST02, ensureStation, signIn } from '../lib/operator.js'

test('the workstation stays after refresh and sign-in, and an operator cannot change it', async ({ page }) => {
  await signIn(page, 'e2e-sup')
  await ensureStation(page, ST01)
  await page.reload()
  await expect(page.getByText(ST01)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Change production cell' })).toBeVisible()
  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-op')
  await expect(page.getByText(ST01)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Change production cell' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-sup')
  await page.getByRole('button', { name: 'Change production cell' }).click()
  await page.getByRole('button', { name: ST02 }).click()
  await expect(page.getByText(ST02)).toBeVisible()
  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-op')
  await expect(page.getByText(ST02)).toBeVisible()
  await page.evaluate(() => localStorage.removeItem('shoestring.workstation'))
  await page.reload()
  await expect(page.getByText('Ask a supervisor to choose the workstation on this device.')).toBeVisible()
})

test('a private window has no workstation until a supervisor chooses one', async ({ browser }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  await signIn(page, 'e2e-op')
  await expect(page.getByText('Ask a supervisor to choose the workstation on this device.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Change production cell' })).toHaveCount(0)
  await context.close()
})
