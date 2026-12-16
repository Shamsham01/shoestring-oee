import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import HourByHourBoard, { formatHourLabel, hourPace } from '../operator/HourByHourBoard'

function hour(iso, overrides = {}) {
  const start = new Date(iso)
  return {
    hour_start: start.toISOString(),
    hour_end: new Date(start.getTime() + 60 * 60 * 1000).toISOString(),
    good_qty: 0,
    scrap_qty: 0,
    downtime_minutes: 0,
    target_qty: null,
    is_current: false,
    ...overrides,
  }
}

describe('formatHourLabel', () => {
  it('uses the 24-hour clock from the events list', () => {
    const label = formatHourLabel('2026-06-02T18:00:00.000Z')
    expect(label).not.toMatch(/[AP]M/)
    expect(label).toMatch(/\d{2}:\d{2}/)
  })
})

describe('hourPace', () => {
  it('colours a met pace, a close pace, and a pace behind the standard', () => {
    expect(hourPace(25, 25)).toBe('met')
    expect(hourPace(30, 25)).toBe('met')
    expect(hourPace(20, 25)).toBe('close')
    expect(hourPace(19, 25)).toBe('behind')
    expect(hourPace(12, null)).toBe('learning')
  })
})

describe('HourByHourBoard', () => {
  it('shows a met hour and a behind hour with the current hour first', () => {
    const older = '2026-06-02T09:00:00.000Z'
    const current = '2026-06-02T10:00:00.000Z'
    render(
      <HourByHourBoard
        unit="pcs"
        hours={[
          hour(older, { good_qty: 10, target_qty: 25 }),
          hour(current, { good_qty: 25, target_qty: 25, is_current: true }),
        ]}
      />,
    )
    const rows = screen.getAllByTestId('hour-row')
    expect(rows[0]).toHaveTextContent(formatHourLabel(current))
    expect(rows[0]).toHaveAttribute('aria-current', 'time')
    expect(rows[0]).toHaveAttribute('data-pace', 'met')
    expect(rows[0]).toHaveTextContent('25 / 25')
    expect(rows[1]).toHaveAttribute('data-pace', 'behind')
    expect(rows[1]).toHaveTextContent('10 / 25')
    expect(screen.getByTestId('hour-by-hour-summary')).toHaveTextContent('35 / 50 pcs')
    expect(rows[0].querySelector('progress')).toHaveClass('is-met')
    expect(rows[1].querySelector('progress')).toHaveClass('is-behind')
  })

  it('marks a pace within 80 percent as close to the standard', () => {
    render(
      <HourByHourBoard
        unit="pcs"
        hours={[hour('2026-06-02T18:00:00.000Z', {
          good_qty: 20, target_qty: 25, is_current: true,
        })]}
      />,
    )
    expect(screen.getByTestId('hour-row')).toHaveAttribute('data-pace', 'close')
    expect(screen.getByTestId('hour-row').querySelector('progress')).toHaveClass('is-close')
    expect(screen.getByTestId('hour-row')).toHaveTextContent('20 / 25')
  })

  it('shows pieces without a target while the job is in target learning', () => {
    render(
      <HourByHourBoard
        unit="pcs"
        hours={[hour('2026-06-02T18:00:00.000Z', { good_qty: 12, is_current: true })]}
      />,
    )
    const row = screen.getByTestId('hour-row')
    expect(row).toHaveAttribute('data-pace', 'learning')
    expect(row).toHaveTextContent('12 pcs')
    expect(row.querySelector('progress')).toHaveClass('is-learning')
    expect(screen.getByTestId('hour-by-hour-summary')).toHaveTextContent('12 good')
    expect(row.querySelector('progress')).toHaveAttribute(
      'aria-label',
      expect.stringContaining('no standard target'),
    )
  })

  it('shows downtime and scrap only on the hours that recorded them', () => {
    render(
      <HourByHourBoard
        unit="pcs"
        hours={[hour('2026-06-02T18:00:00.000Z', {
          good_qty: 24,
          target_qty: 25,
          downtime_minutes: 5,
          scrap_qty: 1,
          is_current: true,
        })]}
      />,
    )
    expect(screen.getByTitle('5 minutes downtime')).toHaveTextContent('5m')
    // Scrap is a piece count, so it must not borrow the seconds suffix.
    const scrapBadge = screen.getByTitle('1 scrap piece')
    expect(scrapBadge).toHaveTextContent('1 scrap')
    expect(scrapBadge).not.toHaveTextContent('1s')
    expect(screen.getByTestId('hour-row')).toHaveTextContent('24 / 25')
  })

  it('still shows the current hour when nothing has been recorded', () => {
    render(<HourByHourBoard hours={[]} unit="pcs" now={Date.parse('2026-06-02T18:20:00.000Z')} />)
    const row = screen.getByTestId('hour-row')
    expect(row).toHaveAttribute('aria-current', 'time')
    expect(row).toHaveTextContent('0 pcs')
    expect(screen.getByTestId('hour-by-hour-summary')).toHaveTextContent('0 good')
    expect(screen.queryByTitle(/downtime/)).not.toBeInTheDocument()
    expect(screen.queryByTitle(/scrap/)).not.toBeInTheDocument()
  })
})
