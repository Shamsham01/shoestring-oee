import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import RunPerformancePanel from '../operator/RunPerformancePanel'

function factor(numerator, denominator, extra = {}) {
  return { available: true, numerator, denominator, reason: null, ...extra }
}

function availableRun() {
  return {
    oee: factor(21, 50),
    availability: factor(300, 400, { planned_minutes: 400, operating_minutes: 300 }),
    performance: factor(20, 25, { ideal_minutes: 20, operating_minutes: 25 }),
    quality: factor(7, 10),
    unverified_downtime_seconds: 0,
    eta_at_standard: {
      available: true,
      reason: null,
      finish_at: '2026-06-02T10:45:00+00:00',
      remaining_productive_seconds: 20 * 60,
      assumes_no_further_downtime: false,
    },
    eta_at_current_pace: {
      available: true,
      reason: null,
      finish_at: '2026-06-02T10:50:00+00:00',
      remaining_productive_seconds: 50 * 60,
      assumes_no_further_downtime: true,
    },
    progress: { done: 10, planned: 20, remaining: 10 },
  }
}

function panel(performance, overrides = {}) {
  return {
    view: 'run',
    scope: 'job_run',
    performance,
    hourly: [{
      label: '10:00', start: '2026-06-02T10:00:00+00:00', end: '2026-06-02T11:00:00+00:00',
      oee: performance.oee,
      availability: performance.availability,
      performance: performance.performance,
      quality: performance.quality,
    }],
    bars: {
      downtime: {
        planned_minutes: 400, operating_minutes: 300, verified_loss_minutes: 10,
        unverified_seconds: 0, recorded_seconds: 600,
      },
      quality: { processed: 10, good: 7, rework: 1, scrap: 2 },
    },
    shift_window: null,
    ...overrides,
  }
}

function clock(iso) {
  return new Intl.DateTimeFormat(undefined, {
    hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short',
  }).format(new Date(iso))
}

