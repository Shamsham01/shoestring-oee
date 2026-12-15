import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import LossReasonDialog from './LossReasonDialog'

const reasons = [
  { id: 'reason-wait', name: 'Waiting for material' },
  { id: 'reason-damage', name: 'Damaged component' },
]

const stop = {
  pause_event_id: 'pause-1',
  session_id: 'session-1',
  started_at: '2026-12-11T10:00:00.000Z',
  ended_at: '2026-12-11T10:05:00.000Z',
  seconds: 300,
  minutes: 5,
  open: false,
}

const scrap = {
  event_id: 'scrap-1',
  occurred_at: '2026-12-11T10:06:00.000Z',
  quantity: 1,
  reason: null,
}

function Harness({ dialog, onSavePause, onSaveScrap }) {
  const [, setTick] = useState(0)
  return (
    <>
      <button type="button" onClick={() => setTick((value) => value + 1)}>Rerender</button>
      <LossReasonDialog
        dialog={dialog}
        reasons={reasons}
        reasonsLoading={false}
        reasonsError={null}
        busy={false}
        uom="pcs"
        onDismiss={vi.fn()}
        onSavePause={onSavePause}
        onSaveScrap={onSaveScrap}
      />
    </>
  )
}

describe('LossReasonDialog', () => {
  it('keeps a downtime reason selected across re-renders and submits it', async () => {
    const user = userEvent.setup()
    const onSavePause = vi.fn(async () => ({ ok: true }))
    const dialog = { kind: 'downtime', mode: 'code', stops: [stop] }
    render(<Harness dialog={dialog} onSavePause={onSavePause} onSaveScrap={vi.fn()} />)

    await user.selectOptions(screen.getByTestId('loss-reason-select'), 'reason-wait')
    await user.click(screen.getByRole('button', { name: 'Rerender' }))

    expect(screen.getByTestId('loss-reason-select')).toHaveValue('reason-wait')
    await user.click(screen.getByRole('button', { name: 'Save reason' }))
    expect(onSavePause).toHaveBeenCalledWith({
      session: 'session-1',
      pause_event: 'pause-1',
      reason: 'reason-wait',
    })
    expect(screen.queryByText('Choose a reason.')).not.toBeInTheDocument()
  })

  it('keeps a scrap reason selected across re-renders and submits it', async () => {
    const user = userEvent.setup()
    const onSaveScrap = vi.fn(async () => ({ ok: true }))
    const dialog = { kind: 'scrap', mode: 'correct', events: [scrap] }
    render(<Harness dialog={dialog} onSavePause={vi.fn()} onSaveScrap={onSaveScrap} />)

    await user.selectOptions(screen.getByTestId('loss-reason-select'), 'reason-damage')
    await user.click(screen.getByRole('button', { name: 'Rerender' }))

    expect(screen.getByTestId('loss-reason-select')).toHaveValue('reason-damage')
    await user.click(screen.getByRole('button', { name: 'Save reason' }))
    expect(onSaveScrap).toHaveBeenCalledWith({ eventId: 'scrap-1', reason: 'reason-damage' })
    expect(screen.queryByText('Choose a reason.')).not.toBeInTheDocument()
  })

  it('shows the server message when the save really fails', async () => {
    const user = userEvent.setup()
    const onSavePause = vi.fn(async () => ({
      ok: false,
      message: "This job's session has ended; its pause reasons can no longer be set.",
    }))
    const dialog = { kind: 'downtime', mode: 'code', stops: [stop] }
    render(<Harness dialog={dialog} onSavePause={onSavePause} onSaveScrap={vi.fn()} />)

    await user.selectOptions(screen.getByTestId('loss-reason-select'), 'reason-wait')
    await user.click(screen.getByRole('button', { name: 'Save reason' }))

    expect(await screen.findByText(/pause reasons can no longer be set/)).toBeInTheDocument()
  })
})
