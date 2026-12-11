import { expect, test } from '@playwright/test'
import { password } from '../lib/operator.js'

async function signIn(page, path, username) {
  await page.goto(path)
  const login = page.getByRole('heading', { name: 'Log in' })
  await expect(login.or(page.getByRole('heading', { level: 1 }))).toBeVisible()
  if (await login.isVisible()) {
    await page.locator('#username').fill(username)
    await page.locator('#password').fill(password())
    await page.getByRole('button', { name: 'Log in' }).click()
  }
}

const TWO_COLUMNS = 'item_number,description\nSYN-E2E-1,Synthetic catalogue item\n'
const BAD_FILE = 'item_number,description\n,Missing description row\nSYN-E2E-1,One\nSYN-E2E-1,Two\n'

test('an administrator previews, commits, and re-imports a catalogue', async ({ page }) => {
  await signIn(page, '/admin', 'e2e-admin')
  await expect(page.getByRole('heading', { name: 'Import', exact: true })).toBeVisible()
  await expect(page.getByText('does not start, merge, or cancel jobs')).toBeVisible()

  const file = { name: 'synthetic.csv', mimeType: 'text/csv', buffer: Buffer.from(TWO_COLUMNS) }
  await page.locator('#catalogue-file').setInputFiles(file)
  await page.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByRole('row', { name: 'New products 1' })).toBeVisible()
  await expect(page.getByText('Row 2: SYN-E2E-1 — Synthetic catalogue item')).toBeVisible()

  await page.getByRole('button', { name: 'Import this file' }).click()
  await expect(page.getByRole('alert', { name: 'Imported.', exact: true })).toBeVisible()
  await expect(page.getByTestId('import-history')).toContainText('synthetic.csv')
  await expect(page.getByTestId('import-history')).toContainText('completed')

  await page.locator('#catalogue-file').setInputFiles(file)
  await page.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByRole('row', { name: 'Unchanged 1' })).toBeVisible()
  await expect(page.getByRole('row', { name: 'New products 0' })).toBeVisible()
  await page.getByRole('button', { name: 'Import this file' }).click()
  await expect(page.getByRole('alert', { name: 'Imported.', exact: true })).toBeVisible()
  await expect(page.getByTestId('import-history').getByText('synthetic.csv')).toHaveCount(2)
})

test('a file with errors is not imported', async ({ page }) => {
  await signIn(page, '/admin', 'e2e-admin')
  await page.locator('#catalogue-file').setInputFiles({
    name: 'bad.csv', mimeType: 'text/csv', buffer: Buffer.from(BAD_FILE),
  })
  await page.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByText('This file was not imported.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import this file' })).toBeDisabled()
  await expect(page.getByText(/Item number SYN-E2E-1 is repeated/)).toHaveCount(2)
})

test('an operator cannot open the catalogue import', async ({ page }) => {
  await signIn(page, '/admin', 'e2e-op')
  await expect(page.getByText('Not available for your role')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import this file' })).toHaveCount(0)
})

test('an anonymous visitor is sent to log in', async ({ page }) => {
  await page.goto('/admin')
  await expect(page.getByRole('heading', { name: 'Log in' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Import this file' })).toHaveCount(0)
})
