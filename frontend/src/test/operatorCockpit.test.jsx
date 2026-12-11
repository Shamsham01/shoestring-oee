import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { groupParetoRows } from '../operator/operatorPareto'
import TargetLearningPopover from '../operator/TargetLearningPopover'

describe('operatorPareto', () => {
  it('keeps uncoded separate from other buckets', () => {
    const rows = groupParetoRows([
      { id: '1', name: 'Material', minutes: 10, count: 2, uncoded: false },
      { id: '2', name: 'Tooling', minutes: 8, count: 1, uncoded: false },
      { id: null, name: 'Uncoded', minutes: 12, count: 1, uncoded: true },
      { id: '3', name: 'Power', minutes: 4, count: 1, uncoded: false },
      { id: '4', name: 'QA', minutes: 3, count: 1, uncoded: false },
      { id: '5', name: 'Train', minutes: 2, count: 1, uncoded: false },
      { id: '6', name: 'Extra', minutes: 1, count: 1, uncoded: false },
    ], { valueKey: 'minutes' })
    expect(rows[0].uncoded).toBe(true)
    expect(rows.some((row) => row.other)).toBe(true)
    expect(rows.find((row) => row.other).name).toMatch(/Other \(\+\d+\)/)
    expect(rows.find((row) => row.other).minutes).toBe(1)
  })
})

describe('TargetLearningPopover', () => {
  it('hides start rework once the target is established unless a timer is open', async () => {
    const user = userEvent.setup()
  const { rerender } = render(
    <TargetLearningPopover
      learning={{
        learning_mode: true, valid_observations: 3, min_observations: 10, open_rework: false,
      }}
      blocked={false}
      onReworkTimeStart={() => {}}
    />,
  )
    await user.click(screen.getByTestId('target-learning-pill'))
    expect(screen.getByRole('button', { name: 'Start rework time' })).toBeInTheDocument()

    rerender(
      <TargetLearningPopover
        learning={{
          learning_mode: false, valid_observations: 12, min_observations: 10, open_rework: false,
        }}
        blocked={false}
        onReworkTimeStart={() => {}}
      />,
    )
    expect(screen.queryByTestId('target-learning-pill')).not.toBeInTheDocument()

    rerender(
      <TargetLearningPopover
        learning={{
          learning_mode: false, valid_observations: 12, min_observations: 10, open_rework: true,
          rework_started_at: '2026-12-09T10:00:00.000Z',
        }}
        blocked={false}
        reworkSeconds={90}
        onReworkTimeEnd={() => {}}
      />,
    )
    expect(screen.getByTestId('rework-timer-bar')).toHaveTextContent('Rework ·')
  })
})