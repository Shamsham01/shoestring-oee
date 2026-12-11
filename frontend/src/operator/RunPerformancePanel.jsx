import { useId } from 'react'
import './RunPerformancePanel.css'

const REASONS = {
  no_planned_production_time: 'No shift calendar',
  calendar_conflict: 'Calendar conflict',
  no_approved_standard: 'No approved standard',
  learning: 'Learning',
  quality_invalid: 'Quality data is not valid',
  no_processed_quantity: 'No processed quantity',
  no_operating_time: 'No operating time',
  no_output: 'No output yet',
  no_productive_time: 'No productive time yet',
}

function reasonText(code) {
  return REASONS[code] || 'Not available'
}

function percent(factor) {
  if (!factor?.available) return null
  const { numerator, denominator } = factor
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator) || denominator === 0) {
    return null
  }
  const rounded = Math.round((numerator / denominator) * 1000) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

function countText(numerator, denominator, unit) {
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)) return ''
  const suffix = unit ? ` ${unit}` : ''
  return `${numerator} of ${denominator}${suffix}`
}

function finishText(iso) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat(undefined, {
    hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short',
  }).format(date)
}

function FactorCard({ title, factor, detail, testId, headingId }) {
  const shown = percent(factor)
  const missing = shown === null
  return (
    <article className="run-factor" data-state={missing ? 'missing' : 'ready'} data-testid={testId}>
      <h4 id={headingId}>{title}</h4>
      <p className="run-factor-value">{missing ? 'Not available' : shown}</p>
      {missing
        ? <p className="run-factor-note">{reasonText(factor?.reason)}</p>
        : detail && <p className="run-factor-note">{detail}</p>}
    </article>
  )
}

function StandardEta({ estimate }) {
  const learning = estimate?.reason === 'learning' || estimate?.reason === 'no_approved_standard'
  const shown = estimate?.available ? finishText(estimate.finish_at) : ''
  let state = 'missing'
  let value = 'Not available'
  let note = estimate ? reasonText(estimate.reason) : 'Not available'
  if (learning) {
    state = 'learning'
    value = 'Learning'
    note = ''
  } else if (shown) {
    state = 'ready'
    value = shown
    note = ''
  }
  return (
    <article className="run-eta" data-state={state} data-testid="eta-standard">
      <h4>ETA at standard</h4>
      <p className="run-factor-value">{value}</p>
      {note && <p className="run-factor-note">{note}</p>}
    </article>
  )
}

function PaceEta({ estimate }) {
  const shown = estimate?.available ? finishText(estimate.finish_at) : ''
  return (
    <article className="run-eta" data-state={shown ? 'ready' : 'missing'} data-testid="eta-pace">
      <h4>ETA at current pace</h4>
      <p className="run-factor-value">{shown || 'Not available'}</p>
      {!shown && <p className="run-factor-note">{reasonText(estimate?.reason)}</p>}
      <p className="run-factor-note">assumes no more downtime</p>
    </article>
  )
}

export default function RunPerformancePanel({ result, failed = false }) {
  const progressId = useId()
  if (!result) {
    if (!failed) return null
    return (
      <section className="run-performance" aria-label="True OEE">
        <h3>True OEE</h3>
        <p>Not available</p>
      </section>
    )
  }
  const progress = result.progress || { done: 0, planned: 0, remaining: 0 }
  const planned = Math.max(0, Number(progress.planned) || 0)
  const done = Math.max(0, Number(progress.done) || 0)
  const progressMax = Math.max(planned, 1)
  const progressValue = Math.min(done, progressMax)
  const unverified = Number(result.unverified_downtime_seconds) || 0
  return (
    <section className="run-performance" aria-labelledby="run-oee-heading">
      <div className="run-factors">
        <FactorCard
          title="True OEE"
          factor={result.oee}
          testId="run-oee"
          headingId="run-oee-heading"
        />
        <FactorCard
          title="Availability"
          factor={result.availability}
          testId="run-availability"
          detail={countText(
            result.availability?.operating_minutes,
            result.availability?.planned_minutes,
            'min',
          )}
        />
        <FactorCard
          title="Performance"
          factor={result.performance}
          testId="run-performance"
          detail={countText(
            result.performance?.ideal_minutes,
            result.performance?.operating_minutes,
            'min',
          )}
        />
        <FactorCard
          title="Quality"
          factor={result.quality}
          testId="run-quality"
          detail={countText(result.quality?.numerator, result.quality?.denominator)}
        />
      </div>
      <div className="run-etas">
        <StandardEta estimate={result.eta_at_standard} />
        <PaceEta estimate={result.eta_at_current_pace} />
      </div>
      <div className="run-progress">
        <p id={progressId}>Progress {done} of {planned}</p>
        <progress
          max={progressMax}
          value={progressValue}
          aria-labelledby={progressId}
        />
      </div>
      {unverified > 0 && (
        <p className="run-unverified" data-testid="unverified-downtime">
          Unverified downtime {Math.floor(unverified / 60)} min
        </p>
      )}
    </section>
  )
}
