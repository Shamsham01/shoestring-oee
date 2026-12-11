import { expect, test } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { jobFacts, repoRoot } from '../lib/stack.js'
import {
  asOperator, commandBar, expectProgress, findJob, jobCard, openJobHistory, resumeProduction,
  saveQuantity, startJob,
} from '../lib/operator.js'

const shots = join(repoRoot, 'docs/images/operator')

test('operator records a job from scan through completion', async ({ page }) => {
  mkdirSync(shots, { recursive: true })
  await asOperator(page)
  await page.screenshot({ path: join(shots, 'm1a-workstation.png') })

  await findJob(page, 'E2E-WALK-C')
  await expectProgress(page, 0, 20)
  await expect(page.getByText('Not started')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible()
  await page.screenshot({ path: join(shots, 'm1a-job-selected.png') })

  await startJob(page)
  await expect(commandBar(page).getByText('Running')).toBeVisible()
  await expect(page.getByTestId('operator-cockpit')).toBeVisible()
  const oee = page.getByTestId('run-oee')
  await expect(oee).toContainText('Not available')
  await expect(oee).not.toContainText('%')
  await expect(page.getByTestId('run-availability')).toContainText('Not available')
  await expect(page.getByTestId('run-performance')).toContainText('Not available')
  await expect(page.getByTestId('eta-race-track')).toBeVisible()
  await commandBar(page).getByTestId('target-learning-pill').click()
  await expect(page.getByRole('dialog')).toContainText('Target learning')
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('shift-command-pill')).toBeVisible()
  await page.screenshot({ path: join(shots, 'm1a-running.png') })

  await page.getByRole('button', { name: 'Report downtime' }).click()
  const reason = page.locator('dialog')
  await expect(reason.getByRole('heading', { name: 'Report downtime' })).toBeVisible()
  await expect(reason.getByRole('button', { name: 'Waiting for material' })).toBeVisible()
  await expect(reason.getByRole('button', { name: 'Planned team briefing' })).toHaveCount(0)
  await page.screenshot({ path: join(shots, 'm1a-downtime-reason.png') })
  await reason.getByRole('button', { name: 'Waiting for material' }).click()
  await expect(page.getByRole('heading', { name: 'Downtime in progress' })).toBeVisible()
  await expect(page.getByText('Reason: Waiting for material')).toBeVisible()
  await page.screenshot({ path: join(shots, 'm1a-downtime.png') })

  await resumeProduction(page)
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()
  await expect(page.getByTestId('last-interruption')).toContainText('Waiting for material')

  await saveQuantity(page, '5')
  await expectProgress(page, 5, 20)
  await page.screenshot({ path: join(shots, 'm1a-quantity.png') })
  await saveQuantity(page, '12', { method: 'CUMULATIVE' })
  await expectProgress(page, 12, 20)

  await expect(page.getByRole('button', { name: 'Record scrap' })).toBeEnabled()
  await page.getByRole('button', { name: 'Record scrap' }).click()
  const scrap = page.locator('dialog')
  await scrap.getByRole('button', { name: '1', exact: true }).click()
  await scrap.getByLabel('Reason').selectOption({ label: 'Damaged component' })
  await page.screenshot({ path: join(shots, 'm1a-scrap.png') })
  await scrap.getByRole('button', { name: 'Confirm scrap' }).click()
  await expect(scrap).toBeHidden()

  await expect(page.getByRole('button', { name: 'Record rework' })).toBeEnabled()
  await page.getByRole('button', { name: 'Record rework' }).click()
  const rework = page.locator('dialog')
  await rework.getByRole('button', { name: '1', exact: true }).click()
  await rework.getByLabel('Reason').selectOption({ label: 'Assembly defect' })
  await page.screenshot({ path: join(shots, 'm1a-rework.png') })
  await rework.getByRole('button', { name: 'Save rework required' }).click()
  await expect(rework).toBeHidden()
  await expectProgress(page, 12, 20)

  await page.getByRole('button', { name: 'All jobs' }).click()
  await page.getByRole('button', { name: 'Search jobs' }).click()
  await page.locator('#job-search').fill('E2E-WALK-D')
  await jobCard(page, 'E2E-WALK-D').click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Switch job' })).toBeVisible()
  await expect(page.getByText('E2E-WALK-C will be suspended. Start E2E-WALK-D?')).toBeVisible()
  await page.locator('dialog').getByRole('button', { name: 'Start E2E-WALK-D' }).click()
  await expect(page.getByRole('heading', { level: 2, name: 'E2E-WALK-D' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()

  await page.getByRole('button', { name: 'All jobs' }).click()
  await page.locator('#job-search').fill('E2E-WALK-C')
  await jobCard(page, 'E2E-WALK-C').click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await page.locator('dialog').getByRole('button', { name: 'Start E2E-WALK-C' }).click()
  await expect(page.getByRole('button', { name: 'Report downtime' })).toBeVisible()

  await page.getByRole('button', { name: 'Complete job' }).click()
  const complete = page.locator('dialog')
  await complete.locator('#short-reason').fill('Material ran out')
  await expect(complete.getByTestId('expected-final')).toHaveText('12')
  await expect(complete.getByTestId('complete-additional')).toHaveText('None')
  await page.screenshot({ path: join(shots, 'm1a-complete.png') })
  await complete.getByRole('button', { name: 'Complete', exact: true }).click()
  await expect(page.getByText('Completed short')).toBeVisible()
  await expect(page.getByText('This job is finished. It cannot be changed here.')).toBeVisible()

  await openJobHistory(page)
  await expect(page.getByText(/Quantity recorded: added 5/)).toBeVisible()
  await expect(page.getByText(/Quantity recorded: total so far 12/)).toBeVisible()
  await expect(page.getByText(/Downtime reason set to Waiting for material/)).toBeVisible()
  await expect(page.getByText(/Suspended by/)).toBeVisible()
  await expect(page.getByText(/Completed by/)).toBeVisible()
  await page.screenshot({ path: join(shots, 'm1a-history.png') })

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
    'QUANTITY_RECORDED', 'QUANTITY_RECORDED', 'SCRAP_RECORDED', 'REWORK_RECORDED',
    'SESSION_SUSPENDED', 'JOB_STARTED', 'JOB_COMPLETED',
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
