import { expect, test } from '@playwright/test'
import { jobFacts } from '../lib/stack.js'
import { compose } from '../lib/stack.js'
import {
  asOperator, expectProgress, findJob, progressLabel, resumeProduction, signIn, startJob,
} from '../lib/operator.js'

function commandCapture(page, path) {
  const seen = []
  return {
    seen,
    async install(first) {
      await page.route(`**/api/v1${path}`, async (route) => {
        if (route.request().method() !== 'POST') {
          await route.continue()
          return
        }
        const request = route.request()
        seen.push({
          key: request.headers()['idempotency-key'],
          body: request.postData(),
        })
        if (seen.length === 1) await first(route)
        else await route.continue()
      })
    },
  }
}

test('a failure before the server sees the action is sent once, with the same key and time', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-NET')
  await startJob(page)
  const capture = commandCapture(page, '/production/pause/')
  await capture.install(async (route) => { await route.abort('failed') })
  await page.getByRole('button', { name: 'Report downtime' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  expect(jobFacts('E2E-NET').events.some((event) => event.type === 'JOB_PAUSED')).toBe(false)
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('shoestring.commandQueue')))
  expect(stored).toHaveLength(1)
  await page.reload()
  await findJob(page, 'E2E-NET')
  await expect(page.getByRole('heading', { name: 'Downtime in progress' })).toBeVisible()
  expect(capture.seen).toHaveLength(2)
  expect(capture.seen[1].key).toBe(capture.seen[0].key)
  expect(capture.seen[1].body).toBe(capture.seen[0].body)
  expect(capture.seen[1].body).toBe(JSON.stringify(stored[0].body))
  const facts = jobFacts('E2E-NET')
  expect(facts.events.filter((event) => event.type === 'JOB_PAUSED')).toHaveLength(1)
})

test('a response lost after the server saved the quantity does not count twice', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-NET')
  const resume = page.getByRole('button', { name: /Resume production|End downtime/ })
  if (await resume.isVisible().catch(() => false)) await resume.click()
  else await startJob(page)
  await expect(page.getByRole('button', { name: 'Record output' })).toBeVisible()
  const capture = commandCapture(page, '/production/quantity/')
  await capture.install(async (route) => {
    await route.fetch()
    await route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ error: { code: 'unavailable', message: 'unavailable' } }),
    })
  })
  await page.getByRole('button', { name: 'Record output' }).click()
  const dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByRole('button', { name: 'Save quantity' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  expect(jobFacts('E2E-NET').processed).toBe(1)
  await page.getByRole('button', { name: 'Try again' }).click()
  await expectProgress(page, 1, 20)
  expect(capture.seen).toHaveLength(2)
  expect(capture.seen[1].key).toBe(capture.seen[0].key)
  expect(capture.seen[1].body).toBe(capture.seen[0].body)
  const facts = jobFacts('E2E-NET')
  expect(facts.processed).toBe(1)
  expect(facts.events.filter((event) => event.type === 'QUANTITY_RECORDED')).toHaveLength(1)
})

test('429 and a different person do not invent a second quantity', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-NET')
  const capture = commandCapture(page, '/production/quantity/')
  await capture.install(async (route) => {
    await route.fulfill({
      status: 429,
      contentType: 'application/json',
      body: JSON.stringify({ error: { code: 'throttled', message: 'Slow down.' } }),
    })
  })
  await page.getByRole('button', { name: 'Record output' }).click()
  const dialog = page.locator('dialog')
  await dialog.getByRole('button', { name: '1', exact: true }).click()
  await dialog.getByRole('button', { name: 'Save quantity' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  await expect(page.getByText('Too many actions were sent just now.')).toBeVisible()
  const before = jobFacts('E2E-NET').processed
  await page.getByRole('button', { name: 'Log out' }).click()
  await signIn(page, 'e2e-op2')
  await expect(page.getByText('Signed in as someone else. 1 unsent action was dropped and was not sent.')).toBeVisible()
  expect(jobFacts('E2E-NET').processed).toBe(before)
  expect(capture.seen).toHaveLength(1)
})

test('an ended session keeps the action for the same person', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-NET')
  const pausesBefore = jobFacts('E2E-NET').events.filter((event) => event.type === 'JOB_PAUSED').length
  const capture = commandCapture(page, '/production/pause/')
  await capture.install(async (route) => { await route.abort('failed') })
  await page.getByRole('button', { name: 'Report downtime' }).click()
  await expect(page.getByText('Waiting to send 1 action.')).toBeVisible()
  compose(['exec', '-T', 'backend', 'python', 'manage.py', 'shell', '-c',
    'from django.contrib.sessions.models import Session; Session.objects.all().delete()'])
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('heading', { name: 'Log in' })).toBeVisible()
  await signIn(page, 'e2e-op')
  await findJob(page, 'E2E-NET')
  await expect(page.getByRole('heading', { name: 'Downtime in progress' })).toBeVisible()
  expect(capture.seen[0].key).toBe(capture.seen.at(-1).key)
  expect(capture.seen[0].body).toBe(capture.seen.at(-1).body)
  expect(jobFacts('E2E-NET').events.filter((event) => event.type === 'JOB_PAUSED')).toHaveLength(pausesBefore + 1)
})

test('restarting the API keeps the recorded quantity', async ({ page }) => {
  await asOperator(page)
  await findJob(page, 'E2E-NET')
  const before = jobFacts('E2E-NET')
  compose(['restart', 'backend'])
  await expect.poll(async () => {
    try {
      return (await page.request.get('/api/v1/health/')).status()
    } catch {
      return 0
    }
  }, { timeout: 60_000 }).toBe(200)
  await page.reload()
  await findJob(page, 'E2E-NET')
  await expect(page.getByTestId('progress')).toHaveText(progressLabel(before.processed, 20))
  expect(jobFacts('E2E-NET').processed).toBe(before.processed)
  expect(jobFacts('E2E-NET').events).toHaveLength(before.events.length)
})