describe('RunPerformancePanel', () => {
  it('shows the three factors beside true OEE and the two ETAs', () => {
    render(<RunPerformancePanel panel={panel(availableRun())} />)
    expect(screen.getByTestId('run-oee')).toHaveTextContent('42%')
    expect(screen.getByTestId('run-availability')).toHaveTextContent('75%')
    expect(screen.getByTestId('run-availability')).toHaveTextContent('300 of 400 min')
    expect(screen.getByTestId('run-performance')).toHaveTextContent('80%')
    expect(screen.getByTestId('run-performance')).toHaveTextContent('20 of 25 min')
    expect(screen.getByTestId('run-quality')).toHaveTextContent('70%')
    expect(screen.getByTestId('run-quality')).toHaveTextContent('7 of 10 pcs')
    expect(screen.getByTestId('hourly-oee')).toHaveTextContent('10:00')
    expect(screen.getByTestId('downtime-bar')).toHaveTextContent('300 min productive')
    expect(screen.getByTestId('quality-bar')).toHaveTextContent('7 pcs good')
    expect(screen.queryByText('Not available')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'ETA at standard' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'ETA at current pace' })).toBeInTheDocument()
    expect(screen.getByTestId('eta-standard')).toHaveTextContent(clock('2026-06-02T10:45:00+00:00'))
    expect(screen.getByTestId('eta-pace')).toHaveTextContent(clock('2026-06-02T10:50:00+00:00'))
    expect(screen.getByText('assumes no more downtime')).toBeInTheDocument()
    const progress = screen.getByRole('progressbar', { name: /Progress 10 pcs of 20 pcs/ })
    expect(progress).toHaveAttribute('value', '10')
    expect(progress).toHaveAttribute('max', '20')
    expect(screen.queryByText(/cost|price|labour|labor/i)).not.toBeInTheDocument()
  })

  it('shows Not available with a reason and never a zero for missing data', () => {
    render(<RunPerformancePanel panel={panel({
      oee: { available: false, numerator: 0, denominator: 1, reason: 'no_approved_standard' },
      availability: {
        available: false, numerator: 0, denominator: 1, reason: 'no_planned_production_time',
      },
      performance: {
        available: false, numerator: 0, denominator: 1, reason: 'no_approved_standard',
      },
      quality: { available: false, numerator: null, denominator: null, reason: 'quality_invalid' },
      eta_at_standard: { available: false, reason: 'learning', finish_at: null },
      eta_at_current_pace: { available: false, reason: 'no_output', finish_at: null },
      progress: { done: 0, planned: 20, remaining: 20 },
    })} />)
    expect(screen.getByTestId('run-oee')).toHaveTextContent('Not available')
    expect(screen.getByTestId('run-oee')).not.toHaveTextContent(/%/)
    expect(screen.getByTestId('run-availability')).toHaveTextContent('No shift calendar')
    expect(screen.getByTestId('run-performance')).toHaveTextContent('No approved standard')
    expect(screen.getByTestId('run-quality')).toHaveTextContent('Quality data is not valid')
    expect(screen.getByTestId('eta-standard')).toHaveTextContent('Learning')
    expect(screen.getByTestId('eta-standard')).not.toHaveTextContent('Not available')
    expect(screen.getByTestId('eta-pace')).toHaveTextContent('No output yet')
    expect(screen.getByText('assumes no more downtime')).toBeInTheDocument()
    expect(screen.queryByText('0%')).not.toBeInTheDocument()
    expect(screen.queryByText('100%')).not.toBeInTheDocument()
  })

  it('shows a real full availability and recorded unverified downtime separately', () => {
    render(<RunPerformancePanel panel={panel({
      ...availableRun(),
      availability: factor(400, 400, { planned_minutes: 400, operating_minutes: 400 }),
      unverified_downtime_seconds: 30 * 60,
    })} />)
    expect(screen.getByTestId('run-availability')).toHaveTextContent('100%')
    expect(screen.getByTestId('unverified-downtime')).toHaveTextContent('Unverified')
    expect(screen.getByTestId('unverified-downtime')).toHaveTextContent('30 min')
  })

  it('renders nothing while the result is still loading and no percent when the read fails', () => {
    const { container, rerender } = render(<RunPerformancePanel panel={null} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<RunPerformancePanel panel={null} failed />)
    expect(screen.getByTestId('run-performance-panel')).toHaveTextContent('Not available')
    expect(screen.queryByText(/%/)).not.toBeInTheDocument()
  })

  it('renders the race track with blue standard and green actual when ahead', () => {
    const performance = {
      ...availableRun(),
      progress: { done: 15, planned: 20, remaining: 5 },
      eta_at_standard: {
        available: true,
        reason: null,
        finish_at: '2026-06-02T10:30:00+00:00',
        remaining_productive_seconds: 5 * 60,
        assumes_no_further_downtime: false,
      },
      eta_at_current_pace: {
        available: true,
        reason: null,
        finish_at: '2026-06-02T10:25:00+00:00',
        remaining_productive_seconds: 5 * 60,
        assumes_no_further_downtime: true,
      },
      performance: factor(30, 25, { ideal_minutes: 30, operating_minutes: 25 }),
    }
    render(<RunPerformancePanel panel={panel(performance)} />)
    expect(screen.getByTestId('eta-race-track')).toBeInTheDocument()
    const standard = screen.getByTestId('eta-race-track').querySelector('[data-car="standard"]')
    const actual = screen.getByTestId('eta-race-track').querySelector('[data-car="actual"]')
    expect(standard).toHaveAttribute('data-status', 'standard')
    expect(actual).toHaveAttribute('data-status', 'ahead')
    expect(screen.getByTestId('eta-standard')).toBeInTheDocument()
    expect(screen.getByTestId('eta-pace')).toBeInTheDocument()
  })

  it('marks the actual car behind in red when under standard pace', () => {
    render(<RunPerformancePanel panel={panel(availableRun())} />)
    const actual = screen.getByTestId('eta-race-track').querySelector('[data-car="actual"]')
    expect(actual).toHaveAttribute('data-status', 'behind')
  })

  it('shows a muted race fallback when standard is learning', () => {
    render(<RunPerformancePanel panel={panel({
      ...availableRun(),
      oee: { available: false, numerator: 0, denominator: 1, reason: 'no_approved_standard' },
      performance: {
        available: false, numerator: 0, denominator: 1, reason: 'no_approved_standard',
      },
      eta_at_standard: { available: false, reason: 'learning', finish_at: null },
      eta_at_current_pace: {
        available: true,
        reason: null,
        finish_at: '2026-06-02T11:00:00+00:00',
        remaining_productive_seconds: 1800,
        assumes_no_further_downtime: true,
      },
    })} />)
    expect(screen.getByTestId('eta-race-track')).toHaveAttribute('data-state', 'muted')
    expect(screen.getByText('Standard pace available once a standard is set')).toBeInTheDocument()
    expect(screen.queryByTestId('eta-race-track').querySelector('[data-car="standard"]')).toBeNull()
    expect(screen.getByTestId('eta-race-track').querySelector('[data-car="actual"]')).toBeInTheDocument()
  })

  it('switches scope through the segmented toggle', async () => {
    const user = userEvent.setup()
    const onScopeChange = vi.fn()
    const runData = panel(availableRun())
    const shiftData = panel(availableRun(), {
      view: 'shift',
      scope: 'workstation_period',
      performance: {
        ...availableRun(),
        oee: factor(10, 20),
        progress: { done: 40, planned: 80, remaining: 40 },
      },
      shift_window: { status: 'ok', start: '2026-06-02T08:00:00+00:00', end: '2026-06-02T16:00:00+00:00' },
    })
    const { rerender } = render(
      <RunPerformancePanel
        panel={runData}
        scope="run"
        onScopeChange={onScopeChange}
      />,
    )
    expect(screen.getByTestId('run-oee')).toHaveTextContent('42%')
    await user.click(screen.getByRole('tab', { name: 'Shift' }))
    expect(onScopeChange).toHaveBeenCalledWith('shift')
    rerender(
      <RunPerformancePanel
        panel={shiftData}
        scope="shift"
        onScopeChange={onScopeChange}
      />,
    )
    expect(screen.getByTestId('run-oee')).toHaveTextContent('50%')
    expect(screen.getByRole('progressbar', { name: /Progress 40 pcs of 80 pcs/ })).toBeInTheDocument()
  })
})