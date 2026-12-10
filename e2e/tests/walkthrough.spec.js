import { expect, test } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { jobFacts, repoRoot } from '../lib/stack.js'
import { asOperator, findJob, saveQuantity, startJob } from '../lib/operator.js'

const shots = join(repoRoot, 'docs/images/operator')

test('operator records a job from scan through completion', async ({ page }) => {
  mkdirSync(shots, { recursive: true })
  await asOperator(page)
  await page.screenshot({ path: join(shots, 'workstation.png') })

  await findJob(page, 'E2E-WALK-C')
  await expect(page.getByTestId('progress')).toHaveText('0 of 20')
  await expect(page.getByText('Not started')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible()
  await page.screenshot({ path: join(shots, 'job-selected.png') })

  await startJob(page)
  await expect(page.getByText('Running')).toBeVisible()
  await expect(page.getByTestId('recorded-elapsed')).toBeVisible()
  await expect(page.getByText('not a confirmed availability loss')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(/\bOEE\b/)
  await page.screenshot({ path: join(shots, 'running.png') })

  await page.getByRole('button', { name: 'Pause' }).click()
  const reason = page.locator('dialog')
  await expect(reason.getByRole('heading', { name: 'Why is the job paused?' })).toBeVisible()
  await expect(reason.getByRole('button', { name: 'Waiting for material' })).toBeVisible()
  await expect(reason.getByRole('button', { name: 'Planned team briefing' })).toHaveCount(0)
  await page.screenshot({ path: join(shots, 'pause-reason.png') })
  await reason.getByRole('button', { name: 'Waiting for material' }).click()
  await expect(page.getByText('Paused: Waiting for material')).toBeVisible()

  await page.getByRole('button', { name: 'Resume' }).click()
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible()
  await expect(page.getByTestId('last-interruption')).toContainText('Waiting for material')

  await saveQuantity(page, '5')
  await expect(page.getByTestId('progress')).toHaveText('5 of 20')
  await page.screenshot({ path: join(shots, 'quantity.png') })
  await saveQuantity(page, '12', { method: 'CUMULATIVE' })
  await expect(page.getByTestId('progress')).toHaveText('12 of 20')

  await page.getByRole('button', { name: 'All jobs' }).click()
  await page.getByRole('button', { name: /E2E-WALK-D/ }).click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Switch job' })).toBeVisible()
  await expect(page.getByText('E2E-WALK-C will be suspended. Start E2E-WALK-D?')).toBeVisible()
  await page.locator('dialog').getByRole('button', { name: 'Start E2E-WALK-D' }).click()
  await expect(page.getByRole('heading', { level: 2, name: 'E2E-WALK-D' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible()

  await page.getByRole('button', { name: 'All jobs' }).click()
  await page.getByRole('button', { name: /E2E-WALK-C/ }).click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await page.locator('dialog').getByRole('button', { name: 'Start E2E-WALK-C' }).click()
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible()

  await page.getByRole('button', { name: 'Complete', exact: true }).click()
  const complete = page.locator('dialog')
  await complete.locator('#short-reason').fill('Material ran out')
  await page.screenshot({ path: join(shots, 'complete.png') })
  await complete.getByRole('button', { name: 'Complete', exact: true }).click()
  await expect(page.getByText('Completed short')).toBeVisible()
  await expect(page.getByText('This job is finished. It cannot be changed here.')).toBeVisible()

  await page.getByRole('button', { name: 'History' }).click()
  await expect(page.getByText(/Quantity recorded: added 5/)).toBeVisible()
  await expect(page.getByText(/Quantity recorded: total so far 12/)).toBeVisible()
  await expect(page.getByText(/Pause reason set to Waiting for material/)).toBeVisible()
  await expect(page.getByText(/Suspended by/)).toBeVisible()
  await expect(page.getByText(/Completed by/)).toBeVisible()
  await page.screenshot({ path: join(shots, 'history.png') })

  const facts = jobFacts('E2E-WALK-C')
  expect(facts.processed).toBe(12)
  expect(facts.planned).toBe(20)
  expect(facts.plan_state).toBe(20)
  expect(facts.short).toBe(true)
  expect(facts.over).toBe(false)
  expect(facts.status).toBe('COMPLETED')
  const types = facts.events.map((event) => event.type)
  expect(types).toEqual([
    'JOB_STARTED', 'JOB_PAUSED', 'PAUSE_REASON_SET', 'JOB_RESUMED',
    'QUANTITY_RECORDED', 'QUANTITY_RECORDED', 'SESSION_SUSPENDED', 'JOB_STARTED', 'JOB_COMPLETED',
  ])
  expect(facts.events.every((event) => event.payload.actor_method === 'SESSION_LOGIN')).toBe(true)
  expect(facts.events.every((event) => event.user === 'e2e-op')).toBe(true)
  const pause = facts.events.find((event) => event.type === 'JOB_PAUSED')
  expect(pause.payload.classification_status).toBe('UNVERIFIED')
  const added = facts.events.filter((event) => event.type === 'QUANTITY_RECORDED')
  expect(added[0].payload).toMatchObject({ method: 'ADDITIONAL', entered: 5, total_after: 5 })
  expect(added[1].payload).toMatchObject({ method: 'CUMULATIVE', entered: 12, total_after: 12 })
  expect(added.reduce((sum, event) => sum + event.quantity, 0)).toBe(12)
})
