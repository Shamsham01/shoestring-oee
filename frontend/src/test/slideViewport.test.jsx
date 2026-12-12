import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  SlideSwitcher, SlideTrack, WORKSTATION_LABELS, useSlideKeyboard,
} from '../components/operator/SlideViewport'

function Harness({ start = 0 }) {
  const [index, setIndex] = useState(start)
  useSlideKeyboard(true, index, WORKSTATION_LABELS.length, setIndex)
  return (
    <div>
      <SlideSwitcher
        index={index}
        count={WORKSTATION_LABELS.length}
        labels={WORKSTATION_LABELS}
        onIndexChange={setIndex}
      />
      <input aria-label="Job, item, or order" />
      <SlideTrack
        index={index}
        onIndexChange={setIndex}
        label="Workstation views"
        labels={WORKSTATION_LABELS}
      >
        <div>Jobs board</div>
        <div>Live job cockpit</div>
        <div data-testid="workstation-analytics">Workstation OEE</div>
      </SlideTrack>
    </div>
  )
}

function swipe(viewport, fromX, toX, fromY = 40, toY = 44) {
  fireEvent.pointerDown(viewport, {
    pointerId: 1, pointerType: 'touch', button: 0, clientX: fromX, clientY: fromY,
  })
  fireEvent.pointerUp(viewport, {
    pointerId: 1, pointerType: 'touch', button: 0, clientX: toX, clientY: toY,
  })
}

describe('workstation slide viewport', () => {
  it('switches panels from the section tabs and the chevrons', async () => {
    render(<Harness />)
    const user = userEvent.setup()
    expect(screen.getByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Jobs board')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous section' })).toBeDisabled()

    await user.click(screen.getByRole('tab', { name: 'Live Cockpit' }))
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Live job cockpit')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Jobs & Schedule', selected: true })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next section' }))
    expect(screen.getByRole('tab', { name: 'Workstation Analytics' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('workstation-analytics')).toHaveTextContent('Workstation OEE')
    expect(screen.getByRole('button', { name: 'Next section' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Previous section' }))
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
  })

  it('moves with Alt+Arrow and with Arrow keys when focus is not in a field', () => {
    render(<Harness />)
    fireEvent.keyDown(window, { key: 'ArrowRight', altKey: true })
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')

    const field = screen.getByLabelText('Job, item, or order')
    field.focus()
    fireEvent.keyDown(field, { key: 'ArrowRight' })
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')

    fireEvent.keyDown(field, { key: 'ArrowLeft', altKey: true })
    expect(screen.getByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')

    field.blur()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
  })

  it('swipes the canvas horizontally and leaves vertical drags on the panel', () => {
    render(<Harness />)
    const viewport = screen.getByTestId('slide-viewport')
    swipe(viewport, 280, 40)
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')

    swipe(viewport, 40, 55, 10, 220)
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')

    swipe(viewport, 40, 280)
    expect(screen.getByRole('tab', { name: 'Jobs & Schedule' })).toHaveAttribute('aria-selected', 'true')
  })

  it('keeps a press on a button from changing the slide', () => {
    render(<Harness start={1} />)
    const viewport = screen.getByTestId('slide-viewport')
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = 'Work'
    viewport.querySelector('.slide-panel').append(button)
    swipe(button, 280, 40)
    expect(screen.getByRole('tab', { name: 'Live Cockpit' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Live job cockpit')).toBeInTheDocument()
  })

  it('moves focus off a chevron that the slide disables', async () => {
    render(<Harness start={1} />)
    const next = screen.getByRole('button', { name: 'Next section' })
    const previous = screen.getByRole('button', { name: 'Previous section' })
    next.focus()
    fireEvent.click(next)
    await waitFor(() => expect(previous).toHaveFocus())
    expect(next).toBeDisabled()
  })
})
