import { expect, test } from '@playwright/test'
import { asOperator, jobCard } from '../lib/operator.js'

test('a scan selects the job and does not start it', async ({ page }) => {
  const starts = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/production/start/')) starts.push(request.url())
  })
  await asOperator(page)
  const box = page.locator('#scan-job')
  await box.fill('E2E-SCAN')
  await box.press('Enter')
  await expect(page.getByTestId('operator-job-reference').filter({ hasText: 'Job E2E-SCAN' })).toBeVisible()
  await expect(page.getByText('Not started')).toBeVisible()
  await page.getByRole('button', { name: 'All jobs' }).click()
  await page.locator('#scan-job').fill('NO-SUCH-JOB')
  await page.locator('#scan-job').press('Enter')
  await expect(page.getByText('Nothing matches NO-SUCH-JOB. Choose the product from the catalogue.')).toBeVisible()
  await expect(page.getByTestId('operator-job-reference').filter({ hasText: 'Job NO-SUCH-JOB' })).toHaveCount(0)
  const lookups = []
  const noteLookup = (response) => {
    if (response.request().method() !== 'GET' || !response.url().includes('/jobs/scan/')) return
    lookups.push(new URL(response.url()).searchParams.get('code'))
  }
  page.on('response', noteLookup)
  await page.locator('#scan-job').evaluate((input) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
    function scan(code) {
      setter.call(input, code)
      input.dispatchEvent(new Event('input', { bubbles: true }))
      input.form.requestSubmit()
    }
    scan('E2E-SCAN')
    scan('NO-SUCH-JOB')
  })
  await expect.poll(() => lookups.includes('E2E-SCAN') && lookups.includes('NO-SUCH-JOB')).toBe(true)
  await expect(page.getByText('Nothing matches NO-SUCH-JOB. Choose the product from the catalogue.')).toBeVisible()
  await expect(page.getByTestId('operator-job-reference').filter({ hasText: 'Job E2E-SCAN' })).toHaveCount(0)
  expect(starts).toEqual([])
})

test('search pages on the server and an exact number finds the later job', async ({ page }) => {
  await asOperator(page)
  await page.getByRole('button', { name: 'Search jobs' }).click()
  const filtered = page.waitForResponse((response) => {
    const url = response.url()
    return response.ok()
      && url.includes('/api/v1/jobs/')
      && url.includes('status=active')
      && url.includes('search=E2E-PAGE')
      && url.includes('page=1')
  })
  await page.locator('#job-search').fill('E2E-PAGE')
  await filtered
  await expect(jobCard(page, 'E2E-PAGE-001')).toBeVisible()
  await expect(jobCard(page, 'E2E-PAGE-055')).toHaveCount(0)
  const page2 = await page.request.get('/api/v1/jobs/?status=active&search=E2E-PAGE&page=2')
  expect(page2.ok()).toBe(true)
  const body = await page2.json()
  expect(body.results.map((job) => job.job_number)).toContain('E2E-PAGE-055')
  await page.getByRole('button', { name: 'Next active' }).click()
  await expect(jobCard(page, 'E2E-PAGE-055')).toBeVisible()
  await page.locator('#job-search').fill('E2E-PAGE-055')
  await expect(jobCard(page, 'E2E-PAGE-055')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Next active' })).toHaveCount(0)
})
